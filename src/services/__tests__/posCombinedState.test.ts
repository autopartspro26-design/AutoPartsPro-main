import assert from 'node:assert/strict';
import test from 'node:test';

import { computeNextPosCombinedState } from '../../components/payments/posCombinedState.ts';
import type { UiInvoice } from '../businessAdapters.ts';

function makeOpenInvoice(id: string, issuedAt: string, balanceDue: string): UiInvoice {
  return {
    id,
    invoiceNumber: `INV-${id}`,
    customerId: '12',
    customerName: 'Ramesh Motors',
    customerPhone: '9000011111',
    issuedAt,
    subtotal: balanceDue,
    discountAmount: '0.00',
    taxAmount: '0.00',
    totalAmount: balanceDue,
    paidAmount: '0.00',
    balanceDue,
    paymentMethod: 'Credit',
    paymentStatus: 'unpaid',
    returnStatus: 'none',
    createdByUserId: '1',
    totalUnits: 1,
    items: [],
  };
}

test('computeNextPosCombinedState transitions cleanly from ₹0 to ₹50 across ₹68 + ₹71 invoices', () => {
  const openInvoices = [
    makeOpenInvoice('1', '2026-12-01T10:00:00Z', '68.00'),
    makeOpenInvoice('2', '2026-12-05T10:00:00Z', '71.00'),
  ];

  // Step 1: Initial empty / ₹0 state
  const s0 = computeNextPosCombinedState({
    nextPayment: '',
    currentAutoMode: true,
    currentOldAllocations: {},
    currentNewInvoiceAllocInput: '',
    openInvoices,
    newInvoiceTotalPaise: 0,
    hasPendingAttempt: false,
  });
  assert.equal(s0.autoMode, true);
  assert.deepEqual(s0.oldAllocations, {});
  assert.equal(s0.newInvoiceAllocInput, '0.00');

  // Step 2: User enters ₹50 in Received Today
  const s50 = computeNextPosCombinedState({
    nextPayment: '50',
    currentAutoMode: s0.autoMode,
    currentOldAllocations: s0.oldAllocations,
    currentNewInvoiceAllocInput: s0.newInvoiceAllocInput,
    openInvoices,
    newInvoiceTotalPaise: 0,
    hasPendingAttempt: false,
  });
  assert.equal(s50.autoMode, true);
  assert.deepEqual(s50.oldAllocations, { '1': '50.00' });
  assert.equal(s50.newInvoiceAllocInput, '0.00');
});

test('computeNextPosCombinedState resets manual ₹68+₹71 override on ₹0/empty so next ₹50 entry auto-allocates ₹50', () => {
  const openInvoices = [
    makeOpenInvoice('1', '2026-12-01T10:00:00Z', '68.00'),
    makeOpenInvoice('2', '2026-12-05T10:00:00Z', '71.00'),
  ];

  // User had manual allocations (e.g. clicked Full on both invoices) and clears Received Today to 0
  const cleared = computeNextPosCombinedState({
    nextPayment: '0',
    currentAutoMode: false,
    currentOldAllocations: { '1': '68.00', '2': '71.00' },
    currentNewInvoiceAllocInput: '0.00',
    openInvoices,
    newInvoiceTotalPaise: 0,
    hasPendingAttempt: false,
  });
  assert.equal(cleared.autoMode, true);
  assert.deepEqual(cleared.oldAllocations, {});
  assert.equal(cleared.newInvoiceAllocInput, '0.00');

  // Now user types ₹50 -> allocates ₹50 to Invoice 1 and ₹0 to Invoice 2
  const next50 = computeNextPosCombinedState({
    nextPayment: '50',
    currentAutoMode: cleared.autoMode,
    currentOldAllocations: cleared.oldAllocations,
    currentNewInvoiceAllocInput: cleared.newInvoiceAllocInput,
    openInvoices,
    newInvoiceTotalPaise: 0,
    hasPendingAttempt: false,
  });
  assert.equal(next50.autoMode, true);
  assert.deepEqual(next50.oldAllocations, { '1': '50.00' });
  assert.equal(next50.newInvoiceAllocInput, '0.00');
});

test('computeNextPosCombinedState preserves deliberate manual override and never mutates pending attempts', () => {
  const openInvoices = [
    makeOpenInvoice('1', '2026-12-01T10:00:00Z', '68.00'),
    makeOpenInvoice('2', '2026-12-05T10:00:00Z', '71.00'),
  ];

  const manual = computeNextPosCombinedState({
    nextPayment: '71',
    currentAutoMode: false,
    currentOldAllocations: { '2': '71.00' },
    currentNewInvoiceAllocInput: '0.00',
    openInvoices,
    newInvoiceTotalPaise: 0,
    hasPendingAttempt: false,
  });
  assert.equal(manual.autoMode, false);
  assert.deepEqual(manual.oldAllocations, { '2': '71.00' });

  const pendingLocked = computeNextPosCombinedState({
    nextPayment: '50',
    currentAutoMode: false,
    currentOldAllocations: { '1': '68.00', '2': '71.00' },
    currentNewInvoiceAllocInput: '0.00',
    openInvoices,
    newInvoiceTotalPaise: 0,
    hasPendingAttempt: true,
  });
  assert.deepEqual(pendingLocked.oldAllocations, { '1': '68.00', '2': '71.00' });
});
