import {
  money,
  printCustomerPaymentReceipt,
  printUiInvoice,
} from '../../services';
import {
  formatPaiseToMoney,
  type UiCombinedCheckoutResult,
} from '../../services/businessAdapters';
import type { ShopProfileDto } from '../../types/api';
import { Badge, Icon, Modal, primary, secondary } from '../UI';
import {
  buildCombinedReceiptViewModel,
  type ReceiptPaymentBadgeStatus,
} from './combinedReceiptSummary';

function formatReceiptDate(iso: string): string {
  if (!iso) return 'Recorded';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

function statusTone(status: ReceiptPaymentBadgeStatus): 'green' | 'amber' {
  return status === 'PAID' ? 'green' : 'amber';
}

export interface CombinedCheckoutReceiptModalProps {
  result: UiCombinedCheckoutResult;
  shopInfo: string | ShopProfileDto;
  onClose: () => void;
  onPrintBlocked?: () => void;
}

export function CombinedCheckoutReceiptModal({
  result,
  shopInfo,
  onClose,
  onPrintBlocked,
}: CombinedCheckoutReceiptModalProps) {
  const { invoice, payment, customerBalance } = result;
  const shopName = typeof shopInfo === 'string' ? shopInfo : shopInfo.name;
  const vm = buildCombinedReceiptViewModel(result);

  return (
    <Modal title="Payment Successful" close={onClose}>
      <div className="space-y-4 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-3.5">
          <div>
            <h3 className="text-base font-extrabold tracking-tight text-slate-900">{shopName}</h3>
            <p className="mt-0.5 text-xs text-slate-500">
              Bill {vm.displayInvoiceLabel} · {formatReceiptDate(payment.paidAt || invoice.issuedAt)}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone="blue">{payment.paymentMethod}</Badge>
            <Badge tone={statusTone(vm.overallStatus)}>{vm.overallStatus}</Badge>
          </div>
        </div>

        {/* Prominent Received Today & Remaining Summary */}
        <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/50 p-3.5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-800">
                Amount Received Today
              </p>
              <p className="mt-0.5 font-mono text-2xl font-extrabold text-emerald-700 tabular-nums">
                ₹{formatPaiseToMoney(vm.receivedTodayPaise)}
              </p>
            </div>
            <div className="text-left sm:text-right">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Remaining Amount to Collect
              </p>
              <p
                className={`mt-0.5 font-mono text-base font-bold tabular-nums ${
                  vm.remainingToCollectPaise > 0 ? 'text-amber-700' : 'text-emerald-700'
                }`}
              >
                ₹{formatPaiseToMoney(vm.remainingToCollectPaise)}
              </p>
            </div>
          </div>

          <div className="mt-3 grid grid-cols-1 gap-2 border-t border-emerald-200/60 pt-2.5 sm:grid-cols-2">
            <div className="flex items-center justify-between rounded-lg bg-white/80 px-2.5 py-1.5">
              <span className="text-slate-600">Previous Dues Paid Today</span>
              <strong className="font-mono text-emerald-700 tabular-nums">
                ₹{formatPaiseToMoney(vm.previousDuesPaidPaise)}
              </strong>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-white/80 px-2.5 py-1.5">
              <span className="text-slate-600">New Purchase Amount</span>
              <strong className="font-mono text-slate-900 tabular-nums">
                ₹{formatPaiseToMoney(vm.newPurchaseTotalPaise)}
              </strong>
            </div>
          </div>
        </div>

        {/* Customer Info */}
        <div className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-3.5">
          <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Customer</p>
          <p className="mt-0.5 text-sm font-bold text-slate-900">{invoice.customerName}</p>
          {invoice.customerPhone && (
            <p className="mt-0.5 font-mono text-slate-600">{invoice.customerPhone}</p>
          )}
          {payment.notes && <p className="mt-1 text-[11px] text-slate-600">Notes: {payment.notes}</p>}
        </div>

        {/* Section 1: PREVIOUS DUES */}
        {vm.previousDuesStatus && (
          <div className="overflow-hidden rounded-xl border border-slate-200/90">
            <div className="flex items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-3.5 py-2">
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-600">
                PREVIOUS DUES
              </span>
              <Badge tone={statusTone(vm.previousDuesStatus)}>{vm.previousDuesStatus}</Badge>
            </div>
            <div className="divide-y divide-slate-100 bg-white px-3.5">
              {vm.previousDuesItems.map(item => (
                <div key={item.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <div className="min-w-0">
                    <p className="font-mono font-semibold text-slate-800">{item.invoiceNumber}</p>
                    <p className="text-[10px] text-slate-500">
                      {item.remainingPaise === 0
                        ? 'Fully paid'
                        : `Still pending: ₹${formatPaiseToMoney(item.remainingPaise)}`}
                    </p>
                  </div>
                  <div className="text-right">
                    <span className="text-[10px] text-slate-500">Paid today </span>
                    <strong className="font-mono text-emerald-700 tabular-nums">
                      ₹{formatPaiseToMoney(item.paidPaise)}
                    </strong>
                  </div>
                </div>
              ))}
            </div>
            {vm.previousDuesMessage && (
              <div
                className={`border-t border-slate-100 px-3.5 py-2 text-[11px] font-medium ${
                  vm.remainingOldDuesPaise === 0
                    ? 'bg-emerald-50/50 text-emerald-800'
                    : 'bg-amber-50/60 text-amber-800'
                }`}
              >
                {vm.previousDuesMessage}
              </div>
            )}
          </div>
        )}

        {/* Section 2: NEW PURCHASE */}
        <div className="overflow-hidden rounded-xl border border-slate-200/90">
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-3.5 py-2">
            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-600">
              NEW PURCHASE ({invoice.items.length} {invoice.items.length === 1 ? 'item' : 'items'})
            </span>
            <Badge tone={statusTone(vm.newPurchaseStatus)}>{vm.newPurchaseStatus}</Badge>
          </div>
          <div className="max-h-40 divide-y divide-slate-100 overflow-y-auto bg-white px-3.5">
            {invoice.items.map(item => (
              <div key={item.id} className="flex items-center justify-between gap-3 py-2.5">
                <div className="min-w-0">
                  <p className="font-semibold text-slate-900">{item.productName}</p>
                  <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                    {item.quantity} × {money(Number(item.unitPrice))}
                  </p>
                </div>
                <strong className="shrink-0 font-mono text-slate-900 tabular-nums">
                  {money(Number(item.lineTotal))}
                </strong>
              </div>
            ))}
          </div>
          <div className="space-y-1.5 border-t border-slate-100 bg-slate-50/60 px-3.5 py-2.5 text-[11px]">
            <div className="flex justify-between text-slate-600">
              <span>New Purchase Total</span>
              <strong className="font-mono text-slate-900 tabular-nums">
                ₹{formatPaiseToMoney(vm.newPurchaseTotalPaise)}
              </strong>
            </div>
            <div className="flex justify-between text-slate-600">
              <span>Paid Today</span>
              <strong className="font-mono text-emerald-700 tabular-nums">
                ₹{formatPaiseToMoney(vm.newPurchasePaidPaise)}
              </strong>
            </div>
            <div className="flex justify-between text-slate-600">
              <span>Remaining Amount</span>
              <strong
                className={`font-mono tabular-nums ${
                  vm.newPurchasePendingPaise > 0 ? 'text-amber-700' : 'text-emerald-700'
                }`}
              >
                ₹{formatPaiseToMoney(vm.newPurchasePendingPaise)}
              </strong>
            </div>
          </div>
          <div
            className={`border-t border-slate-100 px-3.5 py-2 text-[11px] font-medium ${
              vm.newPurchasePendingPaise === 0
                ? 'bg-emerald-50/50 text-emerald-800'
                : 'bg-amber-50/60 text-amber-800'
            }`}
          >
            {vm.newPurchaseMessage}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <button
            type="button"
            className={secondary}
            onClick={() => {
              const ok = printUiInvoice(invoice, shopInfo);
              if (!ok) onPrintBlocked?.();
            }}
          >
            <Icon name="printer" className="h-4 w-4" />
            Print Invoice
          </button>
          <button
            type="button"
            className={primary}
            onClick={() => {
              const ok = printCustomerPaymentReceipt(
                payment,
                { name: invoice.customerName, phone: invoice.customerPhone },
                customerBalance,
                shopInfo
              );
              if (!ok) onPrintBlocked?.();
            }}
          >
            <Icon name="printer" className="h-4 w-4" />
            Print Payment Receipt
          </button>
          <button type="button" className={secondary} onClick={onClose}>
            Done
          </button>
        </div>
      </div>
    </Modal>
  );
}
