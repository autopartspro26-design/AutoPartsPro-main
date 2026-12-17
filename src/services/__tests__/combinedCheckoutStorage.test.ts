import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import test from 'node:test';

import {
  canStartStandardOrCreditCheckout,
  computeDeterministicCombinedNumbers,
  loadScopedCombinedCheckoutAttempts,
  PENDING_COMBINED_CHECKOUT_STORAGE_KEY,
  reconcileCombinedCheckoutAttempt,
  removeScopedCombinedCheckoutAttempt,
  saveScopedCombinedCheckoutAttempt,
  type StoredCombinedCheckoutAttempt,
} from '../../components/payments/combinedCheckoutStorage';
import { getPaymentAttemptScopeKey } from '../../components/payments/paymentAttemptState';
import type { StorageLike } from '../../components/payments/paymentAttemptStorage';
import {
  canRetryCombinedCheckoutAttempt,
  type UiCustomerPayment,
  type UiInvoice,
} from '../businessAdapters';
import type { CombinedCheckoutRequest } from '../../types/api';

function createMemStorage(): StorageLike {
  const m = new Map<string, string>();
  return {
    getItem: k => m.get(k) ?? null,
    setItem: (k, v) => {
      m.set(k, v);
    },
    removeItem: k => {
      m.delete(k);
    },
  };
}

const samplePayload: CombinedCheckoutRequest = {
  customer_id: 12,
  discount_percent: 5,
  payment_method: 'UPI',
  total_tendered: '600.00',
  notes: 'Old + New',
  items: [{ product_id: 5, quantity: 2 }],
  old_invoice_allocations: [{ invoice_id: 41, allocated_amount: '400.00' }],
  new_invoice_allocated_amount: '200.00',
};

test('computeDeterministicCombinedNumbers matches backend SHA-256 INV-IDEM and PAY-IDEM', async () => {
  const nums = await computeDeterministicCombinedNumbers(2, 12, 'cc-key-99');
  const digest = createHash('sha256').update('2:12:cc-key-99', 'utf8').digest('hex').slice(0, 16).toUpperCase();
  assert.equal(nums.expectedInvoiceNumber, `INV-IDEM-${digest}`);
  assert.equal(nums.expectedPaymentNumber, `PAY-IDEM-${digest}`);
});

test('combined checkout sessionStorage reload restoration isolates user, shop, and customer and rejects corruption', async () => {
  const storage = createMemStorage();
  const nums1 = await computeDeterministicCombinedNumbers('2', '12', 'k1');
  const a1: StoredCombinedCheckoutAttempt = {
    userId: '1',
    shopId: '2',
    customerId: '12',
    idempotencyKey: 'k1',
    ...nums1,
    payload: samplePayload,
    startedAtMs: Date.now(),
  };
  const aOtherShop: StoredCombinedCheckoutAttempt = {
    ...a1,
    shopId: '3',
    ...(await computeDeterministicCombinedNumbers('3', '12', 'k2')),
    idempotencyKey: 'k2',
  };

  assert.equal(saveScopedCombinedCheckoutAttempt(a1, storage).ok, true);
  assert.equal(saveScopedCombinedCheckoutAttempt(aOtherShop, storage).ok, true);

  // Reload for (user 1, shop 2): only a1 is restored
  const loaded = loadScopedCombinedCheckoutAttempts('1', '2', storage);
  assert.equal(loaded.storageAvailable, true);
  assert.equal(Object.keys(loaded.attempts).length, 1);
  assert.deepEqual(loaded.attempts[getPaymentAttemptScopeKey('1', '2', '12')], a1);

  // Different user (9) restores nothing
  assert.deepEqual(loadScopedCombinedCheckoutAttempts('9', '2', storage).attempts, {});

  // Modified payload cannot reuse existing attempt
  assert.equal(
    canRetryCombinedCheckoutAttempt(a1, { ...samplePayload, total_tendered: '700.00' }, {
      userId: '1',
      shopId: '2',
      customerId: '12',
    }).allowed,
    false
  );

  // Corrupt JSON handled safely
  storage.setItem(PENDING_COMBINED_CHECKOUT_STORAGE_KEY, '{corrupt');
  assert.deepEqual(loadScopedCombinedCheckoutAttempts('1', '2', storage).attempts, {});

  // Storage unavailable blocks
  assert.equal(loadScopedCombinedCheckoutAttempts('1', '2', null).storageAvailable, false);
});

test('reconcileCombinedCheckoutAttempt matches exact INV-IDEM + PAY-IDEM and handles unconfirmed/integrity errors', async () => {
  const nums = await computeDeterministicCombinedNumbers('2', '12', 'k-rec');
  const attempt: StoredCombinedCheckoutAttempt = {
    userId: '1',
    shopId: '2',
    customerId: '12',
    idempotencyKey: 'k-rec',
    ...nums,
    payload: samplePayload,
    startedAtMs: Date.now(),
  };

  // Missing from server history -> unconfirmed
  const unconf = await reconcileCombinedCheckoutAttempt(attempt, [], []);
  assert.equal(unconf.status, 'unconfirmed');

  const inv: UiInvoice = {
    id: '99',
    invoiceNumber: nums.expectedInvoiceNumber,
    customerId: '12',
    customerName: 'Ramesh',
    customerPhone: '9000011111',
    issuedAt: '2026-12-17T09:00:00Z',
    subtotal: '423.73',
    discountAmount: '0.00',
    taxAmount: '76.00',
    totalAmount: '499.73',
    paidAmount: '200.00',
    balanceDue: '299.73',
    paymentMethod: 'UPI',
    paymentStatus: 'partial',
    returnStatus: 'none',
    createdByUserId: '1',
    totalUnits: 2,
    items: [],
  };
  const pay: UiCustomerPayment = {
    id: '55',
    paymentNumber: nums.expectedPaymentNumber,
    customerId: '12',
    amount: '600.00',
    paymentMethod: 'UPI',
    paidAt: '2026-12-17T09:00:00Z',
    notes: 'Old + New',
    createdByUserId: '1',
    createdByName: 'Owner',
    allocations: [
      { id: '1', invoiceId: '41', invoiceNumber: 'INV-41', allocatedAmount: '400.00' },
      { id: '2', invoiceId: '99', invoiceNumber: nums.expectedInvoiceNumber, allocatedAmount: '200.00' },
    ],
  };

  // Partial match (only payment without invoice) -> integrity_error
  assert.equal((await reconcileCombinedCheckoutAttempt(attempt, [pay], [])).status, 'integrity_error');

  // Exact match -> matched
  const matched = await reconcileCombinedCheckoutAttempt(attempt, [pay], [inv]);
  assert.equal(matched.status, 'matched');
  assert.equal(matched.matchedInvoice?.invoiceNumber, nums.expectedInvoiceNumber);
  assert.equal(matched.matchedPayment?.paymentNumber, nums.expectedPaymentNumber);

  // Cleanup removes only target scope
  const storage = createMemStorage();
  saveScopedCombinedCheckoutAttempt(attempt, storage);
  removeScopedCombinedCheckoutAttempt('1', '2', '12', storage);
  assert.deepEqual(loadScopedCombinedCheckoutAttempts('1', '2', storage).attempts, {});
});

test('canStartStandardOrCreditCheckout blocks Credit/standard bypass for active pending customer while allowing others', async () => {
  const storage = createMemStorage();
  const numsA = await computeDeterministicCombinedNumbers('2', '12', 'k-cust-a');
  const attemptA: StoredCombinedCheckoutAttempt = {
    userId: '1',
    shopId: '2',
    customerId: '12',
    idempotencyKey: 'k-cust-a',
    ...numsA,
    payload: samplePayload,
    startedAtMs: Date.now(),
  };
  saveScopedCombinedCheckoutAttempt(attemptA, storage);

  // Simulated customer switch & reload restoration
  const restoredMap = loadScopedCombinedCheckoutAttempts('1', '2', storage).attempts;

  // Customer A (id 12) cannot bypass via Credit or standard invoice
  const blockCustA = canStartStandardOrCreditCheckout(restoredMap, {
    customerMode: 'registered',
    userId: '1',
    shopId: '2',
    customerId: '12',
  });
  assert.equal(blockCustA.allowed, false);
  assert.equal(blockCustA.pendingAttempt?.idempotencyKey, 'k-cust-a');

  // Unrelated Customer B (id 13) and Walk-in mode remain unaffected
  assert.equal(
    canStartStandardOrCreditCheckout(restoredMap, {
      customerMode: 'registered',
      userId: '1',
      shopId: '2',
      customerId: '13',
    }).allowed,
    true
  );
  assert.equal(
    canStartStandardOrCreditCheckout(restoredMap, {
      customerMode: 'walkin',
      userId: '1',
      shopId: '2',
      customerId: '12',
    }).allowed,
    true
  );
});
