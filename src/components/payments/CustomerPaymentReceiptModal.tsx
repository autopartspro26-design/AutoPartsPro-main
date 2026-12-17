import { money, printCustomerPaymentReceipt } from '../../services';
import type { UiCustomerPayment } from '../../services/businessAdapters';
import type { ShopProfileDto } from '../../types/api';
import { Badge, Icon, Modal, primary, secondary } from '../UI';

function formatReceiptDate(iso: string): string {
  if (!iso) return 'Recorded';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

export interface CustomerPaymentReceiptModalProps {
  payment: UiCustomerPayment;
  customer: {
    name: string;
    phone?: string;
  };
  remainingBalance: string | number;
  shopInfo: string | ShopProfileDto;
  onClose: () => void;
  onPrintBlocked?: () => void;
}

export function CustomerPaymentReceiptModal({
  payment,
  customer,
  remainingBalance,
  shopInfo,
  onClose,
  onPrintBlocked,
}: CustomerPaymentReceiptModalProps) {
  const shopName = typeof shopInfo === 'string' ? shopInfo : shopInfo.name;
  const amountNum = Number(payment.amount) || 0;
  const balanceNum = Number(remainingBalance) || 0;

  return (
    <Modal title={`Payment Receipt · ${payment.paymentNumber}`} close={onClose}>
      <div className="space-y-4 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-4">
          <div>
            <h3 className="text-base font-extrabold tracking-tight text-blue-700">{shopName}</h3>
            <p className="mt-0.5 font-mono text-xs text-slate-500">
              Receipt #{payment.paymentNumber} · {formatReceiptDate(payment.paidAt)}
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            <Badge tone="blue">{payment.paymentMethod}</Badge>
            <Badge tone="green">RECEIVED</Badge>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-3.5">
          <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Customer</p>
          <p className="mt-0.5 text-sm font-bold text-slate-900">{customer.name}</p>
          {customer.phone && <p className="mt-0.5 font-mono text-slate-600">{customer.phone}</p>}
          {payment.createdByName && (
            <p className="mt-1 text-[11px] text-slate-500">Recorded by: {payment.createdByName}</p>
          )}
          {payment.notes && <p className="mt-1 text-[11px] text-slate-600">Notes: {payment.notes}</p>}
        </div>

        <div className="overflow-hidden rounded-xl border border-slate-200/90">
          <div className="border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
            Invoice Allocations ({payment.allocations.length})
          </div>
          <div className="divide-y divide-slate-100 bg-white">
            {payment.allocations.map(alloc => (
              <div key={alloc.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                <span className="font-mono font-semibold text-blue-600">
                  {alloc.invoiceNumber || `#${alloc.invoiceId}`}
                </span>
                <strong className="font-mono text-slate-900 tabular-nums">
                  {money(Number(alloc.allocatedAmount) || 0)}
                </strong>
              </div>
            ))}
          </div>
        </div>

        <div className="space-y-1.5 rounded-xl border border-slate-200/90 bg-slate-50/60 p-3.5">
          <div className="flex justify-between font-bold text-slate-900">
            <span>Amount Received</span>
            <span className="font-mono text-sm text-blue-700 tabular-nums">{money(amountNum)}</span>
          </div>
          <div className="flex justify-between text-slate-600">
            <span>Remaining Customer Balance</span>
            <strong
              className={`font-mono tabular-nums ${balanceNum > 0 ? 'text-rose-600' : 'text-emerald-700'}`}
            >
              {money(balanceNum)}
            </strong>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <button
            type="button"
            className={primary}
            onClick={() => {
              const ok = printCustomerPaymentReceipt(payment, customer, remainingBalance, shopInfo);
              if (!ok) onPrintBlocked?.();
            }}
          >
            <Icon name="printer" className="h-4 w-4" />
            Print Receipt
          </button>
          <button type="button" className={secondary} onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </Modal>
  );
}
