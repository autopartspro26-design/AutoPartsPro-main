import assert from 'node:assert/strict';
import test from 'node:test';

import { buildPaymentReceiptHtml, buildUiInvoiceHtml, printCustomerPaymentReceipt } from '../index';
import type { UiCustomerPayment, UiInvoice } from '../businessAdapters';

const samplePayment: UiCustomerPayment = {
  id: '15',
  paymentNumber: 'PAY-2026-0015',
  customerId: '8',
  amount: '600.00',
  paymentMethod: 'UPI',
  paidAt: '2026-12-15T10:30:00Z',
  notes: 'UPI Ref #9988',
  createdByUserId: '2',
  createdByName: 'Asha Staff',
  allocations: [
    { id: '1', invoiceId: '101', invoiceNumber: 'INV-101', allocatedAmount: '400.00' },
    { id: '2', invoiceId: '102', invoiceNumber: 'INV-102', allocatedAmount: '200.00' },
  ],
};

test('buildPaymentReceiptHtml renders payment details, allocations, remaining balance, and escapes HTML', () => {
  const html = buildPaymentReceiptHtml(
    samplePayment,
    { name: 'Ramesh <Auto>', phone: '9876543210' },
    '300.00',
    {
      id: 1,
      name: 'Apex Spares',
      gstin: '29ABCDE1234F1Z5',
      address: 'MG Road',
      phone: '0801234567',
      is_active: true,
      created_at: null,
      updated_at: null,
    }
  );

  assert.match(html, /PAYMENT RECEIPT/);
  assert.match(html, /#PAY-2026-0015/);
  assert.match(html, /UPI/);
  assert.match(html, /Ramesh &lt;Auto&gt;/);
  assert.match(html, /9876543210/);
  assert.match(html, /UPI Ref #9988/);
  assert.match(html, /INV-101/);
  assert.match(html, /INV-102/);
  assert.match(html, /600/);
  assert.match(html, /300/);
  assert.match(html, /Apex Spares/);
});

test('printCustomerPaymentReceipt opens print window and handles popup blocking', () => {
  const written: string[] = [];
  let closed = false;
  (globalThis as Record<string, unknown>).window = {
    open: () => ({
      document: {
        write: (s: string) => written.push(s),
        close: () => {
          closed = true;
        },
      },
    }),
  };

  const ok = printCustomerPaymentReceipt(
    samplePayment,
    { name: 'Ramesh', phone: '9876543210' },
    '0.00',
    'Apex Spares'
  );
  assert.equal(ok, true);
  assert.equal(closed, true);
  assert.equal(written.length, 1);
  assert.match(written[0], /window\.print\(\)/);

  (globalThis as Record<string, unknown>).window = { open: () => null };
  const blocked = printCustomerPaymentReceipt(
    samplePayment,
    { name: 'Ramesh' },
    '0.00',
    'Apex Spares'
  );
  assert.equal(blocked, false);
});

test('buildUiInvoiceHtml strips internal INV-IDEM- prefix while preserving legitimate numbers and financials', () => {
  const baseInvoice: UiInvoice = {
    id: '99',
    invoiceNumber: 'INV-IDEM-1234',
    customerId: '12',
    customerName: 'Ramesh Motors',
    customerPhone: '9000011111',
    issuedAt: '2026-12-17T09:00:00Z',
    subtotal: '100.00',
    discountAmount: '0.00',
    taxAmount: '18.00',
    totalAmount: '118.00',
    paidAmount: '42.00',
    balanceDue: '76.00',
    paymentMethod: 'Cash',
    paymentStatus: 'partial',
    returnStatus: 'none',
    createdByUserId: '1',
    totalUnits: 1,
    items: [
      {
        id: '501',
        productId: '7',
        productName: 'Oil Filter',
        sku: 'OF-100',
        quantity: 1,
        unitPrice: '100.00',
        lineTotal: '100.00',
      },
    ],
  };

  const sanitizedHtml = buildUiInvoiceHtml(baseInvoice, 'Apex Spares');
  assert.equal(/INV-IDEM-/i.test(sanitizedHtml), false);
  assert.match(sanitizedHtml, /#99/);
  assert.match(sanitizedHtml, /118/);
  assert.match(sanitizedHtml, /42/);
  assert.match(sanitizedHtml, /76/);

  const normalHtml = buildUiInvoiceHtml(
    { ...baseInvoice, invoiceNumber: 'INV-2026-0099' },
    'Apex Spares'
  );
  assert.match(normalHtml, /#INV-2026-0099/);
});

test('buildPaymentReceiptHtml strips internal PAY-IDEM- and INV-IDEM- prefixes while keeping legitimate references', () => {
  const idemPayment: UiCustomerPayment = {
    ...samplePayment,
    id: '55',
    paymentNumber: 'PAY-IDEM-1234',
    amount: '150.00',
    allocations: [
      { id: '1', invoiceId: '41', invoiceNumber: 'INV-41', allocatedAmount: '108.00' },
      { id: '2', invoiceId: '99', invoiceNumber: 'INV-IDEM-1234', allocatedAmount: '42.00' },
    ],
  };

  const html = buildPaymentReceiptHtml(
    idemPayment,
    { name: 'Ramesh Motors', phone: '9000011111' },
    '76.00',
    'Apex Spares'
  );
  assert.equal(/PAY-IDEM-/i.test(html), false);
  assert.equal(/INV-IDEM-/i.test(html), false);
  assert.match(html, /#55/);
  assert.match(html, /INV-41/);
  assert.match(html, /#99/);
  assert.match(html, /150/);
  assert.match(html, /76/);
});
