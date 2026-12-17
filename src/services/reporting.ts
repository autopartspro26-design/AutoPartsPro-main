import type {
  Movement,
  PeriodReportData,
  ProductReconciliation,
  ReportingPeriod,
  SixMonthArchive,
  Store,
} from '../types';

export type MovementKind =
  | 'purchase'
  | 'return'
  | 'restock'
  | 'sale'
  | 'adjustment_in'
  | 'adjustment_out'
  | 'other';

export function classifyMovement(m: Movement): MovementKind {
  if (m.quantity === 0) return 'other';
  if (m.quantity > 0) {
    if (/^Purchase(d)? from /i.test(m.reason)) return 'purchase';
    if (/^Return(ed)? (invoice #)?/i.test(m.reason)) return 'return';
    if (/Barcode (stock receipt|Inward Restock)/i.test(m.reason)) return 'restock';
    return 'adjustment_in';
  }
  if (/^(Sold on |INV-)/i.test(m.reason)) return 'sale';
  return 'adjustment_out';
}

const pad2 = (n: number) => String(n).padStart(2, '0');

export function toLocalDateInput(d = new Date()): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

export function toLocalMonthInput(d = new Date()): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}`;
}

export function getCurrentSixMonthKey(d = new Date()): string {
  return `${d.getFullYear()}-${d.getMonth() < 6 ? 'H1' : 'H2'}`;
}

export function buildDailyPeriod(dateStr: string, now = new Date()): ReportingPeriod {
  const [y, m, day] = dateStr.split('-').map(Number);
  const year = y || now.getFullYear();
  const month = (m || now.getMonth() + 1) - 1;
  const date = day || now.getDate();
  const start = new Date(year, month, date, 0, 0, 0, 0);
  const end = new Date(year, month, date, 23, 59, 59, 999);
  return {
    key: `${year}-${pad2(month + 1)}-${pad2(date)}`,
    label: start.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }),
    scope: 'daily',
    startDate: start.toISOString(),
    endDate: end.toISOString(),
    isCompleted: now.getTime() > end.getTime(),
  };
}

export function buildMonthlyPeriod(monthStr: string, now = new Date()): ReportingPeriod {
  const [y, m] = monthStr.split('-').map(Number);
  const year = y || now.getFullYear();
  const month = (m || now.getMonth() + 1) - 1;
  const start = new Date(year, month, 1, 0, 0, 0, 0);
  const end = new Date(year, month + 1, 0, 23, 59, 59, 999);
  return {
    key: `${year}-${pad2(month + 1)}`,
    label: start.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }),
    scope: 'monthly',
    startDate: start.toISOString(),
    endDate: end.toISOString(),
    isCompleted: now.getTime() > end.getTime(),
  };
}

export function buildSixMonthPeriod(periodKey: string, now = new Date()): ReportingPeriod {
  const match = /^(\d{4})-(H1|H2)$/.exec(periodKey);
  const year = match ? Number(match[1]) : now.getFullYear();
  const half = match ? match[2] : now.getMonth() < 6 ? 'H1' : 'H2';
  const startMonth = half === 'H1' ? 0 : 6;
  const endMonth = half === 'H1' ? 5 : 11;
  const start = new Date(year, startMonth, 1, 0, 0, 0, 0);
  const end = new Date(year, endMonth + 1, 0, 23, 59, 59, 999);
  return {
    key: `${year}-${half}`,
    label: half === 'H1' ? `Jan – Jun ${year} (H1)` : `Jul – Dec ${year} (H2)`,
    scope: 'six_month',
    startDate: start.toISOString(),
    endDate: end.toISOString(),
    isCompleted: now.getTime() > end.getTime(),
  };
}

export function getAvailableSixMonthPeriods(store: Store, now = new Date()): ReportingPeriod[] {
  const keys = new Set<string>();
  const currentKey = getCurrentSixMonthKey(now);
  keys.add(currentKey);

  // Always include the immediately preceding six-month period so completed H1/H2 is inspectable
  const prevDate = new Date(now.getFullYear(), now.getMonth() - 6, 15);
  keys.add(getCurrentSixMonthKey(prevDate));

  const addDate = (iso: string) => {
    const d = new Date(iso);
    if (!Number.isNaN(d.getTime())) {
      keys.add(getCurrentSixMonthKey(d));
    }
  };

  store.invoices.forEach(i => addDate(i.date));
  store.purchases.forEach(p => addDate(p.date));
  store.movements.forEach(m => addDate(m.date));
  (store.archives || []).forEach(a => keys.add(a.periodKey));

  return Array.from(keys)
    .sort((a, b) => b.localeCompare(a))
    .map(k => buildSixMonthPeriod(k, now));
}

export function getPendingArchivePeriods(store: Store, now = new Date()): ReportingPeriod[] {
  const archivedKeys = new Set((store.archives || []).map(a => a.periodKey));
  return getAvailableSixMonthPeriods(store, now).filter(period => {
    if (!period.isCompleted || archivedKeys.has(period.key)) return false;
    const startMs = Date.parse(period.startDate);
    const endMs = Date.parse(period.endDate);
    const hasActivity =
      store.invoices.some(i => {
        const t = Date.parse(i.date);
        return t >= startMs && t <= endMs;
      }) ||
      store.purchases.some(p => {
        const t = Date.parse(p.date);
        return t >= startMs && t <= endMs;
      }) ||
      store.movements.some(m => {
        const t = Date.parse(m.date);
        return t >= startMs && t <= endMs;
      });
    return hasActivity;
  });
}

function inRange(iso: string, startMs: number, endMs: number): boolean {
  const t = Date.parse(iso);
  return !Number.isNaN(t) && t >= startMs && t <= endMs;
}

/**
 * Computes authoritative product-wise and transaction-wise report data for any reporting period.
 * Stock intake and outgoing quantities are derived exclusively from `store.movements` to prevent
 * double-counting purchases or sales invoices alongside their corresponding movements.
 */
export function generatePeriodReport(store: Store, period: ReportingPeriod): PeriodReportData {
  const startMs = Date.parse(period.startDate);
  const endMs = Date.parse(period.endDate);

  const invoices = store.invoices.filter(i => inRange(i.date, startMs, endMs));
  const activeInvoices = invoices.filter(i => !i.returned);
  const returnedInvoices = invoices.filter(i => Boolean(i.returned));
  const purchases = store.purchases.filter(p => inRange(p.date, startMs, endMs));
  const movements = store.movements.filter(m => inRange(m.date, startMs, endMs));

  const adjustments = movements.filter(m => {
    const kind = classifyMovement(m);
    return kind === 'restock' || kind === 'adjustment_in' || kind === 'adjustment_out';
  });

  const productRows: ProductReconciliation[] = store.products
    .filter(p => p.active || p.stock !== 0 || store.movements.some(m => (m.productId ? m.productId === p.id : m.product === p.name)))
    .map(p => {
      const matchesProduct = (m: Movement) => (m.productId ? m.productId === p.id : m.product === p.name);
      const allMovementsForProduct = store.movements.filter(matchesProduct);

      // Roll backward from current live stock for movements that occurred AFTER period.endDate
      const postPeriodNet = allMovementsForProduct
        .filter(m => Date.parse(m.date) > endMs)
        .reduce((sum, m) => sum + m.quantity, 0);
      const closingStock = p.stock - postPeriodNet;

      const periodMovements = movements.filter(matchesProduct);
      let incomingPurchases = 0;
      let incomingRestocks = 0;
      let incomingReturns = 0;
      let incomingOther = 0;
      let outgoingSales = 0;
      let outgoingAdjustments = 0;

      for (const m of periodMovements) {
        const kind = classifyMovement(m);
        if (kind === 'purchase') incomingPurchases += m.quantity;
        else if (kind === 'restock') incomingRestocks += m.quantity;
        else if (kind === 'return') incomingReturns += m.quantity;
        else if (kind === 'adjustment_in') incomingOther += m.quantity;
        else if (kind === 'sale') outgoingSales += Math.abs(m.quantity);
        else if (kind === 'adjustment_out') outgoingAdjustments += Math.abs(m.quantity);
      }

      const incomingTotal = incomingPurchases + incomingRestocks + incomingReturns + incomingOther;
      const outgoingTotal = outgoingSales + outgoingAdjustments;
      const openingStock = closingStock - (incomingTotal - outgoingTotal);

      // Billed quantities and financial figures come from authoritative Invoice and Purchase records
      const billedQty = activeInvoices.reduce(
        (sum, inv) =>
          sum + inv.items.filter(it => it.product.id === p.id).reduce((lineSum, it) => lineSum + it.qty, 0),
        0
      );

      const salesRevenue = activeInvoices.reduce((sum, inv) => {
        const lineTotal = inv.items
          .filter(it => it.product.id === p.id)
          .reduce((ls, it) => ls + it.qty * it.product.price, 0);
        if (!lineTotal) return sum;
        const discountFactor = inv.subtotal > 0 ? (inv.subtotal - inv.discount) / inv.subtotal : 1;
        return sum + Math.round(lineTotal * discountFactor);
      }, 0);

      const purchaseValue = purchases
        .filter(pur => (pur.productId ? pur.productId === p.id : pur.product === p.name))
        .reduce((sum, pur) => sum + pur.total, 0);

      const closingValuation = Math.max(0, closingStock) * p.cost;

      return {
        productId: p.id,
        name: p.name,
        sku: p.sku,
        category: p.category,
        brand: p.brand,
        rack: p.rack,
        cost: p.cost,
        price: p.price,
        openingStock,
        incomingPurchases,
        incomingRestocks,
        incomingReturns,
        incomingOther,
        incomingTotal,
        outgoingSales,
        outgoingAdjustments,
        outgoingTotal,
        closingStock,
        billedQty,
        salesRevenue,
        purchaseValue,
        closingValuation,
      };
    });

  const grossSales = invoices.reduce((s, i) => s + i.total, 0);
  const returnsTotal = returnedInvoices.reduce((s, i) => s + i.total, 0);
  const netSales = activeInvoices.reduce((s, i) => s + i.total, 0);
  const totalDiscount = activeInvoices.reduce((s, i) => s + i.discount, 0);
  const totalTax = activeInvoices.reduce((s, i) => s + i.tax, 0);
  const purchaseTotal = purchases.reduce((s, p) => s + p.total, 0);
  const estimatedGrossProfit = activeInvoices.reduce(
    (s, i) => s + i.subtotal - i.discount - i.items.reduce((b, x) => b + x.product.cost * x.qty, 0),
    0
  );

  const totals = {
    openingUnits: productRows.reduce((s, r) => s + r.openingStock, 0),
    incomingUnits: productRows.reduce((s, r) => s + r.incomingTotal, 0),
    outgoingUnits: productRows.reduce((s, r) => s + r.outgoingTotal, 0),
    closingUnits: productRows.reduce((s, r) => s + r.closingStock, 0),
    grossSales,
    returnsTotal,
    netSales,
    totalDiscount,
    totalTax,
    purchaseTotal,
    estimatedGrossProfit,
    closingValuation: productRows.reduce((s, r) => s + r.closingValuation, 0),
  };

  return {
    period,
    products: productRows,
    invoices,
    activeInvoices,
    returnedInvoices,
    purchases,
    movements,
    adjustments,
    totals,
  };
}

export function buildPeriodBackupPayload(report: PeriodReportData, store: Store) {
  return {
    schemaVersion: 'autoparts-pro-backup-v1',
    exportedAt: new Date().toISOString(),
    shop: store.shop,
    period: report.period,
    summary: report.totals,
    productSnapshot: report.products,
    records: {
      invoices: report.invoices,
      purchases: report.purchases,
      movements: report.movements,
    },
  };
}

export function downloadPeriodBackup(report: PeriodReportData, store: Store): void {
  const payload = buildPeriodBackupPayload(report, store);
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json;charset=utf-8;' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `autoparts_backup_${report.period.key}_${toLocalDateInput()}.json`;
  a.click();
  URL.revokeObjectURL(a.href);
}

export function createSixMonthArchive(
  report: PeriodReportData,
  options: {
    archivedBy: string;
    pdfInitiatedAt?: string;
    backupInitiatedAt?: string;
    notes?: string;
  }
): SixMonthArchive {
  return {
    id: `ARC-${report.period.key}-${Date.now()}`,
    periodKey: report.period.key,
    periodLabel: report.period.label,
    startDate: report.period.startDate,
    endDate: report.period.endDate,
    archivedAt: new Date().toISOString(),
    archivedBy: options.archivedBy,
    pdfInitiatedAt: options.pdfInitiatedAt,
    backupInitiatedAt: options.backupInitiatedAt,
    notes: options.notes?.trim() || undefined,
    recordCounts: {
      products: report.products.length,
      invoices: report.invoices.length,
      returnedInvoices: report.returnedInvoices.length,
      purchases: report.purchases.length,
      movements: report.movements.length,
    },
    totals: report.totals,
    invoiceIds: report.invoices.map(i => i.id),
    purchaseIds: report.purchases.map(p => p.id),
    movementIds: report.movements.map(m => m.id),
    productSnapshot: report.products,
  };
}

export function printPeriodReport(
  report: PeriodReportData,
  shop: string,
  formatMoney: (n: number) => string,
  generatedBy: string
): boolean {
  const w = window.open('', '_blank');
  if (!w) return false;

  const safe = (s: string) =>
    (s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

  const fmtDate = (iso: string) =>
    new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });

  const scopeTitle =
    report.period.scope === 'six_month'
      ? 'SIX-MONTH STOCK & FINANCIAL REPORT'
      : report.period.scope === 'monthly'
      ? 'MONTHLY STOCK & FINANCIAL REPORT'
      : 'DAILY STOCK & FINANCIAL REPORT';

  const productRowsHtml = report.products
    .map(
      r => `
      <tr>
        <td><strong>${safe(r.name)}</strong><div class="sub">${safe(r.sku)} · ${safe(r.category)} · Bin ${safe(r.rack || 'N/A')}</div></td>
        <td class="num">${r.openingStock}</td>
        <td class="num">${r.incomingPurchases}</td>
        <td class="num">${r.incomingRestocks}</td>
        <td class="num">${r.incomingReturns}</td>
        <td class="num">${r.incomingOther}</td>
        <td class="num pos"><strong>+${r.incomingTotal}</strong></td>
        <td class="num">${r.outgoingSales}</td>
        <td class="num">${r.outgoingAdjustments}</td>
        <td class="num neg"><strong>-${r.outgoingTotal}</strong></td>
        <td class="num"><strong>${r.closingStock}</strong></td>
        <td class="num">${formatMoney(r.closingValuation)}</td>
      </tr>`
    )
    .join('');

  const salesRowsHtml = report.activeInvoices.length
    ? report.activeInvoices
        .map(
          i => `
        <tr>
          <td class="mono">${safe(i.id)}</td>
          <td>${fmtDate(i.date)}</td>
          <td>${safe(i.customer)}</td>
          <td>${safe(i.method)}</td>
          <td class="num">${formatMoney(i.subtotal - i.discount)}</td>
          <td class="num">${formatMoney(i.tax)}</td>
          <td class="num"><strong>${formatMoney(i.total)}</strong></td>
          <td class="num">${formatMoney(i.paid)}</td>
        </tr>`
        )
        .join('')
    : '<tr><td colspan="8" class="empty">No active sales invoices in this period.</td></tr>';

  const returnRowsHtml = report.returnedInvoices.length
    ? report.returnedInvoices
        .map(
          i => `
        <tr>
          <td class="mono">${safe(i.id)}</td>
          <td>${fmtDate(i.date)}</td>
          <td>${safe(i.customer)}</td>
          <td>${i.items.map(it => `${safe(it.product.name)} (×${it.qty})`).join(', ')}</td>
          <td class="num neg"><strong>${formatMoney(i.total)}</strong></td>
        </tr>`
        )
        .join('')
    : '<tr><td colspan="5" class="empty">No customer returns in this period.</td></tr>';

  const purchaseRowsHtml = report.purchases.length
    ? report.purchases
        .map(
          p => `
        <tr>
          <td class="mono">${safe(p.id)}</td>
          <td>${fmtDate(p.date)}</td>
          <td>${safe(p.supplier)}</td>
          <td>${safe(p.product)}</td>
          <td class="num pos">+${p.quantity}</td>
          <td class="num"><strong>${formatMoney(p.total)}</strong></td>
        </tr>`
        )
        .join('')
    : '<tr><td colspan="6" class="empty">No purchase records in this period.</td></tr>';

  const adjustmentRowsHtml = report.adjustments.length
    ? report.adjustments
        .map(
          m => `
        <tr>
          <td>${new Date(m.date).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' })}</td>
          <td>${safe(m.product)}</td>
          <td class="num ${m.quantity >= 0 ? 'pos' : 'neg'}"><strong>${m.quantity > 0 ? `+${m.quantity}` : m.quantity}</strong></td>
          <td>${safe(m.reason)}</td>
          <td>${safe(m.user)}</td>
        </tr>`
        )
        .join('')
    : '<tr><td colspan="5" class="empty">No manual adjustments or barcode inward receipts in this period.</td></tr>';

  w.document.write(`<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>${safe(scopeTitle)} - ${safe(report.period.label)}</title>
  <style>
    * { box-sizing: border-box; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      margin: 0;
      padding: 28px 36px;
      color: #0f172a;
      background: #fff;
      font-size: 12px;
    }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-bottom: 2px solid #1e40af;
      padding-bottom: 16px;
      margin-bottom: 20px;
    }
    .brand h1 { margin: 0; font-size: 24px; color: #1e3a8a; font-weight: 800; }
    .brand p { margin: 3px 0 0; color: #64748b; font-size: 12px; }
    .meta { text-align: right; }
    .meta h2 { margin: 0; font-size: 15px; color: #2563eb; letter-spacing: 0.4px; }
    .meta p { margin: 3px 0 0; color: #475569; font-size: 11px; }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 10px;
      margin-bottom: 22px;
    }
    .kpi {
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      padding: 10px 12px;
      background: #f8fafc;
    }
    .kpi-label { font-size: 10px; text-transform: uppercase; color: #64748b; font-weight: 700; }
    .kpi-val { font-size: 16px; font-weight: 800; color: #0f172a; margin-top: 4px; }
    h3 {
      margin: 22px 0 8px;
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: #1e3a8a;
      border-bottom: 1px solid #cbd5e1;
      padding-bottom: 5px;
    }
    table { width: 100%; border-collapse: collapse; margin-bottom: 14px; }
    th {
      background: #f1f5f9;
      color: #334155;
      font-size: 10px;
      text-transform: uppercase;
      padding: 8px 8px;
      text-align: left;
      border-bottom: 1px solid #cbd5e1;
    }
    td {
      padding: 7px 8px;
      border-bottom: 1px solid #e2e8f0;
      font-size: 11px;
      vertical-align: top;
    }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .mono { font-family: monospace; }
    .sub { font-size: 10px; color: #64748b; margin-top: 2px; }
    .pos { color: #15803d; }
    .neg { color: #b91c1c; }
    .empty { text-align: center; color: #64748b; padding: 14px; font-style: italic; }
    .fin-box {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 16px;
      margin-top: 12px;
      padding: 14px;
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
    }
    .fin-row { display: flex; justify-content: space-between; padding: 4px 0; font-size: 12px; }
    .footer {
      margin-top: 28px;
      padding-top: 12px;
      border-top: 1px dashed #cbd5e1;
      text-align: center;
      font-size: 10px;
      color: #64748b;
    }
    @media print {
      body { padding: 12px; }
      @page { margin: 1cm; }
      h3 { page-break-after: avoid; }
      tr { page-break-inside: avoid; }
    }
  </style>
</head>
<body>
  <div class="header">
    <div class="brand">
      <h1>${safe(shop)}</h1>
      <p>Automobile Spares & Genuine Accessories · Bengaluru, Karnataka</p>
      <p>GSTIN: 29AAACS1234A1Z1</p>
    </div>
    <div class="meta">
      <h2>${safe(scopeTitle)}</h2>
      <p><strong>Period:</strong> ${safe(report.period.label)}</p>
      <p>${fmtDate(report.period.startDate)} – ${fmtDate(report.period.endDate)}</p>
      <p>Generated: ${new Date().toLocaleString('en-IN')} · By: ${safe(generatedBy)}</p>
    </div>
  </div>

  <div class="kpi-grid">
    <div class="kpi"><div class="kpi-label">Opening Stock</div><div class="kpi-val">${report.totals.openingUnits} units</div></div>
    <div class="kpi"><div class="kpi-label">Incoming Stock</div><div class="kpi-val pos">+${report.totals.incomingUnits} units</div></div>
    <div class="kpi"><div class="kpi-label">Outgoing Stock</div><div class="kpi-val neg">-${report.totals.outgoingUnits} units</div></div>
    <div class="kpi"><div class="kpi-label">Closing Stock</div><div class="kpi-val">${report.totals.closingUnits} units</div></div>
    <div class="kpi"><div class="kpi-label">Net Sales Revenue</div><div class="kpi-val">${formatMoney(report.totals.netSales)}</div></div>
    <div class="kpi"><div class="kpi-label">Total Purchases</div><div class="kpi-val">${formatMoney(report.totals.purchaseTotal)}</div></div>
    <div class="kpi"><div class="kpi-label">Customer Returns</div><div class="kpi-val">${formatMoney(report.totals.returnsTotal)}</div></div>
    <div class="kpi"><div class="kpi-label">Closing Valuation</div><div class="kpi-val">${formatMoney(report.totals.closingValuation)}</div></div>
  </div>

  <h3>1. Product-Wise Stock Reconciliation (Opening + Incoming − Outgoing = Closing)</h3>
  <table>
    <thead>
      <tr>
        <th>Product / SKU / Rack</th>
        <th class="num">Open</th>
        <th class="num">Pur</th>
        <th class="num">Rstk</th>
        <th class="num">Ret</th>
        <th class="num">Adj+</th>
        <th class="num">In Total</th>
        <th class="num">Sold</th>
        <th class="num">Adj−</th>
        <th class="num">Out Total</th>
        <th class="num">Close</th>
        <th class="num">Close Val</th>
      </tr>
    </thead>
    <tbody>
      ${productRowsHtml}
    </tbody>
  </table>

  <h3>2. Sales Invoice Details (${report.activeInvoices.length} active invoices)</h3>
  <table>
    <thead>
      <tr>
        <th>Invoice ID</th>
        <th>Date</th>
        <th>Customer</th>
        <th>Method</th>
        <th class="num">Taxable</th>
        <th class="num">GST (18%)</th>
        <th class="num">Total</th>
        <th class="num">Paid</th>
      </tr>
    </thead>
    <tbody>${salesRowsHtml}</tbody>
  </table>

  <h3>3. Purchase Details (${report.purchases.length} records)</h3>
  <table>
    <thead>
      <tr>
        <th>Purchase ID</th>
        <th>Date</th>
        <th>Supplier</th>
        <th>Product</th>
        <th class="num">Qty</th>
        <th class="num">Amount</th>
      </tr>
    </thead>
    <tbody>${purchaseRowsHtml}</tbody>
  </table>

  <h3>4. Customer Returns (${report.returnedInvoices.length} invoices returned)</h3>
  <table>
    <thead>
      <tr>
        <th>Invoice ID</th>
        <th>Date</th>
        <th>Customer</th>
        <th>Returned Items</th>
        <th class="num">Value</th>
      </tr>
    </thead>
    <tbody>${returnRowsHtml}</tbody>
  </table>

  <h3>5. Stock Adjustments & Barcode Inward Receipts (${report.adjustments.length} movements)</h3>
  <table>
    <thead>
      <tr>
        <th>Timestamp</th>
        <th>Product</th>
        <th class="num">Qty Change</th>
        <th>Reason</th>
        <th>User</th>
      </tr>
    </thead>
    <tbody>${adjustmentRowsHtml}</tbody>
  </table>

  <h3>6. Financial Summary</h3>
  <div class="fin-box">
    <div>
      <div class="fin-row"><span>Gross Invoiced Sales (incl. returned)</span><strong>${formatMoney(report.totals.grossSales)}</strong></div>
      <div class="fin-row"><span>Less: Returned Invoices (${report.returnedInvoices.length})</span><strong class="neg">-${formatMoney(report.totals.returnsTotal)}</strong></div>
      <div class="fin-row"><span>Net Sales (incl. GST)</span><strong>${formatMoney(report.totals.netSales)}</strong></div>
      <div class="fin-row"><span>Discounts Allowed</span><strong>${formatMoney(report.totals.totalDiscount)}</strong></div>
    </div>
    <div>
      <div class="fin-row"><span>GST Collected (18%)</span><strong>${formatMoney(report.totals.totalTax)}</strong></div>
      <div class="fin-row"><span>Total Supplier Purchases</span><strong>${formatMoney(report.totals.purchaseTotal)}</strong></div>
      <div class="fin-row"><span>Estimated Gross Profit (Net Excl. Tax − COGS)</span><strong class="pos">${formatMoney(report.totals.estimatedGrossProfit)}</strong></div>
      <div class="fin-row"><span>Closing Inventory Cost Valuation</span><strong>${formatMoney(report.totals.closingValuation)}</strong></div>
    </div>
  </div>

  <div class="footer">
    ${safe(shop)} · Authoritative Stock Reconciliation Report · Opening + Incoming − Outgoing = Closing Stock
  </div>

  <script>
    window.onload = function() {
      setTimeout(function() { window.print(); }, 250);
    };
  </script>
</body>
</html>`);
  w.document.close();
  return true;
}
