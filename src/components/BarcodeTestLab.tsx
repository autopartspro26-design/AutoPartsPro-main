import { useEffect, useRef, useState } from 'react';
import JsBarcode from 'jsbarcode';
import { TEST_BARCODE_PRODUCTS, type TestBarcodeItem } from '../fixtures/demoData';
import { Badge, Icon, secondary } from './UI';

interface BarcodeTestLabProps {
  onSimulateScan: (barcode: string) => void;
  activeContext?: string; // 'POS' | 'Inventory' | 'General'
}

export function BarcodeItemCard({
  item,
  onSimulateScan,
  onPrintSingle,
}: {
  item: TestBarcodeItem;
  onSimulateScan: (barcode: string) => void;
  onPrintSingle: (item: TestBarcodeItem) => void;
}) {
  const svgRef = useRef<SVGSVGElement>(null);

  useEffect(() => {
    if (svgRef.current) {
      try {
        JsBarcode(svgRef.current, item.barcode, {
          format: 'CODE128',
          width: 1.6,
          height: 48,
          displayValue: true,
          font: 'monospace',
          fontSize: 13,
          textMargin: 3,
          margin: 6,
          lineColor: '#0f172a',
          background: '#ffffff',
        });
      } catch (e) {
        console.error('Error rendering barcode for', item.barcode, e);
      }
    }
  }, [item.barcode]);

  return (
    <div className="flex flex-col justify-between rounded-2xl border border-slate-200/90 bg-white p-4.5 shadow-xs transition-all hover:border-blue-400 hover:shadow-md">
      <div>
        <div className="flex items-start justify-between gap-2">
          <div>
            <h4 className="text-sm font-bold text-slate-900 leading-snug">{item.name}</h4>
            <p className="text-xs text-slate-500 mt-0.5">
              {item.brand} · {item.model}
            </p>
          </div>
          <Badge tone="blue">{item.category}</Badge>
        </div>

        <div className="mt-2.5 flex items-center justify-between text-xs text-slate-600 font-mono bg-slate-50 px-2.5 py-1.5 rounded-lg border border-slate-100">
          <span>SKU: <strong className="text-slate-900">{item.sku}</strong></span>
          <span>Bin: {item.rack}</span>
        </div>

        {/* Visually rendered CODE128 barcode */}
        <div className="my-3 flex justify-center overflow-hidden rounded-xl border border-slate-100 bg-white p-2">
          <svg ref={svgRef} className="max-w-full h-auto" />
        </div>
      </div>

      <div className="mt-2 grid grid-cols-2 gap-2 pt-2 border-t border-slate-100">
        <button
          type="button"
          className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-3 text-xs font-bold text-white shadow-xs hover:bg-blue-700 transition active:scale-95 cursor-pointer"
          onClick={() => onSimulateScan(item.barcode)}
          title={`Simulate scan for ${item.barcode}`}
        >
          <Icon name="scan" className="h-4 w-4" />
          Simulate Scan
        </button>

        <button
          type="button"
          className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 hover:border-slate-300 transition cursor-pointer"
          onClick={() => onPrintSingle(item)}
          title="Print physical label for testing"
        >
          <Icon name="printer" className="h-3.5 w-3.5 text-slate-500" />
          Print Label
        </button>
      </div>
    </div>
  );
}

export function BarcodeTestLab({ onSimulateScan, activeContext = 'General' }: BarcodeTestLabProps) {
  const [filter, setFilter] = useState<string>('All');
  const [isExpanded, setIsExpanded] = useState<boolean>(false);

  const categories = ['All', ...new Set(TEST_BARCODE_PRODUCTS.map(p => p.category))];
  const displayedItems =
    filter === 'All' ? TEST_BARCODE_PRODUCTS : TEST_BARCODE_PRODUCTS.filter(p => p.category === filter);

  // Print single barcode label
  const handlePrintSingle = (item: TestBarcodeItem) => {
    const printWindow = window.open('', '_blank');
    if (!printWindow) return;

    printWindow.document.write(`<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Barcode Label - ${item.name}</title>
  <style>
    body {
      font-family: system-ui, -apple-system, sans-serif;
      margin: 0;
      padding: 24px;
      display: flex;
      justify-content: center;
      align-items: center;
      min-height: 100vh;
      background: #f8fafc;
    }
    .label-card {
      width: 320px;
      padding: 18px 20px;
      border: 2px dashed #0f172a;
      border-radius: 12px;
      background: #fff;
      text-align: center;
      box-shadow: 0 4px 12px rgba(0,0,0,0.05);
    }
    .shop { font-size: 11px; text-transform: uppercase; letter-spacing: 1px; color: #64748b; font-weight: 700; margin-bottom: 4px; }
    .name { font-size: 15px; font-weight: 800; color: #0f172a; margin-bottom: 2px; }
    .meta { font-size: 11px; color: #475569; margin-bottom: 12px; font-family: monospace; }
    .price { font-size: 18px; font-weight: 900; color: #1e3a8a; margin-top: 8px; }
    svg { max-width: 100%; height: auto; }
    @media print {
      body { background: transparent; padding: 0; }
      .label-card { border: 1px solid #000; box-shadow: none; margin: 10px; }
    }
  </style>
  <script src="https://cdn.jsdelivr.net/npm/jsbarcode@3.11.5/dist/JsBarcode.all.min.js"></script>
</head>
<body>
  <div class="label-card">
    <div class="shop">AutoParts Pro · Inventory Label</div>
    <div class="name">${item.name}</div>
    <div class="meta">SKU: ${item.sku} · Rack: ${item.rack}</div>
    <svg id="barcode-img"></svg>
    <div class="price">MRP: ₹${item.price}</div>
  </div>
  <script>
    window.onload = function() {
      JsBarcode('#barcode-img', '${item.barcode}', {
        format: 'CODE128',
        width: 2.2,
        height: 60,
        displayValue: true,
        fontSize: 14,
        margin: 5
      });
      setTimeout(function() { window.print(); }, 350);
    };
  </script>
</body>
</html>`);
    printWindow.document.close();
  };

  // Print all 8 barcode labels in a grid sheet
  const handlePrintAllSheet = () => {
    const printWindow = window.open('', '_blank');
    if (!printWindow) return;

    const cardsHtml = TEST_BARCODE_PRODUCTS.map(
      (item, idx) => `
      <div class="label-box">
        <div class="shop">AutoParts Pro</div>
        <div class="name">${item.name}</div>
        <div class="meta">SKU: ${item.sku} · Bin: ${item.rack}</div>
        <svg id="barcode-sheet-${idx}"></svg>
        <div class="footer">Rate: ₹${item.price}</div>
      </div>
    `
    ).join('');

    const scripts = TEST_BARCODE_PRODUCTS.map(
      (item, idx) => `
      JsBarcode('#barcode-sheet-${idx}', '${item.barcode}', {
        format: 'CODE128',
        width: 1.7,
        height: 48,
        displayValue: true,
        fontSize: 12,
        margin: 4
      });
    `
    ).join('\n');

    printWindow.document.write(`<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Barcode Testing Sheet - 8 Verified Parts</title>
  <style>
    body {
      font-family: system-ui, -apple-system, sans-serif;
      margin: 0;
      padding: 20px;
      color: #0f172a;
    }
    h2 { margin: 0 0 4px; font-size: 20px; text-align: center; }
    p.sub { text-align: center; color: #64748b; font-size: 12px; margin-bottom: 20px; }
    .grid {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 16px;
    }
    .label-box {
      border: 1.5px dashed #334155;
      border-radius: 8px;
      padding: 12px;
      text-align: center;
      page-break-inside: avoid;
    }
    .shop { font-size: 9px; text-transform: uppercase; font-weight: 700; color: #64748b; }
    .name { font-size: 13px; font-weight: 800; margin: 2px 0; }
    .meta { font-size: 10px; color: #475569; font-family: monospace; }
    .footer { font-size: 12px; font-weight: 700; color: #1e3a8a; margin-top: 4px; }
    svg { max-width: 100%; height: auto; }
    @media print {
      @page { margin: 1cm; }
      body { padding: 0; }
    }
  </style>
  <script src="https://cdn.jsdelivr.net/npm/jsbarcode@3.11.5/dist/JsBarcode.all.min.js"></script>
</head>
<body>
  <h2>AutoParts Pro · Scannable Test Barcode Sheet</h2>
  <p class="sub">Hold this sheet or individual cutout to camera or USB scanner</p>
  <div class="grid">
    ${cardsHtml}
  </div>
  <script>
    window.onload = function() {
      ${scripts}
      setTimeout(function() { window.print(); }, 450);
    };
  </script>
</body>
</html>`);
    printWindow.document.close();
  };

  return (
    <section className="mb-6 rounded-3xl border border-indigo-200/90 bg-gradient-to-br from-indigo-50/60 via-blue-50/30 to-white shadow-xs overflow-hidden">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-indigo-100/80 px-6 py-4.5 bg-white/70">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-2xl bg-indigo-600 text-white shadow-sm shadow-indigo-500/30">
            <Icon name="scan" className="h-5 w-5" />
          </span>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-extrabold tracking-tight text-slate-900">
                BARCODE TEST LAB
              </h3>
              <Badge tone="purple">8 Verified Test Barcodes</Badge>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Simulate instant hardware barcode scans or print physical labels for camera/USB testing
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            className={secondary}
            onClick={handlePrintAllSheet}
            title="Print entire 8-barcode sheet for camera test"
          >
            <Icon name="printer" className="h-4 w-4 text-indigo-600" />
            Print All 8 Labels
          </button>

          <button
            type="button"
            className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 transition cursor-pointer"
            onClick={() => setIsExpanded(!isExpanded)}
            aria-label={isExpanded ? 'Collapse Barcode Test Lab' : 'Expand Barcode Test Lab'}
          >
            <Icon name={isExpanded ? 'close' : 'chevron'} className="h-4 w-4" />
          </button>
        </div>
      </div>

      {isExpanded && (
        <div className="p-6">
          {/* Context tip & filter banner */}
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-white/80 p-3.5 border border-indigo-100">
            <div className="flex items-center gap-2 text-xs text-slate-600">
              <span className="flex h-2 w-2 rounded-full bg-emerald-500" />
              <span>
                Active Mode: <strong className="text-indigo-700">{activeContext}</strong>. Clicking &quot;Simulate Scan&quot; triggers the live scanning pipeline.
              </span>
            </div>

            <div className="flex items-center gap-1">
              <span className="text-xs font-semibold text-slate-400 mr-1.5">Filter:</span>
              {categories.map(c => (
                <button
                  key={c}
                  type="button"
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition cursor-pointer ${
                    filter === c
                      ? 'bg-indigo-600 text-white shadow-xs'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                  onClick={() => setFilter(c)}
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          {/* Grid of the 8 test products */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {displayedItems.map(item => (
              <BarcodeItemCard
                key={item.barcode}
                item={item}
                onSimulateScan={onSimulateScan}
                onPrintSingle={handlePrintSingle}
              />
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
