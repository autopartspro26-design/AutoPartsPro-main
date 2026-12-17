import assert from 'node:assert/strict';
import test from 'node:test';

import {
  computeDeterministicPaymentNumber,
  getPaymentAttemptScopeKey,
  reconcileAmbiguousAttempt,
  type AmbiguousPaymentAttempt,
} from '../../components/payments/paymentAttemptState';
import {
  checkSessionStorageWritable,
  loadScopedPendingPaymentAttempts,
  PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY,
  removeScopedPendingPaymentAttempt,
  saveScopedPendingPaymentAttempt,
  type StorageLike,
} from '../../components/payments/paymentAttemptStorage';
import type { UiCustomerPayment } from '../businessAdapters';

function createMemoryStorage(): StorageLike & { dump: () => Record<string, string> } {
  const store = new Map<string, string>();
  return {
    getItem: key => store.get(key) ?? null,
    setItem: (key, val) => {
      store.set(key, val);
    },
    removeItem: key => {
      store.delete(key);
    },
    dump: () => Object.fromEntries(store.entries()),
  };
}

async function makeAttempt(userId: string, shopId: string, customerId: string, startedAtMs: number): Promise<AmbiguousPaymentAttempt> {
  const idemKey = `idem-${userId}-${shopId}-${customerId}`;
  return {
    userId,
    shopId,
    customerId,
    idempotencyKey: idemKey,
    expectedPaymentNumber: await computeDeterministicPaymentNumber(shopId, customerId, idemKey),
    payload: {
      amount: '450.00',
      payment_method: 'UPI',
      notes: 'GPay',
      allocations: [{ invoice_id: 21, allocated_amount: '450.00' }],
    },
    startedAtMs,
  };
}

test('browser reload restoration preserves user/shop/customer scoped attempts and isolates other tenants', async () => {
  const storage = createMemoryStorage();
  const a1 = await makeAttempt('1', '10', '100', Date.parse('2026-12-15T10:00:00Z'));
  const aOtherUser = await makeAttempt('2', '10', '100', Date.parse('2026-12-15T10:01:00Z'));
  const aOtherShop = await makeAttempt('1', '20', '100', Date.parse('2026-12-15T10:02:00Z'));

  assert.equal(saveScopedPendingPaymentAttempt(a1, storage).ok, true);
  assert.equal(saveScopedPendingPaymentAttempt(aOtherUser, storage).ok, true);
  assert.equal(saveScopedPendingPaymentAttempt(aOtherShop, storage).ok, true);

  // Simulated browser reload: load for user 1, shop 10
  const restored = loadScopedPendingPaymentAttempts('1', '10', storage);
  assert.equal(restored.storageAvailable, true);
  assert.equal(Object.keys(restored.attempts).length, 1);
  const key = getPaymentAttemptScopeKey('1', '10', '100');
  assert.deepEqual(restored.attempts[key], a1);

  // Ensure no tokens/credentials are persisted
  const serialized = storage.getItem(PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY) || '';
  assert.equal(serialized.includes('access_token'), false);
  assert.equal(serialized.includes('refresh_token'), false);
});

test('malformed storage data is handled safely without crashing or leaking invalid entries', async () => {
  const storage = createMemoryStorage();

  // 1. Corrupt JSON
  storage.setItem(PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY, '{not-valid-json');
  const resCorrupt = loadScopedPendingPaymentAttempts('1', '10', storage);
  assert.equal(resCorrupt.storageAvailable, true);
  assert.deepEqual(resCorrupt.attempts, {});

  // 2. Mix of invalid entry (negative/mismatched allocation) and valid entry
  const validAttempt = await makeAttempt('1', '10', '105', Date.parse('2026-12-15T10:00:00Z'));
  const validKey = getPaymentAttemptScopeKey('1', '10', '105');
  storage.setItem(
    PENDING_PAYMENT_ATTEMPTS_STORAGE_KEY,
    JSON.stringify({
      [validKey]: validAttempt,
      '1:10:999': {
        userId: '1',
        shopId: '10',
        customerId: '999',
        idempotencyKey: 'bad',
        expectedPaymentNumber: 'NOT-PAY-IDEM',
        payload: { amount: '-10.00', payment_method: 'Cash', allocations: [] },
        startedAtMs: 123,
      },
    })
  );

  const resMixed = loadScopedPendingPaymentAttempts('1', '10', storage);
  assert.equal(Object.keys(resMixed.attempts).length, 1);
  assert.deepEqual(resMixed.attempts[validKey], validAttempt);
});

test('old/expired unresolved attempts are NOT discarded and must still be reconciled', async () => {
  const storage = createMemoryStorage();
  // 30 days old attempt
  const thirtyDaysAgo = Date.now() - 30 * 24 * 60 * 60 * 1000;
  const oldAttempt = await makeAttempt('1', '10', '100', thirtyDaysAgo);

  assert.equal(saveScopedPendingPaymentAttempt(oldAttempt, storage).ok, true);
  const restored = loadScopedPendingPaymentAttempts('1', '10', storage);
  const key = getPaymentAttemptScopeKey('1', '10', '100');
  assert.deepEqual(restored.attempts[key], oldAttempt);

  // Unconfirmed reconciliation preserves storage
  const unconfirmed = await reconcileAmbiguousAttempt(oldAttempt, []);
  assert.equal(unconfirmed.status, 'unconfirmed');
  assert.deepEqual(loadScopedPendingPaymentAttempts('1', '10', storage).attempts[key], oldAttempt);

  // Confirmed deterministic reconciliation clears storage
  const matchedPayment: UiCustomerPayment = {
    id: '50',
    paymentNumber: oldAttempt.expectedPaymentNumber,
    customerId: '100',
    amount: '450.00',
    paymentMethod: 'UPI',
    paidAt: new Date(thirtyDaysAgo + 2000).toISOString(),
    notes: 'GPay',
    createdByUserId: '1',
    createdByName: 'Owner',
    allocations: [{ id: '1', invoiceId: '21', invoiceNumber: 'INV-21', allocatedAmount: '450.00' }],
  };
  const matched = await reconcileAmbiguousAttempt(oldAttempt, [matchedPayment]);
  assert.equal(matched.status, 'matched');
  assert.equal(removeScopedPendingPaymentAttempt('1', '10', '100', storage).ok, true);
  assert.equal(loadScopedPendingPaymentAttempts('1', '10', storage).attempts[key], undefined);
});

test('sessionStorage unavailable or write failure blocks new attempts clearly', async () => {
  const nullCheck = checkSessionStorageWritable(null);
  assert.equal(nullCheck.available, false);
  assert.match(nullCheck.error || '', /blocked/i);

  const throwingStorage: StorageLike = {
    getItem: () => null,
    setItem: () => {
      throw new Error('QuotaExceededError');
    },
    removeItem: () => {},
  };

  const probeFail = checkSessionStorageWritable(throwingStorage);
  assert.equal(probeFail.available, false);

  const attempt = await makeAttempt('1', '10', '100', Date.now());
  const saveFail = saveScopedPendingPaymentAttempt(attempt, throwingStorage);
  assert.equal(saveFail.ok, false);
  assert.match(saveFail.error || '', /blocked/i);

  // Successful payment cleanup removes only the target customer's attempt
  const mem = createMemoryStorage();
  const a1 = await makeAttempt('1', '10', '100', Date.now());
  const a2 = await makeAttempt('1', '10', '101', Date.now());
  saveScopedPendingPaymentAttempt(a1, mem);
  saveScopedPendingPaymentAttempt(a2, mem);
  removeScopedPendingPaymentAttempt('1', '10', '100', mem);
  const remaining = loadScopedPendingPaymentAttempts('1', '10', mem);
  assert.equal(remaining.attempts[getPaymentAttemptScopeKey('1', '10', '100')], undefined);
  assert.deepEqual(remaining.attempts[getPaymentAttemptScopeKey('1', '10', '101')], a2);
});
