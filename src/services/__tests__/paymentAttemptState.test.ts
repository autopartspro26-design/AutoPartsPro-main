import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import test from 'node:test';

import {
  canRetryAmbiguousAttempt,
  classifyPaymentSubmitError,
  computeDeterministicPaymentNumber,
  getPaymentAttemptScopeKey,
  isSamePaymentPayload,
  reconcileAmbiguousAttempt,
  type AmbiguousPaymentAttempt,
} from '../../components/payments/paymentAttemptState';
import {
  loadScopedPendingPaymentAttempts,
  removeScopedPendingPaymentAttempt,
  saveScopedPendingPaymentAttempt,
  type StorageLike,
} from '../../components/payments/paymentAttemptStorage';
import { ApiError } from '../apiClient';
import type { UiCustomerPayment } from '../businessAdapters';
import type { CreateCustomerPaymentRequest } from '../../types/api';

const basePayload: CreateCustomerPaymentRequest = {
  amount: '500.00',
  payment_method: 'Cash',
  notes: 'Counter cash',
  allocations: [
    { invoice_id: 10, allocated_amount: '300.00' },
    { invoice_id: 11, allocated_amount: '200.00' },
  ],
};

test('computeDeterministicPaymentNumber matches backend SHA-256 PAY-IDEM format exactly', async () => {
  const shopId = 7;
  const customerId = 42;
  const idemKey = 'idem-key-xyz-999';

  const expectedBackend =
    'PAY-IDEM-' +
    createHash('sha256').update(`${shopId}:${customerId}:${idemKey}`, 'utf8').digest('hex').slice(0, 16).toUpperCase();

  const actual = await computeDeterministicPaymentNumber(shopId, customerId, idemKey);
  assert.equal(actual, expectedBackend);
  assert.match(actual, /^PAY-IDEM-[0-9A-F]{16}$/);
});

test('user, shop, and customer scoped store preserves attempts across modal close/reopen and isolates tenants', async () => {
  const expectedNumber = await computeDeterministicPaymentNumber('1', '10', 'idem-shop1-cust10');
  const attemptStore: Record<string, AmbiguousPaymentAttempt> = {};

  const attempt: AmbiguousPaymentAttempt = {
    userId: '5',
    shopId: '1',
    customerId: '10',
    idempotencyKey: 'idem-shop1-cust10',
    expectedPaymentNumber: expectedNumber,
    payload: basePayload,
    startedAtMs: Date.parse('2026-12-15T10:00:00Z'),
  };

  attemptStore[getPaymentAttemptScopeKey('5', '1', '10')] = attempt;
  const reopened = attemptStore[getPaymentAttemptScopeKey('5', '1', '10')];
  assert.equal(reopened?.idempotencyKey, 'idem-shop1-cust10');
  assert.deepEqual(reopened?.payload, basePayload);

  // Different user, shop, or customer has separate slot
  assert.equal(attemptStore[getPaymentAttemptScopeKey('6', '1', '10')], undefined);
  assert.equal(attemptStore[getPaymentAttemptScopeKey('5', '1', '11')], undefined);
  assert.equal(attemptStore[getPaymentAttemptScopeKey('5', '2', '10')], undefined);

  assert.equal(
    canRetryAmbiguousAttempt(attempt, basePayload, { userId: '6', shopId: '1', customerId: '10' }).allowed,
    false
  );
  assert.equal(
    canRetryAmbiguousAttempt(attempt, basePayload, { userId: '5', shopId: '2', customerId: '10' }).allowed,
    false
  );
  assert.equal(
    canRetryAmbiguousAttempt(attempt, basePayload, { userId: '5', shopId: '1', customerId: '11' }).allowed,
    false
  );
});

test('canRetryAmbiguousAttempt blocks modified payloads and allows exact retry with preserved key', async () => {
  const expectedNumber = await computeDeterministicPaymentNumber('1', '10', 'idem-orig-123');
  const attempt: AmbiguousPaymentAttempt = {
    userId: '5',
    shopId: '1',
    customerId: '10',
    idempotencyKey: 'idem-orig-123',
    expectedPaymentNumber: expectedNumber,
    payload: basePayload,
    startedAtMs: Date.parse('2026-12-15T10:00:00Z'),
  };

  const sameOrderChanged: CreateCustomerPaymentRequest = {
    amount: '500.00',
    payment_method: 'Cash',
    notes: 'Counter cash',
    allocations: [
      { invoice_id: 11, allocated_amount: '200.00' },
      { invoice_id: 10, allocated_amount: '300.00' },
    ],
  };
  assert.equal(isSamePaymentPayload(attempt.payload, sameOrderChanged), true);
  assert.equal(
    canRetryAmbiguousAttempt(attempt, sameOrderChanged, { userId: '5', shopId: '1', customerId: '10' }).allowed,
    true
  );
  assert.equal(attempt.idempotencyKey, 'idem-orig-123');

  const editedMethod: CreateCustomerPaymentRequest = { ...basePayload, payment_method: 'UPI' };
  const editedAmount: CreateCustomerPaymentRequest = {
    ...basePayload,
    amount: '400.00',
    allocations: [{ invoice_id: 10, allocated_amount: '400.00' }],
  };
  const editedNotes: CreateCustomerPaymentRequest = { ...basePayload, notes: 'Edited note' };

  for (const modified of [editedMethod, editedAmount, editedNotes, null]) {
    const check = canRetryAmbiguousAttempt(attempt, modified, {
      userId: '5',
      shopId: '1',
      customerId: '10',
    });
    assert.equal(check.allowed, false);
    assert.ok(check.reason && check.reason.includes('idempotency key'));
  }
});

test('reconcileAmbiguousAttempt uses deterministic payment number and rejects earlier identical, duplicate, or cross-customer records', async () => {
  const expectedNumber = await computeDeterministicPaymentNumber('1', '10', 'idem-det-456');
  const attempt: AmbiguousPaymentAttempt = {
    userId: '5',
    shopId: '1',
    customerId: '10',
    idempotencyKey: 'idem-det-456',
    expectedPaymentNumber: expectedNumber,
    payload: basePayload,
    startedAtMs: Date.parse('2026-12-15T10:00:00Z'),
  };

  assert.equal((await reconcileAmbiguousAttempt(attempt, [])).status, 'unconfirmed');

  const earlierIdenticalPayment: UiCustomerPayment = {
    id: '1',
    paymentNumber: 'PAY-UNRELATED-9999',
    customerId: '10',
    amount: '500.00',
    paymentMethod: 'Cash',
    paidAt: '2026-12-15T09:59:45Z',
    notes: 'Counter cash',
    createdByUserId: '5',
    createdByName: 'Owner',
    allocations: [
      { id: '1', invoiceId: '10', invoiceNumber: 'INV-10', allocatedAmount: '300.00' },
      { id: '2', invoiceId: '11', invoiceNumber: 'INV-11', allocatedAmount: '200.00' },
    ],
  };
  assert.equal((await reconcileAmbiguousAttempt(attempt, [earlierIdenticalPayment])).status, 'unconfirmed');

  const exactMatch: UiCustomerPayment = {
    ...earlierIdenticalPayment,
    id: '2',
    paymentNumber: expectedNumber,
    paidAt: '2026-12-15T10:00:02Z',
  };
  const matchedRes = await reconcileAmbiguousAttempt(attempt, [earlierIdenticalPayment, exactMatch]);
  assert.equal(matchedRes.status, 'matched');
  assert.equal(matchedRes.matchedPayment?.paymentNumber, expectedNumber);

  const dupMatch: UiCustomerPayment = { ...exactMatch, id: '3' };
  assert.equal((await reconcileAmbiguousAttempt(attempt, [exactMatch, dupMatch])).status, 'integrity_error');

  const wrongCustomerMatch: UiCustomerPayment = { ...exactMatch, customerId: '999' };
  assert.equal((await reconcileAmbiguousAttempt(attempt, [wrongCustomerMatch])).status, 'integrity_error');
});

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

test('HTTP 500, 502, 503, 504, 408, 429, and network timeout preserve pending attempt and block replacement', async () => {
  const storage = createMemStorage();
  const idemKey = 'idem-ambiguous-http';
  const attempt: AmbiguousPaymentAttempt = {
    userId: '5',
    shopId: '1',
    customerId: '10',
    idempotencyKey: idemKey,
    expectedPaymentNumber: await computeDeterministicPaymentNumber('1', '10', idemKey),
    payload: basePayload,
    startedAtMs: Date.now(),
  };

  const ambiguousErrors: unknown[] = [
    new ApiError(500, 'Internal Server Error'),
    new ApiError(502, 'Bad Gateway'),
    new ApiError(503, 'Service Unavailable'),
    new ApiError(504, 'Gateway Timeout'),
    new ApiError(408, 'Request Timeout'),
    new ApiError(429, 'Too Many Requests'),
    new TypeError('Failed to fetch (network timeout)'),
  ];

  for (const err of ambiguousErrors) {
    assert.equal(saveScopedPendingPaymentAttempt(attempt, storage).ok, true);
    const classified = classifyPaymentSubmitError(err);
    assert.equal(classified.disposition, 'ambiguous');
    // Preserved attempt remains in sessionStorage
    const loaded = loadScopedPendingPaymentAttempts('5', '1', storage);
    const key = getPaymentAttemptScopeKey('5', '1', '10');
    assert.equal(loaded.attempts[key]?.idempotencyKey, idemKey);

    // Preserved attempt cannot be replaced with a new modified payload
    const modified: CreateCustomerPaymentRequest = { ...basePayload, payment_method: 'UPI' };
    assert.equal(
      canRetryAmbiguousAttempt(loaded.attempts[key] ?? null, modified, {
        userId: '5',
        shopId: '1',
        customerId: '10',
      }).allowed,
      false
    );
  }
});

test('HTTP 400/401/403/404/422 clear only intended customer attempt; HTTP 409 triggers reconciliation', async () => {
  const storage = createMemStorage();
  const a10: AmbiguousPaymentAttempt = {
    userId: '5',
    shopId: '1',
    customerId: '10',
    idempotencyKey: 'idem-cust-10',
    expectedPaymentNumber: await computeDeterministicPaymentNumber('1', '10', 'idem-cust-10'),
    payload: basePayload,
    startedAtMs: Date.now(),
  };
  const a11: AmbiguousPaymentAttempt = {
    userId: '5',
    shopId: '1',
    customerId: '11',
    idempotencyKey: 'idem-cust-11',
    expectedPaymentNumber: await computeDeterministicPaymentNumber('1', '11', 'idem-cust-11'),
    payload: basePayload,
    startedAtMs: Date.now(),
  };

  for (const definiteErr of [
    new ApiError(400, 'Validation failed'),
    new ApiError(401, 'Unauthorized'),
    new ApiError(403, 'Forbidden'),
    new ApiError(404, 'Customer not found'),
    new ApiError(422, 'Unprocessable Entity'),
  ]) {
    saveScopedPendingPaymentAttempt(a10, storage);
    saveScopedPendingPaymentAttempt(a11, storage);

    const classified = classifyPaymentSubmitError(definiteErr);
    assert.ok(
      classified.disposition === 'definite_stale_400' ||
        classified.disposition === 'definite_rejection'
    );
    // Clear only customer 10; customer 11 remains intact
    removeScopedPendingPaymentAttempt('5', '1', '10', storage);
    const loaded = loadScopedPendingPaymentAttempts('5', '1', storage);
    assert.equal(loaded.attempts[getPaymentAttemptScopeKey('5', '1', '10')], undefined);
    assert.equal(loaded.attempts[getPaymentAttemptScopeKey('5', '1', '11')]?.idempotencyKey, 'idem-cust-11');
  }

  // HTTP 409 routes to reconcile_409 and deterministic reconciliation matches PAY-IDEM-...
  const conflictClassified = classifyPaymentSubmitError(new ApiError(409, 'Duplicate payment submission.'));
  assert.equal(conflictClassified.disposition, 'reconcile_409');
  const reconciled = await reconcileAmbiguousAttempt(a10, [
    {
      id: '99',
      paymentNumber: a10.expectedPaymentNumber,
      customerId: '10',
      amount: '500.00',
      paymentMethod: 'Cash',
      paidAt: new Date().toISOString(),
      notes: 'Counter cash',
      createdByUserId: '5',
      createdByName: 'Owner',
      allocations: [
        { id: '1', invoiceId: '10', invoiceNumber: 'INV-10', allocatedAmount: '300.00' },
        { id: '2', invoiceId: '11', invoiceNumber: 'INV-11', allocatedAmount: '200.00' },
      ],
    },
  ]);
  assert.equal(reconciled.status, 'matched');
});
