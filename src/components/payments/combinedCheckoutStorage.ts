import {
  parseMoneyToPaise,
  type CombinedCheckoutAttempt,
  type UiCustomerPayment,
  type UiInvoice,
} from '../../services/businessAdapters';
import type { CombinedCheckoutRequest, PaymentCollectionMethod } from '../../types/api';
import { getPaymentAttemptScopeKey } from './paymentAttemptState';
import { checkSessionStorageWritable, type StorageLike } from './paymentAttemptStorage';

export const PENDING_COMBINED_CHECKOUT_STORAGE_KEY = 'autoparts-pro-pending-combined-checkout-v1';

export interface StoredCombinedCheckoutAttempt extends CombinedCheckoutAttempt {
  expectedInvoiceNumber: string;
  expectedPaymentNumber: string;
}

export interface CombinedReconciliationResult {
  status: 'matched' | 'unconfirmed' | 'integrity_error';
  matchedInvoice: UiInvoice | null;
  matchedPayment: UiCustomerPayment | null;
  reason: string | null;
}

const VALID_METHODS: ReadonlySet<string> = new Set<PaymentCollectionMethod>(['Cash', 'UPI', 'Card']);
const INV_IDEM_PATTERN = /^INV-IDEM-[0-9A-F]{16}$/;
const PAY_IDEM_PATTERN = /^PAY-IDEM-[0-9A-F]{16}$/;

function resolveSessionStorage(override?: StorageLike | null): StorageLike | null {
  if (override !== undefined) return override;
  try {
    return typeof globalThis.sessionStorage !== 'undefined' ? globalThis.sessionStorage : null;
  } catch {
    return null;
  }
}

export async function computeDeterministicCombinedNumbers(
  shopId: string | number,
  customerId: string | number,
  idempotencyKey: string
): Promise<{ expectedInvoiceNumber: string; expectedPaymentNumber: string }> {
  const input = `${String(shopId)}:${String(customerId)}:${idempotencyKey}`;
  const bytes = new TextEncoder().encode(input);
  const hashBuffer = await globalThis.crypto.subtle.digest('SHA-256', bytes);
  const hex = Array.from(new Uint8Array(hashBuffer))
    .map(b => b.toString(16).padStart(2, '0'))
    .join('')
    .slice(0, 16)
    .toUpperCase();
  return {
    expectedInvoiceNumber: `INV-IDEM-${hex}`,
    expectedPaymentNumber: `PAY-IDEM-${hex}`,
  };
}

export function isValidCombinedCheckoutPayload(raw: unknown): raw is CombinedCheckoutRequest {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return false;
  const obj = raw as Record<string, unknown>;

  if (typeof obj.customer_id !== 'number' || !Number.isInteger(obj.customer_id) || obj.customer_id < 1) {
    return false;
  }
  if (typeof obj.payment_method !== 'string' || !VALID_METHODS.has(obj.payment_method)) {
    return false;
  }
  if (typeof obj.total_tendered !== 'string' && typeof obj.total_tendered !== 'number') return false;
  const tenderedPaise = parseMoneyToPaise(obj.total_tendered);
  if (tenderedPaise === null || tenderedPaise <= 0) return false;

  if (obj.notes !== undefined && obj.notes !== null && typeof obj.notes !== 'string') return false;
  if (!Array.isArray(obj.items) || obj.items.length === 0) return false;
  for (const it of obj.items) {
    if (!it || typeof it !== 'object' || Array.isArray(it)) return false;
    const item = it as Record<string, unknown>;
    if (typeof item.product_id !== 'number' || !Number.isInteger(item.product_id) || item.product_id < 1) {
      return false;
    }
    if (typeof item.quantity !== 'number' || !Number.isInteger(item.quantity) || item.quantity < 1) {
      return false;
    }
  }

  if (!Array.isArray(obj.old_invoice_allocations)) return false;
  let oldSum = 0;
  const seenInvoices = new Set<number>();
  for (const entry of obj.old_invoice_allocations) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return false;
    const alloc = entry as Record<string, unknown>;
    if (typeof alloc.invoice_id !== 'number' || !Number.isInteger(alloc.invoice_id) || alloc.invoice_id < 1) {
      return false;
    }
    if (seenInvoices.has(alloc.invoice_id)) return false;
    seenInvoices.add(alloc.invoice_id);
    if (typeof alloc.allocated_amount !== 'string' && typeof alloc.allocated_amount !== 'number') {
      return false;
    }
    const allocPaise = parseMoneyToPaise(alloc.allocated_amount);
    if (allocPaise === null || allocPaise <= 0) return false;
    oldSum += allocPaise;
  }

  if (
    typeof obj.new_invoice_allocated_amount !== 'string' &&
    typeof obj.new_invoice_allocated_amount !== 'number'
  ) {
    return false;
  }
  const newPaise = parseMoneyToPaise(obj.new_invoice_allocated_amount);
  if (newPaise === null || newPaise < 0) return false;

  return oldSum + newPaise === tenderedPaise;
}

export function isValidStoredCombinedCheckoutAttempt(
  raw: unknown
): raw is StoredCombinedCheckoutAttempt {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return false;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.userId !== 'string' || !obj.userId.trim()) return false;
  if (typeof obj.shopId !== 'string' || !obj.shopId.trim()) return false;
  if (typeof obj.customerId !== 'string' || !obj.customerId.trim()) return false;
  if (typeof obj.idempotencyKey !== 'string' || !obj.idempotencyKey.trim()) return false;
  if (typeof obj.expectedInvoiceNumber !== 'string' || !INV_IDEM_PATTERN.test(obj.expectedInvoiceNumber)) {
    return false;
  }
  if (typeof obj.expectedPaymentNumber !== 'string' || !PAY_IDEM_PATTERN.test(obj.expectedPaymentNumber)) {
    return false;
  }
  if (typeof obj.startedAtMs !== 'number' || !Number.isFinite(obj.startedAtMs) || obj.startedAtMs <= 0) {
    return false;
  }
  return isValidCombinedCheckoutPayload(obj.payload);
}

function readAllCombinedAttempts(storage: StorageLike): Record<string, StoredCombinedCheckoutAttempt> {
  const rawJson = storage.getItem(PENDING_COMBINED_CHECKOUT_STORAGE_KEY);
  if (!rawJson) return {};
  try {
    const parsed: unknown = JSON.parse(rawJson);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const valid: Record<string, StoredCombinedCheckoutAttempt> = {};
    for (const [key, entry] of Object.entries(parsed as Record<string, unknown>)) {
      if (isValidStoredCombinedCheckoutAttempt(entry)) {
        const expectedKey = getPaymentAttemptScopeKey(entry.userId, entry.shopId, entry.customerId);
        if (key === expectedKey) {
          valid[expectedKey] = entry;
        }
      }
    }
    return valid;
  } catch {
    return {};
  }
}

export function loadScopedCombinedCheckoutAttempts(
  userId: string | number,
  shopId: string | number,
  override?: StorageLike | null
): {
  attempts: Record<string, StoredCombinedCheckoutAttempt>;
  storageAvailable: boolean;
  error: string | null;
} {
  const check = checkSessionStorageWritable(override);
  if (!check.available) {
    return { attempts: {}, storageAvailable: false, error: check.error };
  }
  const storage = resolveSessionStorage(override);
  if (!storage) {
    return { attempts: {}, storageAvailable: false, error: check.error };
  }
  try {
    const all = readAllCombinedAttempts(storage);
    const uid = String(userId);
    const sid = String(shopId);
    const scoped: Record<string, StoredCombinedCheckoutAttempt> = {};
    for (const [k, attempt] of Object.entries(all)) {
      if (attempt.userId === uid && attempt.shopId === sid) {
        scoped[k] = attempt;
      }
    }
    return { attempts: scoped, storageAvailable: true, error: null };
  } catch {
    return {
      attempts: {},
      storageAvailable: false,
      error: 'Unable to read pending combined checkout attempts from sessionStorage.',
    };
  }
}

export function saveScopedCombinedCheckoutAttempt(
  attempt: StoredCombinedCheckoutAttempt,
  override?: StorageLike | null
): { ok: boolean; error: string | null } {
  const storage = resolveSessionStorage(override);
  if (!storage) {
    return {
      ok: false,
      error: 'Browser sessionStorage is unavailable; combined checkout is blocked for financial safety.',
    };
  }
  try {
    const all = readAllCombinedAttempts(storage);
    const key = getPaymentAttemptScopeKey(attempt.userId, attempt.shopId, attempt.customerId);
    const next = { ...all, [key]: attempt };
    storage.setItem(PENDING_COMBINED_CHECKOUT_STORAGE_KEY, JSON.stringify(next));
    return { ok: true, error: null };
  } catch {
    return {
      ok: false,
      error: 'Unable to persist pending combined checkout attempt to sessionStorage.',
    };
  }
}

export function removeScopedCombinedCheckoutAttempt(
  userId: string | number,
  shopId: string | number,
  customerId: string | number,
  override?: StorageLike | null
): { ok: boolean; error: string | null } {
  const storage = resolveSessionStorage(override);
  if (!storage) {
    return { ok: false, error: 'Browser sessionStorage is unavailable.' };
  }
  try {
    const all = readAllCombinedAttempts(storage);
    const key = getPaymentAttemptScopeKey(userId, shopId, customerId);
    if (!(key in all)) return { ok: true, error: null };
    const next = { ...all };
    delete next[key];
    if (Object.keys(next).length === 0) {
      storage.removeItem(PENDING_COMBINED_CHECKOUT_STORAGE_KEY);
    } else {
      storage.setItem(PENDING_COMBINED_CHECKOUT_STORAGE_KEY, JSON.stringify(next));
    }
    return { ok: true, error: null };
  } catch {
    return { ok: false, error: 'Unable to update pending combined checkout storage.' };
  }
}

export async function reconcileCombinedCheckoutAttempt(
  attempt: StoredCombinedCheckoutAttempt,
  recentPayments: ReadonlyArray<UiCustomerPayment>,
  recentInvoices: ReadonlyArray<UiInvoice>
): Promise<CombinedReconciliationResult> {
  const { expectedInvoiceNumber, expectedPaymentNumber } = await computeDeterministicCombinedNumbers(
    attempt.shopId,
    attempt.customerId,
    attempt.idempotencyKey
  );

  const payMatches = recentPayments.filter(p => p.paymentNumber === expectedPaymentNumber);
  const invMatches = recentInvoices.filter(i => i.invoiceNumber === expectedInvoiceNumber);

  if (payMatches.length > 1 || invMatches.length > 1) {
    return {
      status: 'integrity_error',
      matchedInvoice: null,
      matchedPayment: null,
      reason: `Integrity error: multiple records matched ${expectedInvoiceNumber} / ${expectedPaymentNumber}. Inspect server records before retrying.`,
    };
  }

  if (payMatches.length === 0 && invMatches.length === 0) {
    return { status: 'unconfirmed', matchedInvoice: null, matchedPayment: null, reason: null };
  }

  if (payMatches.length !== 1 || invMatches.length !== 1) {
    return {
      status: 'integrity_error',
      matchedInvoice: null,
      matchedPayment: null,
      reason: `Integrity error: partial match for ${expectedInvoiceNumber} / ${expectedPaymentNumber}.`,
    };
  }

  const matchedPay = payMatches[0];
  const matchedInv = invMatches[0];
  if (matchedPay.customerId !== attempt.customerId || matchedInv.customerId !== attempt.customerId) {
    return {
      status: 'integrity_error',
      matchedInvoice: null,
      matchedPayment: null,
      reason: 'Integrity error: matched combined checkout belongs to a different customer.',
    };
  }

  return {
    status: 'matched',
    matchedInvoice: matchedInv,
    matchedPayment: matchedPay,
    reason: null,
  };
}

export function canStartStandardOrCreditCheckout(
  pendingAttempts: Readonly<Record<string, StoredCombinedCheckoutAttempt>>,
  context: {
    customerMode: 'walkin' | 'registered';
    userId?: string | number | null;
    shopId?: string | number | null;
    customerId?: string | number | null;
  }
): { allowed: boolean; pendingAttempt: StoredCombinedCheckoutAttempt | null; reason: string | null } {
  if (context.customerMode !== 'registered') {
    return { allowed: true, pendingAttempt: null, reason: null };
  }
  if (!context.userId || !context.shopId || !context.customerId) {
    return { allowed: true, pendingAttempt: null, reason: null };
  }
  const key = getPaymentAttemptScopeKey(context.userId, context.shopId, context.customerId);
  const existing = pendingAttempts[key] ?? null;
  if (!existing) {
    return { allowed: true, pendingAttempt: null, reason: null };
  }
  return {
    allowed: false,
    pendingAttempt: existing,
    reason:
      'A previous combined checkout for this customer has an unknown outcome. Reconcile or retry that exact checkout before submitting a Credit or standard invoice.',
  };
}
