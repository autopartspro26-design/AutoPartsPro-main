import { parseMoneyToPaise } from '../../services/businessAdapters';
import type { CreateCustomerPaymentRequest, PaymentCollectionMethod } from '../../types/api';
import { getPaymentAttemptScopeKey, type AmbiguousPaymentAttempt } from './paymentAttemptState';

export const PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY = 'autoparts-pro-pending-customer-payments-v1';

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

const VALID_METHODS: ReadonlySet<string> = new Set<PaymentCollectionMethod>(['Cash', 'UPI', 'Card']);
const PAY_IDEM_PATTERN = /^PAY-IDEM-[0-9A-F]{16}$/;

function resolveSessionStorage(override?: StorageLike | null): StorageLike | null {
  if (override !== undefined) return override;
  try {
    return typeof globalThis.sessionStorage !== 'undefined' ? globalThis.sessionStorage : null;
  } catch {
    return null;
  }
}

export function isValidPendingPaymentPayload(raw: unknown): raw is CreateCustomerPaymentRequest {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return false;
  const obj = raw as Record<string, unknown>;

  const amountVal = obj.amount;
  if (typeof amountVal !== 'string' && typeof amountVal !== 'number') return false;
  const amountPaise = parseMoneyToPaise(amountVal);
  if (amountPaise === null || amountPaise <= 0) return false;

  if (typeof obj.payment_method !== 'string' || !VALID_METHODS.has(obj.payment_method)) {
    return false;
  }

  if (obj.notes !== undefined && obj.notes !== null && typeof obj.notes !== 'string') {
    return false;
  }

  if (!Array.isArray(obj.allocations) || obj.allocations.length === 0) {
    return false;
  }

  let allocSum = 0;
  const seenInvoices = new Set<number>();
  for (const entry of obj.allocations) {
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
    allocSum += allocPaise;
  }

  return allocSum === amountPaise;
}

export function isValidAmbiguousPaymentAttempt(raw: unknown): raw is AmbiguousPaymentAttempt {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return false;
  const obj = raw as Record<string, unknown>;

  if (typeof obj.userId !== 'string' || !obj.userId.trim()) return false;
  if (typeof obj.shopId !== 'string' || !obj.shopId.trim()) return false;
  if (typeof obj.customerId !== 'string' || !obj.customerId.trim()) return false;
  if (typeof obj.idempotencyKey !== 'string' || !obj.idempotencyKey.trim()) return false;
  if (typeof obj.expectedPaymentNumber !== 'string' || !PAY_IDEM_PATTERN.test(obj.expectedPaymentNumber)) {
    return false;
  }
  if (typeof obj.startedAtMs !== 'number' || !Number.isFinite(obj.startedAtMs) || obj.startedAtMs <= 0) {
    return false;
  }
  return isValidPendingPaymentPayload(obj.payload);
}

function readAllRawAttempts(storage: StorageLike): {
  map: Record<string, AmbiguousPaymentAttempt>;
  hadCorruption: boolean;
} {
  const rawJson = storage.getItem(PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY);
  if (!rawJson) {
    return { map: {}, hadCorruption: false };
  }
  try {
    const parsed: unknown = JSON.parse(rawJson);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { map: {}, hadCorruption: true };
    }
    const valid: Record<string, AmbiguousPaymentAttempt> = {};
    let hadCorruption = false;
    for (const [key, entry] of Object.entries(parsed as Record<string, unknown>)) {
      if (isValidAmbiguousPaymentAttempt(entry)) {
        const expectedKey = getPaymentAttemptScopeKey(entry.userId, entry.shopId, entry.customerId);
        if (key === expectedKey) {
          valid[expectedKey] = entry;
        } else {
          hadCorruption = true;
        }
      } else {
        hadCorruption = true;
      }
    }
    return { map: valid, hadCorruption };
  } catch {
    return { map: {}, hadCorruption: true };
  }
}

export function checkSessionStorageWritable(override?: StorageLike | null): {
  available: boolean;
  error: string | null;
} {
  const storage = resolveSessionStorage(override);
  if (!storage) {
    return {
      available: false,
      error:
        'Browser sessionStorage is unavailable. New customer payment attempts are blocked because uncertain payment outcomes cannot survive a page reload.',
    };
  }
  const probeKey = `${PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY}:probe`;
  try {
    storage.setItem(probeKey, '1');
    storage.removeItem(probeKey);
    return { available: true, error: null };
  } catch {
    return {
      available: false,
      error:
        'Browser sessionStorage is blocked or full. New customer payment attempts are blocked because uncertain payment outcomes cannot survive a page reload.',
    };
  }
}

export function loadScopedPendingPaymentAttempts(
  userId: string | number,
  shopId: string | number,
  override?: StorageLike | null
): {
  attempts: Record<string, AmbiguousPaymentAttempt>;
  storageAvailable: boolean;
  error: string | null;
} {
  const storage = resolveSessionStorage(override);
  if (!storage) {
    return {
      attempts: {},
      storageAvailable: false,
      error:
        'Browser sessionStorage is unavailable. New customer payment attempts are blocked because uncertain payment outcomes cannot survive a page reload.',
    };
  }
  try {
    const { map } = readAllRawAttempts(storage);
    const uid = String(userId);
    const sid = String(shopId);
    const scoped: Record<string, AmbiguousPaymentAttempt> = {};
    for (const [key, attempt] of Object.entries(map)) {
      if (attempt.userId === uid && attempt.shopId === sid) {
        scoped[key] = attempt;
      }
    }
    return { attempts: scoped, storageAvailable: true, error: null };
  } catch {
    return {
      attempts: {},
      storageAvailable: false,
      error:
        'Unable to read pending payment attempts from sessionStorage. New payment attempts are blocked for financial safety.',
    };
  }
}

export function saveScopedPendingPaymentAttempt(
  attempt: AmbiguousPaymentAttempt,
  override?: StorageLike | null
): { ok: boolean; error: string | null } {
  const storage = resolveSessionStorage(override);
  if (!storage) {
    return {
      ok: false,
      error:
        'Browser sessionStorage is unavailable; unable to persist pending payment attempt safely across reloads.',
    };
  }
  try {
    const { map } = readAllRawAttempts(storage);
    const key = getPaymentAttemptScopeKey(attempt.userId, attempt.shopId, attempt.customerId);
    const nextMap: Record<string, AmbiguousPaymentAttempt> = {
      ...map,
      [key]: {
        userId: attempt.userId,
        shopId: attempt.shopId,
        customerId: attempt.customerId,
        idempotencyKey: attempt.idempotencyKey,
        expectedPaymentNumber: attempt.expectedPaymentNumber,
        payload: attempt.payload,
        startedAtMs: attempt.startedAtMs,
      },
    };
    storage.setItem(PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY, JSON.stringify(nextMap));
    return { ok: true, error: null };
  } catch {
    return {
      ok: false,
      error:
        'Unable to save pending payment attempt to sessionStorage. New payment attempts are blocked until storage is available.',
    };
  }
}

export function removeScopedPendingPaymentAttempt(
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
    const { map } = readAllRawAttempts(storage);
    const key = getPaymentAttemptScopeKey(userId, shopId, customerId);
    if (!(key in map)) {
      return { ok: true, error: null };
    }
    const nextMap = { ...map };
    delete nextMap[key];
    if (Object.keys(nextMap).length === 0) {
      storage.removeItem(PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY);
    } else {
      storage.setItem(PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY, JSON.stringify(nextMap));
    }
    return { ok: true, error: null };
  } catch {
    return { ok: false, error: 'Unable to update pending payment storage.' };
  }
}
