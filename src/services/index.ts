import type { Invoice, Product, Store } from '../types';
import type { ShopProfileDto } from '../types/api';
import type { UiCustomerPayment, UiInvoice } from './businessAdapters';

export const emptyProductionStore: Store = {
  products: [],
  customers: [],
  suppliers: [],
  invoices: [],
  movements: [],
  purchases: [],
  staff: [{ name: 'Store Owner', role: 'Admin / Owner', active: true }],
  shop: 'AutoParts Pro',
  archives: [],
};

// Swap this adapter for an HTTP implementation when the backend API is available.
export interface StoreLoadResult {
  store: Store;
  corrupted: boolean;
  error: string | null;
  rawValue: string | null;
}

export interface StoreRepository {
  load(): Store;
  loadWithStatus(): StoreLoadResult;
  save(store: Store): boolean;
}

function cloneEmptyProductionStore(): Store {
  return {
    ...emptyProductionStore,
    staff: emptyProductionStore.staff.map(s => ({ ...s })),
    archives: [],
  };
}

export const localRepository: StoreRepository = {
  loadWithStatus() {
    let value: string | null = null;
    try {
      value = localStorage.getItem('autoparts-pro-v2');
    } catch (err) {
      return {
        store: cloneEmptyProductionStore(),
        corrupted: true,
        error: err instanceof Error ? err.message : 'Unable to access browser localStorage.',
        rawValue: null,
      };
    }

    if (value === null) {
      return {
        store: cloneEmptyProductionStore(),
        corrupted: false,
        error: null,
        rawValue: null,
      };
    }

    try {
      const parsed: unknown = JSON.parse(value);
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        return {
          store: cloneEmptyProductionStore(),
          corrupted: true,
          error: 'Stored data is not a valid Store object.',
          rawValue: value,
        };
      }
      const record = parsed as Record<string, unknown>;
      return {
        store: {
          products: Array.isArray(record.products) ? (record.products as Store['products']) : [],
          customers: Array.isArray(record.customers) ? (record.customers as Store['customers']) : [],
          suppliers: Array.isArray(record.suppliers) ? (record.suppliers as Store['suppliers']) : [],
          invoices: Array.isArray(record.invoices) ? (record.invoices as Store['invoices']) : [],
          movements: Array.isArray(record.movements) ? (record.movements as Store['movements']) : [],
          purchases: Array.isArray(record.purchases) ? (record.purchases as Store['purchases']) : [],
          staff:
            Array.isArray(record.staff) && record.staff.length > 0
              ? (record.staff as Store['staff'])
              : [{ name: 'Store Owner', role: 'Admin / Owner', active: true }],
          shop: typeof record.shop === 'string' && record.shop ? record.shop : 'AutoParts Pro',
          archives: Array.isArray(record.archives) ? (record.archives as Store['archives']) : [],
        },
        corrupted: false,
        error: null,
        rawValue: null,
      };
    } catch (err) {
      return {
        store: cloneEmptyProductionStore(),
        corrupted: true,
        error: err instanceof Error ? err.message : 'Malformed JSON in stored application data.',
        rawValue: value,
      };
    }
  },
  load() {
    return this.loadWithStatus().store;
  },
  save(store) {
    try {
      localStorage.setItem('autoparts-pro-v2', JSON.stringify(store));
      return true;
    } catch {
      return false;
    }
  },
};

export * from './reporting';

export const money = (n: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(n);

export const barcodeService = {
  find: (products: Product[], code: string) =>
    products.find(p => p.active && (p.barcode === code.trim() || p.sku.toLowerCase() === code.trim().toLowerCase())),
};

export const billingService = {
  calculate(items: { product: Product; qty: number }[], discount: number) {
    const subtotal = items.reduce((sum, i) => sum + i.product.price * i.qty, 0);
    const reduction = (subtotal * Math.min(100, Math.max(0, discount))) / 100;
    const tax = Math.round((subtotal - reduction) * 0.18);
    return { subtotal, discount: reduction, tax, total: subtotal - reduction + tax };
  },
};

export function downloadCSV(name: string, rows: Record<string, unknown>[]) {
  if (!rows.length) return;
  const escape = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const keys = Object.keys(rows[0]);
  const blob = new Blob(
    ['\uFEFF' + [keys.map(escape).join(','), ...rows.map(row => keys.map(k => escape(row[k])).join(','))].join('\n')],
    { type: 'text/csv;charset=utf-8;' }
  );
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${name.toLowerCase().replace(/[^a-z0-9]/g, '_')}_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

export function printInvoice(invoice: Invoice, shop: string) {
  const w = window.open('', '_blank');
  if (!w) return false;
  const safe = (s: string) =>
    (s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

  w.document.write(`<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Invoice #${safe(invoice.id)} - ${safe(shop)}</title>
  <style>
    * { box-sizing: border-box; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      margin: 0;
      padding: 36px 48px;
      color: #0f172a;
      background: #fff;
    }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-bottom: 2px solid #2563eb;
      padding-bottom: 20px;
    }
    .brand h1 {
      margin: 0;
      font-size: 26px;
      color: #1e3a8a;
      font-weight: 800;
      letter-spacing: -0.5px;
    }
    .brand p { margin: 4px 0 0; color: #64748b; font-size: 13px; }
    .inv-meta { text-align: right; }
    .inv-title { font-size: 22px; font-weight: 700; color: #2563eb; margin: 0; }
    .inv-no { font-size: 14px; color: #475569; margin: 4px 0; font-family: monospace; }
    .bill-to {
      margin: 28px 0;
      padding: 16px;
      background: #f8fafc;
      border-radius: 8px;
      font-size: 13px;
      line-height: 1.6;
    }
    table { width: 100%; border-collapse: collapse; margin: 24px 0; }
    th {
      background: #f1f5f9;
      color: #334155;
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      padding: 12px 14px;
      text-align: left;
    }
    td {
      padding: 12px 14px;
      border-bottom: 1px solid #e2e8f0;
      font-size: 13px;
    }
    .num { text-align: right; }
    .summary {
      width: 320px;
      margin-left: auto;
      margin-top: 20px;
      font-size: 13px;
    }
    .summary-row {
      display: flex;
      justify-content: space-between;
      padding: 6px 0;
      color: #475569;
    }
    .grand-total {
      display: flex;
      justify-content: space-between;
      padding: 12px 0;
      border-top: 2px solid #0f172a;
      margin-top: 8px;
      font-size: 16px;
      font-weight: 700;
      color: #0f172a;
    }
    .footer {
      margin-top: 48px;
      padding-top: 20px;
      border-top: 1px dashed #cbd5e1;
      text-align: center;
      font-size: 12px;
      color: #64748b;
    }
    @media print {
      body { padding: 20px; }
      @page { margin: 1.5cm; }
    }
  </style>
</head>
<body>
  <div class="header">
    <div class="brand">
      <h1>${safe(shop)}</h1>
      <p>Automobile Spares & Genuine Accessories</p>
      <p>Bengaluru, Karnataka · GSTIN: 29AAACS1234A1Z1</p>
    </div>
    <div class="inv-meta">
      <div class="inv-title">TAX INVOICE</div>
      <div class="inv-no">#${safe(invoice.id)}</div>
      <p style="margin:2px 0;font-size:12px;color:#64748b;">Date: ${new Date(invoice.date).toLocaleDateString('en-IN', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      })}</p>
      <p style="margin:2px 0;font-size:12px;color:#64748b;">Payment: <strong>${safe(invoice.method)}</strong></p>
    </div>
  </div>

  <div class="bill-to">
    <span style="font-weight:600;color:#0f172a;text-transform:uppercase;font-size:11px;letter-spacing:0.5px;">Billed To:</span><br>
    <strong style="font-size:15px;color:#0f172a;">${safe(invoice.customer)}</strong><br>
    ${invoice.phone ? `Phone: ${safe(invoice.phone)}<br>` : ''}
    Place of Supply: Karnataka (29)
  </div>

  <table>
    <thead>
      <tr>
        <th>#</th>
        <th>Item & Description</th>
        <th class="num">Rate</th>
        <th class="num">Qty</th>
        <th class="num">Amount</th>
      </tr>
    </thead>
    <tbody>
      ${invoice.items
        .map(
          (item, idx) => `
        <tr>
          <td style="color:#64748b;">${idx + 1}</td>
          <td>
            <strong>${safe(item.product.name)}</strong>
            <div style="font-size:11px;color:#64748b;margin-top:2px;">SKU: ${safe(item.product.sku)} · Rack: ${safe(
            item.product.rack
          )}</div>
          </td>
          <td class="num">${money(item.product.price)}</td>
          <td class="num font-semibold">${item.qty}</td>
          <td class="num font-semibold">${money(item.product.price * item.qty)}</td>
        </tr>
      `
        )
        .join('')}
    </tbody>
  </table>

  <div class="summary">
    <div class="summary-row"><span>Subtotal</span><span>${money(invoice.subtotal)}</span></div>
    ${invoice.discount > 0 ? `<div class="summary-row" style="color:#16a34a;"><span>Discount</span><span>-${money(invoice.discount)}</span></div>` : ''}
    <div class="summary-row"><span>GST (18%)</span><span>${money(invoice.tax)}</span></div>
    <div class="grand-total"><span>Grand Total</span><span>${money(invoice.total)}</span></div>
    <div class="summary-row"><span>Amount Paid</span><span>${money(invoice.paid)}</span></div>
    <div class="summary-row" style="font-weight:600;color:${invoice.total - invoice.paid > 0 ? '#b91c1c' : '#16a34a'};">
      <span>Balance Due</span><span>${money(invoice.total - invoice.paid)}</span>
    </div>
  </div>

  <div class="footer">
    <p>Thank you for choosing ${safe(shop)}! Genuine parts guaranteed.</p>
    <p style="font-size:11px;color:#94a3b8;">This is a computer-generated invoice. Subject to Bengaluru jurisdiction.</p>
  </div>

  <script>
    window.onload = function() {
      setTimeout(function() { window.print(); }, 250);
    }
  </script>
</body>
</html>`);
  w.document.close();
  return true;
}

function formatPrintableReference(
  rawNumber: string | null | undefined,
  internalPrefix: 'INV-IDEM-' | 'PAY-IDEM-',
  fallbackId: string,
  withHashPrefix: boolean
): string {
  const trimmed = (rawNumber || '').trim();
  if (!trimmed || trimmed.toUpperCase().startsWith(internalPrefix)) {
    return `#${fallbackId}`;
  }
  return withHashPrefix ? `#${trimmed}` : trimmed;
}

export function buildUiInvoiceHtml(invoice: UiInvoice, shopInfo: string | ShopProfileDto): string {
  const safe = (s: string) =>
    (s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

  const shopName = typeof shopInfo === 'string' ? shopInfo : shopInfo.name;
  const shopAddress = typeof shopInfo === 'string' ? '' : shopInfo.address || '';
  const shopPhone = typeof shopInfo === 'string' ? '' : shopInfo.phone || '';
  const shopGstin = typeof shopInfo === 'string' ? '' : shopInfo.gstin || '';
  const shopContactLine = [shopAddress, shopPhone ? `Phone: ${shopPhone}` : '', shopGstin ? `GSTIN: ${shopGstin}` : '']
    .filter(Boolean)
    .join(' · ');

  const displayInvoiceRef = formatPrintableReference(invoice.invoiceNumber, 'INV-IDEM-', invoice.id, true);

  const subtotal = Number(invoice.subtotal) || 0;
  const discount = Number(invoice.discountAmount) || 0;
  const tax = Number(invoice.taxAmount) || 0;
  const total = Number(invoice.totalAmount) || 0;
  const paid = Number(invoice.paidAmount) || 0;
  const balance = Number(invoice.balanceDue) || 0;

  const formattedDate = invoice.issuedAt
    ? new Date(invoice.issuedAt).toLocaleDateString('en-IN', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      })
    : 'Issued';

  return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Invoice ${safe(displayInvoiceRef)} - ${safe(shopName)}</title>
  <style>
    * { box-sizing: border-box; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      margin: 0;
      padding: 36px 48px;
      color: #0f172a;
      background: #fff;
    }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-bottom: 2px solid #2563eb;
      padding-bottom: 20px;
    }
    .brand h1 {
      margin: 0;
      font-size: 26px;
      color: #1e3a8a;
      font-weight: 800;
      letter-spacing: -0.5px;
    }
    .brand p { margin: 4px 0 0; color: #64748b; font-size: 13px; }
    .inv-meta { text-align: right; }
    .inv-title { font-size: 22px; font-weight: 700; color: #2563eb; margin: 0; }
    .inv-no { font-size: 14px; color: #475569; margin: 4px 0; font-family: monospace; }
    .bill-to {
      margin: 28px 0;
      padding: 16px;
      background: #f8fafc;
      border-radius: 8px;
      font-size: 13px;
      line-height: 1.6;
    }
    table { width: 100%; border-collapse: collapse; margin: 24px 0; }
    th {
      background: #f1f5f9;
      color: #334155;
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      padding: 12px 14px;
      text-align: left;
    }
    td {
      padding: 12px 14px;
      border-bottom: 1px solid #e2e8f0;
      font-size: 13px;
    }
    .num { text-align: right; }
    .summary {
      width: 320px;
      margin-left: auto;
      margin-top: 20px;
      font-size: 13px;
    }
    .summary-row {
      display: flex;
      justify-content: space-between;
      padding: 6px 0;
      color: #475569;
    }
    .grand-total {
      display: flex;
      justify-content: space-between;
      padding: 12px 0;
      border-top: 2px solid #0f172a;
      margin-top: 8px;
      font-size: 16px;
      font-weight: 700;
      color: #0f172a;
    }
    .footer {
      margin-top: 48px;
      padding-top: 20px;
      border-top: 1px dashed #cbd5e1;
      text-align: center;
      font-size: 12px;
      color: #64748b;
    }
    @media print {
      body { padding: 20px; }
      @page { margin: 1.5cm; }
    }
  </style>
</head>
<body>
  <div class="header">
    <div class="brand">
      <h1>${safe(shopName)}</h1>
      <p>Automobile Spares &amp; Genuine Accessories</p>
      ${shopContactLine ? `<p>${safe(shopContactLine)}</p>` : ''}
    </div>
    <div class="inv-meta">
      <div class="inv-title">TAX INVOICE</div>
      <div class="inv-no">${safe(displayInvoiceRef)}</div>
      <p style="margin:2px 0;font-size:12px;color:#64748b;">Date: ${safe(formattedDate)}</p>
      <p style="margin:2px 0;font-size:12px;color:#64748b;">Payment: <strong>${safe(invoice.paymentMethod)}</strong> (${safe(invoice.paymentStatus.toUpperCase())})</p>
      <p style="margin:2px 0;font-size:12px;color:#64748b;">Return Status: <strong>${safe(invoice.returnStatus.toUpperCase())}</strong></p>
    </div>
  </div>

  <div class="bill-to">
    <span style="font-weight:600;color:#0f172a;text-transform:uppercase;font-size:11px;letter-spacing:0.5px;">Billed To:</span><br>
    <strong style="font-size:15px;color:#0f172a;">${safe(invoice.customerName)}</strong><br>
    ${invoice.customerPhone ? `Phone: ${safe(invoice.customerPhone)}<br>` : ''}
  </div>

  <table>
    <thead>
      <tr>
        <th>#</th>
        <th>Item &amp; Description</th>
        <th class="num">Rate</th>
        <th class="num">Qty</th>
        <th class="num">Amount</th>
      </tr>
    </thead>
    <tbody>
      ${invoice.items
        .map(
          (item, idx) => `
        <tr>
          <td style="color:#64748b;">${idx + 1}</td>
          <td>
            <strong>${safe(item.productName)}</strong>
            ${item.sku ? `<div style="font-size:11px;color:#64748b;margin-top:2px;">SKU: ${safe(item.sku)}</div>` : ''}
          </td>
          <td class="num">${money(Number(item.unitPrice) || 0)}</td>
          <td class="num font-semibold">${item.quantity}</td>
          <td class="num font-semibold">${money(Number(item.lineTotal) || 0)}</td>
        </tr>
      `
        )
        .join('')}
    </tbody>
  </table>

  <div class="summary">
    <div class="summary-row"><span>Subtotal</span><span>${money(subtotal)}</span></div>
    ${discount > 0 ? `<div class="summary-row" style="color:#16a34a;"><span>Discount</span><span>-${money(discount)}</span></div>` : ''}
    <div class="summary-row"><span>GST (18%)</span><span>${money(tax)}</span></div>
    <div class="grand-total"><span>Grand Total</span><span>${money(total)}</span></div>
    <div class="summary-row"><span>Amount Paid</span><span>${money(paid)}</span></div>
    <div class="summary-row" style="font-weight:600;color:${balance > 0 ? '#b91c1c' : '#16a34a'};">
      <span>Balance Due</span><span>${money(balance)}</span>
    </div>
  </div>

  <div class="footer">
    <p>Thank you for choosing ${safe(shopName)}! Genuine parts guaranteed.</p>
    <p style="font-size:11px;color:#94a3b8;">This is a computer-generated invoice.</p>
  </div>

  <script>
    window.onload = function() {
      setTimeout(function() { window.print(); }, 250);
    }
  </script>
</body>
</html>`;
}

export function printUiInvoice(invoice: UiInvoice, shopInfo: string | ShopProfileDto) {
  const w = window.open('', '_blank');
  if (!w) return false;
  w.document.write(buildUiInvoiceHtml(invoice, shopInfo));
  w.document.close();
  return true;
}

export function buildPaymentReceiptHtml(
  payment: UiCustomerPayment,
  customer: { name: string; phone?: string },
  remainingBalance: string | number,
  shopInfo: string | ShopProfileDto
): string {
  const safe = (s: string) =>
    (s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

  const shopName = typeof shopInfo === 'string' ? shopInfo : shopInfo.name;
  const shopAddress = typeof shopInfo === 'string' ? '' : shopInfo.address || '';
  const shopPhone = typeof shopInfo === 'string' ? '' : shopInfo.phone || '';
  const shopGstin = typeof shopInfo === 'string' ? '' : shopInfo.gstin || '';
  const shopContactLine = [shopAddress, shopPhone ? `Phone: ${shopPhone}` : '', shopGstin ? `GSTIN: ${shopGstin}` : '']
    .filter(Boolean)
    .join(' · ');

  const paidDate = payment.paidAt
    ? new Date(payment.paidAt).toLocaleString('en-IN', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : 'Recorded';

  const amountNum = Number(payment.amount) || 0;
  const balanceNum = Number(remainingBalance) || 0;
  const displayPaymentRef = formatPrintableReference(payment.paymentNumber, 'PAY-IDEM-', payment.id, true);

  return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Payment Receipt ${safe(displayPaymentRef)} - ${safe(shopName)}</title>
  <style>
    * { box-sizing: border-box; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      margin: 0;
      padding: 36px 48px;
      color: #0f172a;
      background: #fff;
    }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-bottom: 2px solid #2563eb;
      padding-bottom: 20px;
    }
    .brand h1 { margin: 0; font-size: 24px; color: #1e3a8a; font-weight: 800; }
    .brand p { margin: 4px 0 0; color: #64748b; font-size: 13px; }
    .meta { text-align: right; }
    .title { font-size: 20px; font-weight: 700; color: #2563eb; margin: 0; }
    .rec-no { font-size: 14px; color: #475569; margin: 4px 0; font-family: monospace; }
    .box {
      margin: 24px 0;
      padding: 16px;
      background: #f8fafc;
      border-radius: 8px;
      font-size: 13px;
      line-height: 1.6;
    }
    table { width: 100%; border-collapse: collapse; margin: 20px 0; }
    th {
      background: #f1f5f9;
      color: #334155;
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      padding: 10px 14px;
      text-align: left;
    }
    td { padding: 10px 14px; border-bottom: 1px solid #e2e8f0; font-size: 13px; }
    .num { text-align: right; font-family: monospace; }
    .summary { width: 320px; margin-left: auto; margin-top: 16px; font-size: 13px; }
    .summary-row { display: flex; justify-content: space-between; padding: 6px 0; color: #475569; }
    .total-row {
      display: flex;
      justify-content: space-between;
      padding: 10px 0;
      border-top: 2px solid #0f172a;
      margin-top: 6px;
      font-size: 16px;
      font-weight: 700;
      color: #0f172a;
    }
    .footer {
      margin-top: 40px;
      padding-top: 16px;
      border-top: 1px dashed #cbd5e1;
      text-align: center;
      font-size: 12px;
      color: #64748b;
    }
    @media print {
      body { padding: 20px; }
      @page { margin: 1.5cm; }
    }
  </style>
</head>
<body>
  <div class="header">
    <div class="brand">
      <h1>${safe(shopName)}</h1>
      <p>Automobile Spares &amp; Genuine Accessories</p>
      ${shopContactLine ? `<p>${safe(shopContactLine)}</p>` : ''}
    </div>
    <div class="meta">
      <div class="title">PAYMENT RECEIPT</div>
      <div class="rec-no">${safe(displayPaymentRef)}</div>
      <p style="margin:2px 0;font-size:12px;color:#64748b;">Date: ${safe(paidDate)}</p>
      <p style="margin:2px 0;font-size:12px;color:#64748b;">Method: <strong>${safe(payment.paymentMethod)}</strong></p>
    </div>
  </div>

  <div class="box">
    <strong style="color:#475569;text-transform:uppercase;font-size:11px;letter-spacing:0.5px;">Received From</strong><br>
    <span style="font-size:15px;font-weight:700;color:#0f172a;">${safe(customer.name)}</span><br>
    ${customer.phone ? `Phone: ${safe(customer.phone)}<br>` : ''}
    ${payment.createdByName ? `Recorded By: ${safe(payment.createdByName)}<br>` : ''}
    ${payment.notes ? `Notes: ${safe(payment.notes)}` : ''}
  </div>

  <table>
    <thead>
      <tr>
        <th>Invoice Number</th>
        <th class="num">Allocated Amount</th>
      </tr>
    </thead>
    <tbody>
      ${payment.allocations
        .map(
          alloc => `<tr>
            <td style="font-family:monospace;font-weight:600;">${safe(
              formatPrintableReference(alloc.invoiceNumber, 'INV-IDEM-', alloc.invoiceId, false)
            )}</td>
            <td class="num">${safe(money(Number(alloc.allocatedAmount) || 0))}</td>
          </tr>`
        )
        .join('')}
    </tbody>
  </table>

  <div class="summary">
    <div class="total-row"><span>Amount Received</span><span>${safe(money(amountNum))}</span></div>
    <div class="summary-row" style="font-weight:600;color:${balanceNum > 0 ? '#b91c1c' : '#16a34a'};">
      <span>Remaining Customer Balance</span><span>${safe(money(balanceNum))}</span>
    </div>
  </div>

  <div class="footer">
    <p>Thank you for your payment to ${safe(shopName)}.</p>
    <p style="font-size:11px;color:#94a3b8;">This is a computer-generated payment receipt.</p>
  </div>

  <script>
    window.onload = function() {
      setTimeout(function() { window.print(); }, 250);
    }
  </script>
</body>
</html>`;
}

export function printCustomerPaymentReceipt(
  payment: UiCustomerPayment,
  customer: { name: string; phone?: string },
  remainingBalance: string | number,
  shopInfo: string | ShopProfileDto
): boolean {
  const w = window.open('', '_blank');
  if (!w) return false;
  w.document.write(buildPaymentReceiptHtml(payment, customer, remainingBalance, shopInfo));
  w.document.close();
  return true;
}
