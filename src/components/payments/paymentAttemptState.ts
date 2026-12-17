import { ApiError } from '../../services/apiClient';
import type { UiCustomerPayment } from '../../services/businessAdapters';
import type { CreateCustomerPaymentRequest } from '../../types/api';

export interface AmbiguousPaymentAttempt {
  userId: string;
  shopId: string;
  customerId: string;
  idempotencyKey: string;
  expectedPaymentNumber: string;
  payload: CreateCustomerPaymentRequest;
  startedAtMs: number;
}

export interface ReconciliationResult {
  status: 'matched' | 'unconfirmed' | 'integrity_error';
  matchedPayment: UiCustomerPayment | null;
  reason: string | null;
}

export function getPaymentAttemptScopeKey(
  userId: string | number,
  shopId: string | number,
  customerId: string | number
): string {
  return `${String(userId)}:${String(shopId)}:${String(customerId)}`;
}

export async function computeDeterministicPaymentNumber(
  shopId: string | number,
  customerId: string | number,
  idempotencyKey: string
): Promise<string> {
  const input = `${String(shopId)}:${String(customerId)}:${idempotencyKey}`;
  const bytes = new TextEncoder().encode(input);
  const hashBuffer = await globalThis.crypto.subtle.digest('SHA-256', bytes);
  const hex = Array.from(new Uint8Array(hashBuffer))
    .map(b => b.toString(16).padStart(2, '0'))
    .join('')
    .slice(0, 16)
    .toUpperCase();
  return `PAY-IDEM-${hex}`;
}

function normalizeAllocations(
  allocations: CreateCustomerPaymentRequest['allocations']
): Array<{ invoiceId: number; amount: string }> {
  return [...allocations]
    .map(a => ({
      invoiceId: a.invoice_id,
      amount: typeof a.allocated_amount === 'number' ? a.allocated_amount.toFixed(2) : String(a.allocated_amount),
    }))
    .sort((a, b) => a.invoiceId - b.invoiceId);
}

export function isSamePaymentPayload(
  a: CreateCustomerPaymentRequest,
  b: CreateCustomerPaymentRequest
): boolean {
  if (String(a.amount) !== String(b.amount)) return false;
  if (a.payment_method !== b.payment_method) return false;
  if ((a.notes ?? null) !== (b.notes ?? null)) return false;

  const allocA = normalizeAllocations(a.allocations);
  const allocB = normalizeAllocations(b.allocations);
  if (allocA.length !== allocB.length) return false;

  return allocA.every(
    (entry, idx) => entry.invoiceId === allocB[idx].invoiceId && entry.amount === allocB[idx].amount
  );
}

export function canRetryAmbiguousAttempt(
  attempt: AmbiguousPaymentAttempt | null,
  currentPayload: CreateCustomerPaymentRequest | null,
  context?: { userId: string | number; shopId: string | number; customerId: string | number }
): { allowed: boolean; reason: string | null } {
  if (!attempt) {
    return { allowed: true, reason: null };
  }
  if (
    context &&
    (attempt.userId !== String(context.userId) ||
      attempt.shopId !== String(context.shopId) ||
      attempt.customerId !== String(context.customerId))
  ) {
    return {
      allowed: false,
      reason: 'Pending payment attempt belongs to a different user, shop, or customer.',
    };
  }
  if (!currentPayload || !isSamePaymentPayload(attempt.payload, currentPayload)) {
    return {
      allowed: false,
      reason:
        'Previous payment outcome is unknown. Modified payment attempts are blocked until reconciled — restore the original details to retry with the same idempotency key, or click Refresh Invoices & Payment History.',
    };
  }
  return { allowed: true, reason: null };
}

export async function reconcileAmbiguousAttempt(
  attempt: AmbiguousPaymentAttempt,
  recentPayments: ReadonlyArray<UiCustomerPayment>
): Promise<ReconciliationResult> {
  const expectedNumber = await computeDeterministicPaymentNumber(
    attempt.shopId,
    attempt.customerId,
    attempt.idempotencyKey
  );

  const exactMatches = recentPayments.filter(p => p.paymentNumber === expectedNumber);

  if (exactMatches.length > 1) {
    return {
      status: 'integrity_error',
      matchedPayment: null,
      reason: `Integrity error: multiple payments matched deterministic payment number ${expectedNumber}. Do not submit another payment; inspect server records.`,
    };
  }

  if (exactMatches.length === 0) {
    // Absence from history does NOT prove the original request failed.
    return { status: 'unconfirmed', matchedPayment: null, reason: null };
  }

  const matched = exactMatches[0];
  if (matched.customerId !== attempt.customerId) {
    return {
      status: 'integrity_error',
      matchedPayment: null,
      reason: `Integrity error: matched payment ${expectedNumber} belongs to customer #${matched.customerId ?? 'unknown'} instead of #${attempt.customerId}.`,
    };
  }

  return { status: 'matched', matchedPayment: matched, reason: null };
}

export type PaymentErrorDisposition =
  | 'reconcile_409'
  | 'definite_stale_400'
  | 'definite_rejection'
  | 'ambiguous';

const DEFINITE_REJECTION_STATUSES: ReadonlySet<number> = new Set([401, 403, 404, 422]);

/**
 * Classify payment submission errors so only verified pre-commit rejections clear
 * the stored pending attempt. HTTP 408, 429, 5xx, unknown statuses, and network
 * errors are treated as ambiguous and preserve the pending attempt + idempotency key.
 */
export function classifyPaymentSubmitError(err: unknown): {
  disposition: PaymentErrorDisposition;
  status: number | null;
  message: string;
} {
  if (err instanceof ApiError) {
    const status = err.status;
    if (status === 409) {
      return {
        disposition: 'reconcile_409',
        status,
        message: err.message || 'Conflict detected while recording payment.',
      };
    }
    if (status === 400) {
      return {
        disposition: 'definite_stale_400',
        status,
        message: err.message || 'Payment request was rejected due to invalid or stale invoice balances.',
      };
    }
    if (DEFINITE_REJECTION_STATUSES.has(status)) {
      return {
        disposition: 'definite_rejection',
        status,
        message: err.message || 'Unable to record customer payment.',
      };
    }
    // 408, 429, 500-599, or any unexpected HTTP status may have committed or timed out in-flight.
    return {
      disposition: 'ambiguous',
      status,
      message: `Uncertain server response (HTTP ${status}). Payment status must be reconciled via "Refresh Invoices & Payment History" before submitting another payment.`,
    };
  }

  return {
    disposition: 'ambiguous',
    status: null,
    message:
      'Connection issue while recording payment. Payment status is uncertain and must be reconciled via "Refresh Invoices & Payment History" before submitting another payment.',
  };
}
