import { money } from '../../services';
import {
  formatPaiseToMoney,
  parseMoneyToPaise,
  type UiInvoice,
} from '../../services/businessAdapters';
import { Badge } from '../UI';
import type { StoredCombinedCheckoutAttempt } from './combinedCheckoutStorage';

function formatShortDate(iso: string): string {
  if (!iso) return 'Issued';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

export interface PosCombinedSettlementPanelProps {
  customer: {
    id: string;
    name: string;
    balance: number;
  };
  paymentMethod: string;
  enabled: boolean;
  autoMode?: boolean;
  onToggleEnabled: (next: boolean) => void;
  openInvoices: UiInvoice[];
  invoicesLoading: boolean;
  invoicesError: string | null;
  onRetryLoadInvoices: () => void;
  selectedAllocations: Record<string, string>;
  onChangeAllocation: (invoiceId: string, value: string) => void;
  onToggleInvoiceSelection: (inv: UiInvoice, checked: boolean) => void;
  onAutoAllocateFifo: () => void;
  newInvoiceTotalPaise: number;
  totalTenderedInput: string;
  newInvoiceAllocInput: string;
  onChangeNewInvoiceAlloc: (value: string) => void;
  pendingAttempt: StoredCombinedCheckoutAttempt | null;
  pendingBlockedReason: string | null;
  reconcileNotice: string | null;
  reconciling: boolean;
  onReconcilePending: () => void;
  onRetryExactPending: () => void;
  submitting: boolean;
}

export function PosCombinedSettlementPanel({
  customer,
  paymentMethod,
  enabled,
  autoMode = false,
  onToggleEnabled,
  openInvoices,
  invoicesLoading,
  invoicesError,
  onRetryLoadInvoices,
  selectedAllocations,
  onChangeAllocation,
  onToggleInvoiceSelection,
  onAutoAllocateFifo,
  newInvoiceTotalPaise,
  totalTenderedInput,
  newInvoiceAllocInput,
  onChangeNewInvoiceAlloc,
  pendingAttempt,
  pendingBlockedReason,
  reconcileNotice,
  reconciling,
  onReconcilePending,
  onRetryExactPending,
  submitting,
}: PosCombinedSettlementPanelProps) {
  const isCredit = paymentMethod === 'Credit';
  const oldTotalDuePaise = openInvoices.reduce(
    (sum, inv) => sum + (parseMoneyToPaise(inv.balanceDue) ?? 0),
    0
  );
  const oldAllocSumPaise = openInvoices.reduce((sum, inv) => {
    const raw = (selectedAllocations[inv.id] ?? '').trim();
    const p = raw ? parseMoneyToPaise(raw) : 0;
    return sum + (p !== null && p > 0 ? p : 0);
  }, 0);
  const newAllocPaise = parseMoneyToPaise(newInvoiceAllocInput) ?? 0;
  const parsedTendered = parseMoneyToPaise(totalTenderedInput);
  const hasPositiveTender = parsedTendered !== null && parsedTendered > 0;
  const tenderedPaise = hasPositiveTender ? parsedTendered : 0;
  const effectiveOldAllocSumPaise =
    hasPositiveTender || Boolean(pendingAttempt) ? oldAllocSumPaise : 0;
  const effectiveNewAllocPaise =
    hasPositiveTender || Boolean(pendingAttempt) ? newAllocPaise : 0;
  const combinedPayablePaise = oldTotalDuePaise + newInvoiceTotalPaise;
  const remainingOldPaise = Math.max(0, oldTotalDuePaise - effectiveOldAllocSumPaise);
  const remainingNewPaise = Math.max(0, newInvoiceTotalPaise - effectiveNewAllocPaise);
  const remainingCombinedPaise = Math.max(
    0,
    combinedPayablePaise - Math.min(tenderedPaise, combinedPayablePaise)
  );
  const exceedsTotalPayablePaise = Math.max(0, tenderedPaise - combinedPayablePaise);
  const allocationDiffPaise =
    tenderedPaise - (effectiveOldAllocSumPaise + effectiveNewAllocPaise);

  return (
    <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-wider text-slate-600">
            Previous Pending Amount
          </p>
          <p className="mt-0.5 text-[11px] text-slate-600">
            Pending Balance:{' '}
            <strong
              className={`font-mono tabular-nums ${
                customer.balance > 0 ? 'text-amber-700' : 'text-emerald-700'
              }`}
            >
              {money(customer.balance)}
            </strong>
            {!invoicesLoading && openInvoices.length > 0 && (
              <span className="ml-1.5 text-slate-500">
                ({openInvoices.length} unpaid {openInvoices.length === 1 ? 'bill' : 'bills'})
              </span>
            )}
          </p>
        </div>

        {!isCredit && (openInvoices.length > 0 || Boolean(pendingAttempt)) && (
          <label className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={enabled}
              disabled={submitting || Boolean(pendingAttempt)}
              onChange={e => onToggleEnabled(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
            />
            <span>Pay Previous Dues Together</span>
          </label>
        )}
      </div>

      {isCredit && openInvoices.length > 0 && (
        <p className="text-[11px] text-slate-500">
          To collect previous dues together with this purchase, choose Cash, UPI, or Card.
        </p>
      )}

      {pendingAttempt && (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-2.5 text-[11px] text-amber-950">
          <p className="font-bold">Previous Payment Needs Confirmation</p>
          <p className="mt-0.5 font-mono">
            Amount: {money(Number(pendingAttempt.payload.total_tendered))} ({pendingAttempt.payload.payment_method})
          </p>
          {pendingBlockedReason && <p className="mt-1 font-medium text-red-700">{pendingBlockedReason}</p>}
          {reconcileNotice && <p className="mt-1 font-medium">{reconcileNotice}</p>}
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={reconciling || submitting}
              onClick={onReconcilePending}
              className="rounded-md border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50 cursor-pointer"
            >
              {reconciling ? 'Checking...' : 'Check Payment Status'}
            </button>
            <button
              type="button"
              disabled={reconciling || submitting}
              onClick={onRetryExactPending}
              className="rounded-md bg-amber-700 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-amber-800 disabled:opacity-50 cursor-pointer"
            >
              {submitting ? 'Retrying...' : 'Retry Same Payment'}
            </button>
          </div>
        </div>
      )}

      {enabled && !isCredit && (
        <div className="space-y-2.5 border-t border-slate-200/80 pt-2.5">
          {invoicesError ? (
            <div className="flex items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-red-700">
              <span>{invoicesError}</span>
              <button
                type="button"
                onClick={onRetryLoadInvoices}
                className="rounded border border-red-200 bg-white px-2 py-0.5 text-[11px] font-semibold cursor-pointer"
              >
                Retry
              </button>
            </div>
          ) : invoicesLoading ? (
            <p className="py-2 text-center text-slate-500" role="status">
              Loading open customer invoices...
            </p>
          ) : openInvoices.length === 0 ? (
            <p className="py-1 text-slate-500">No open collectible invoices found for this customer.</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <span className="text-[11px] font-semibold text-slate-600">
                    Where Payment Goes
                  </span>
                  {autoMode && <Badge tone="green">Auto · Oldest First</Badge>}
                </div>
                <button
                  type="button"
                  disabled={submitting || Boolean(pendingAttempt)}
                  onClick={onAutoAllocateFifo}
                  className="rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-[11px] font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50 cursor-pointer"
                >
                  Pay Oldest Dues First
                </button>
              </div>

              <div className="max-h-44 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 bg-white">
                {openInvoices.map(inv => {
                  const duePaise = parseMoneyToPaise(inv.balanceDue) ?? 0;
                  const rawVal = selectedAllocations[inv.id] ?? '';
                  const allocPaise = rawVal.trim() ? parseMoneyToPaise(rawVal) : 0;
                  const checked = rawVal.trim() !== '' && allocPaise !== null && allocPaise > 0;
                  const invalid = rawVal.trim() !== '' && (allocPaise === null || allocPaise > duePaise);
                  return (
                    <div key={inv.id} className="flex items-center justify-between gap-2 px-2.5 py-2">
                      <label className="flex min-w-0 items-start gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={submitting || Boolean(pendingAttempt)}
                          onChange={e => onToggleInvoiceSelection(inv, e.target.checked)}
                          className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                        />
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1">
                            <span className="font-mono font-bold text-blue-600">{inv.invoiceNumber}</span>
                            {inv.returnStatus === 'partial' && <Badge tone="amber">Partial Return</Badge>}
                          </div>
                          <p className="text-[10px] text-slate-500">
                            {formatShortDate(inv.issuedAt)} · Orig {money(Number(inv.totalAmount))} · Paid{' '}
                            {money(Number(inv.paidAmount))} ·{' '}
                            <strong className="text-rose-600">Due {money(Number(inv.balanceDue))}</strong>
                            {allocPaise !== null && allocPaise > 0 && (
                              <>
                                {' · '}
                                <strong className="text-emerald-700">
                                  Paying ₹{formatPaiseToMoney(allocPaise)}
                                </strong>
                              </>
                            )}
                          </p>
                        </div>
                      </label>
                      <div className="flex shrink-0 items-center gap-1">
                        <input
                          type="number"
                          min="0"
                          max={inv.balanceDue}
                          step="0.01"
                          placeholder="0.00"
                          aria-label={`POS allocate for ${inv.invoiceNumber}`}
                          disabled={submitting || Boolean(pendingAttempt)}
                          className={`h-7 w-20 rounded border px-1.5 text-right font-mono text-[11px] outline-none ${
                            invalid
                              ? 'border-red-400 bg-red-50 text-red-700'
                              : 'border-slate-200 bg-white text-slate-900 focus:border-blue-500'
                          }`}
                          value={rawVal}
                          onChange={e => onChangeAllocation(inv.id, e.target.value)}
                        />
                        <button
                          type="button"
                          disabled={submitting || Boolean(pendingAttempt)}
                          onClick={() => onChangeAllocation(inv.id, inv.balanceDue)}
                          className="h-7 rounded border border-slate-200 bg-slate-50 px-1.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-100 cursor-pointer"
                        >
                          Full
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}

          <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-2">
            <div>
              <span className="font-semibold text-slate-700">Pay Toward New Purchase</span>
              <p className="text-[10px] text-slate-500">
                Max: ₹{formatPaiseToMoney(newInvoiceTotalPaise)}
              </p>
            </div>
            <input
              type="number"
              min="0"
              max={formatPaiseToMoney(newInvoiceTotalPaise)}
              step="0.01"
              aria-label="Pay toward new purchase"
              disabled={submitting || Boolean(pendingAttempt)}
              className={`h-7 w-24 rounded border px-2 text-right font-mono text-[11px] outline-none ${
                newAllocPaise > newInvoiceTotalPaise
                  ? 'border-red-400 bg-red-50 text-red-700'
                  : 'border-slate-200 bg-white text-slate-900 focus:border-blue-500'
              }`}
              value={newInvoiceAllocInput}
              onChange={e => onChangeNewInvoiceAlloc(e.target.value)}
            />
          </div>

          <div className="space-y-1.5 rounded-lg border border-slate-200 bg-white p-2.5 text-[11px]">
            <div className="flex justify-between text-slate-600">
              <span>Previous Pending Amount</span>
              <span className="font-mono">₹{formatPaiseToMoney(oldTotalDuePaise)}</span>
            </div>
            <div className="flex justify-between text-slate-600">
              <span>New Purchase Amount</span>
              <span className="font-mono">₹{formatPaiseToMoney(newInvoiceTotalPaise)}</span>
            </div>
            <div className="flex justify-between border-t border-slate-100 pt-1 font-bold text-slate-900">
              <span>Total Amount to Pay</span>
              <span className="font-mono">₹{formatPaiseToMoney(combinedPayablePaise)}</span>
            </div>
            <div className="flex justify-between text-slate-700 font-semibold">
              <span>Received Today</span>
              <span className="font-mono text-blue-700">₹{formatPaiseToMoney(tenderedPaise)}</span>
            </div>
            <div className="flex justify-between text-slate-600">
              <span>Previous Dues Paid</span>
              <span className="font-mono text-emerald-700">₹{formatPaiseToMoney(effectiveOldAllocSumPaise)}</span>
            </div>
            <div className="flex justify-between text-slate-600">
              <span>New Purchase Paid</span>
              <span className="font-mono text-emerald-700">₹{formatPaiseToMoney(effectiveNewAllocPaise)}</span>
            </div>
            <div className="flex justify-between border-t border-slate-100 pt-1 font-semibold">
              <span className="text-slate-700">Still Pending</span>
              <span className={`font-mono ${remainingCombinedPaise > 0 ? 'text-amber-700' : 'text-emerald-700'}`}>
                ₹{formatPaiseToMoney(remainingCombinedPaise)}
              </span>
            </div>
            {remainingCombinedPaise > 0 && (
              <div className="flex justify-between text-[10px] text-slate-500">
                <span>Pending breakdown</span>
                <span className="font-mono">
                  Old: ₹{formatPaiseToMoney(remainingOldPaise)} · New: ₹{formatPaiseToMoney(remainingNewPaise)}
                </span>
              </div>
            )}
            {exceedsTotalPayablePaise > 0 ? (
              <p className="pt-0.5 font-medium text-red-700" role="alert">
                Received Today (₹{formatPaiseToMoney(tenderedPaise)}) exceeds Total Amount to Pay (₹
                {formatPaiseToMoney(combinedPayablePaise)}) by ₹
                {formatPaiseToMoney(exceedsTotalPayablePaise)}.
              </p>
            ) : (
              (hasPositiveTender || Boolean(pendingAttempt)) &&
              allocationDiffPaise !== 0 && (
                <p className="pt-0.5 font-medium text-amber-700">
                  {allocationDiffPaise > 0
                    ? `Please assign the remaining ₹${formatPaiseToMoney(allocationDiffPaise)} to previous dues or the new purchase.`
                    : `Entered split exceeds Received Today by ₹${formatPaiseToMoney(Math.abs(allocationDiffPaise))}.`}
                </p>
              )
            )}
          </div>
        </div>
      )}
    </div>
  );
}
