import test from 'node:test';
import assert from 'node:assert/strict';

import { mapCombinedCheckoutResponseToUi } from '../businessAdapters.ts';
import { buildCombinedReceiptViewModel } from '../../components/payments/combinedReceiptSummary.ts';
import type { CombinedCheckoutResponse } from '../../types/api.ts';

function makeCombinedDto(opts: {
  invoiceNumber?: string;
  newTotal: string;
  newPaid: string;
  newBalance: string;
  newStatus: 'paid' | 'partial' | 'unpaid';
  paymentAmount: string;
  customerBalance: string;
  oldAllocations?: Array<{ id: number; invoiceId: number; invoiceNumber: string; allocated: string; remainingAfter: string; statusAfter: 'paid' | 'partial' | 'unpaid' }>;
}): CombinedCheckoutResponse {
  const allocations = [
    ...(opts.oldAllocations ?? []).map(o => ({
      id: o.id,
      invoice_id: o.invoiceId,
      invoice_number: o.invoiceNumber,
      allocated_amount: o.allocated,
    })),
    ...(Number(opts.newPaid) > 0
      ? [
          {
            id: 900,
            invoice_id: 99,
            invoice_number: opts.invoiceNumber ?? 'INV-2026-0099',
            allocated_amount: opts.newPaid,
          },
        ]
      : []),
  ];

  return {
    invoice: {
      id: 99,
      shop_id: 2,
      invoice_number: opts.invoiceNumber ?? 'INV-2026-0099',
      customer_id: 12,
      customer_name: 'Ramesh Motors',
      customer_phone: '9000011111',
      issued_at: '2026-12-17T09:00:00Z',
      subtotal: '100.00',
      discount_amount: '0.00',
      tax_amount: '18.00',
      total_amount: opts.newTotal,
      paid_amount: opts.newPaid,
      balance_due: opts.newBalance,
      payment_method: 'Cash',
      payment_status: opts.newStatus,
      return_status: 'none',
      created_by_user_id: 1,
      created_at: '2026-12-17T09:00:00Z',
      items: [
        {
          id: 501,
          shop_id: 2,
          invoice_id: 99,
          product_id: 7,
          product_name: 'Oil Filter',
          sku: 'OF-100',
          quantity: 1,
          unit_price: '100.00',
          line_total: '100.00',
        },
      ],
    },
    payment: {
      id: 55,
      shop_id: 2,
      payment_number: 'PAY-IDEM-1234',
      customer_id: 12,
      amount: opts.paymentAmount,
      payment_method: 'Cash',
      paid_at: '2026-12-17T09:00:00Z',
      notes: '',
      created_by_user_id: 1,
      created_by_name: 'Owner',
      created_at: '2026-12-17T09:00:00Z',
      allocations,
    },
    customer_balance: opts.customerBalance,
    updated_invoices: (opts.oldAllocations ?? []).map(o => ({
      id: o.invoiceId,
      invoice_number: o.invoiceNumber,
      paid_amount: o.allocated,
      balance_due: o.remainingAfter,
      payment_status: o.statusAfter,
    })),
  };
}

test('Scenario A: Old dues ₹108 + new purchase ₹118, collect ₹108', () => {
  const dto = makeCombinedDto({
    invoiceNumber: 'INV-IDEM-1234',
    newTotal: '118.00',
    newPaid: '0.00',
    newBalance: '118.00',
    newStatus: 'unpaid',
    paymentAmount: '108.00',
    customerBalance: '118.00',
    oldAllocations: [
      {
        id: 1,
        invoiceId: 41,
        invoiceNumber: 'INV-41',
        allocated: '108.00',
        remainingAfter: '0.00',
        statusAfter: 'paid',
      },
    ],
  });

  const vm = buildCombinedReceiptViewModel(mapCombinedCheckoutResponseToUi(dto));
  assert.equal(vm.displayInvoiceLabel, '#99');
  assert.equal(vm.previousDuesPaidPaise, 10800);
  assert.equal(vm.newPurchaseTotalPaise, 11800);
  assert.equal(vm.newPurchasePaidPaise, 0);
  assert.equal(vm.newPurchasePendingPaise, 11800);
  assert.equal(vm.receivedTodayPaise, 10800);
  assert.equal(vm.remainingToCollectPaise, 11800);
  assert.equal(vm.overallStatus, 'PARTIALLY PAID');
  assert.equal(vm.previousDuesStatus, 'PAID');
  assert.equal(vm.newPurchaseStatus, 'PAYMENT PENDING');
  assert.equal(vm.previousDuesMessage, 'Previous dues are fully paid.');
  assert.equal(vm.newPurchaseMessage, '₹118 is still pending for the new purchase.');
});

test('Scenario B: Old dues ₹108 + new purchase ₹118, collect ₹226', () => {
  const dto = makeCombinedDto({
    newTotal: '118.00',
    newPaid: '118.00',
    newBalance: '0.00',
    newStatus: 'paid',
    paymentAmount: '226.00',
    customerBalance: '0.00',
    oldAllocations: [
      {
        id: 1,
        invoiceId: 41,
        invoiceNumber: 'INV-41',
        allocated: '108.00',
        remainingAfter: '0.00',
        statusAfter: 'paid',
      },
    ],
  });

  const vm = buildCombinedReceiptViewModel(mapCombinedCheckoutResponseToUi(dto));
  assert.equal(vm.displayInvoiceLabel, 'INV-2026-0099');
  assert.equal(vm.receivedTodayPaise, 22600);
  assert.equal(vm.remainingToCollectPaise, 0);
  assert.equal(vm.overallStatus, 'PAID');
  assert.equal(vm.previousDuesStatus, 'PAID');
  assert.equal(vm.newPurchaseStatus, 'PAID');
  assert.equal(vm.previousDuesMessage, 'Previous dues are fully paid.');
  assert.equal(vm.newPurchaseMessage, 'New purchase is fully paid.');
});

test('Scenario C: Old dues ₹108 + new purchase ₹118, collect ₹150', () => {
  const dto = makeCombinedDto({
    newTotal: '118.00',
    newPaid: '42.00',
    newBalance: '76.00',
    newStatus: 'partial',
    paymentAmount: '150.00',
    customerBalance: '76.00',
    oldAllocations: [
      {
        id: 1,
        invoiceId: 41,
        invoiceNumber: 'INV-41',
        allocated: '108.00',
        remainingAfter: '0.00',
        statusAfter: 'paid',
      },
    ],
  });

  const vm = buildCombinedReceiptViewModel(mapCombinedCheckoutResponseToUi(dto));
  assert.equal(vm.previousDuesPaidPaise, 10800);
  assert.equal(vm.newPurchasePaidPaise, 4200);
  assert.equal(vm.newPurchasePendingPaise, 7600);
  assert.equal(vm.receivedTodayPaise, 15000);
  assert.equal(vm.remainingToCollectPaise, 7600);
  assert.equal(vm.overallStatus, 'PARTIALLY PAID');
  assert.equal(vm.previousDuesStatus, 'PAID');
  assert.equal(vm.newPurchaseStatus, 'PARTIALLY PAID');
  assert.equal(vm.previousDuesMessage, 'Previous dues are fully paid.');
  assert.equal(vm.newPurchaseMessage, '₹76 is still pending for the new purchase.');
});

test('Scenario D: No previous dues, new purchase ₹118 paid fully', () => {
  const dto = makeCombinedDto({
    newTotal: '118.00',
    newPaid: '118.00',
    newBalance: '0.00',
    newStatus: 'paid',
    paymentAmount: '118.00',
    customerBalance: '0.00',
    oldAllocations: [],
  });

  const vm = buildCombinedReceiptViewModel(mapCombinedCheckoutResponseToUi(dto));
  assert.equal(vm.previousDuesStatus, null);
  assert.equal(vm.previousDuesPaidPaise, 0);
  assert.equal(vm.newPurchaseStatus, 'PAID');
  assert.equal(vm.overallStatus, 'PAID');
  assert.equal(vm.remainingToCollectPaise, 0);
  assert.equal(vm.newPurchaseMessage, 'New purchase is fully paid.');
});

test('Scenario E: No previous dues, new purchase ₹118 partially paid ₹50', () => {
  const dto = makeCombinedDto({
    newTotal: '118.00',
    newPaid: '50.00',
    newBalance: '68.00',
    newStatus: 'partial',
    paymentAmount: '50.00',
    customerBalance: '68.00',
    oldAllocations: [],
  });

  const vm = buildCombinedReceiptViewModel(mapCombinedCheckoutResponseToUi(dto));
  assert.equal(vm.previousDuesStatus, null);
  assert.equal(vm.newPurchasePaidPaise, 5000);
  assert.equal(vm.newPurchasePendingPaise, 6800);
  assert.equal(vm.newPurchaseStatus, 'PARTIALLY PAID');
  assert.equal(vm.overallStatus, 'PARTIALLY PAID');
  assert.equal(vm.remainingToCollectPaise, 6800);
  assert.equal(vm.newPurchaseMessage, '₹68 is still pending for the new purchase.');
});
