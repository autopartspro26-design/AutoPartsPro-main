import {
  parseMoneyToPaise,
  type UiCombinedCheckoutResult,
} from '../../services/businessAdapters';

export type ReceiptPaymentBadgeStatus = 'PAID' | 'PARTIALLY PAID' | 'PAYMENT PENDING';

export interface PreviousDueLineSummary {
  id: string;
  invoiceNumber: string;
  paidPaise: number;
  remainingPaise: number;
  status: ReceiptPaymentBadgeStatus;
}

export interface CombinedReceiptViewModel {
  displayInvoiceLabel: string;
  overallStatus: ReceiptPaymentBadgeStatus;
  receivedTodayPaise: number;
  remainingToCollectPaise: number;
  previousDuesPaidPaise: number;
  remainingOldDuesPaise: number;
  previousDuesStatus: ReceiptPaymentBadgeStatus | null;
  previousDuesMessage: string | null;
  previousDuesItems: PreviousDueLineSummary[];
  newPurchaseTotalPaise: number;
  newPurchasePaidPaise: number;
  newPurchasePendingPaise: number;
  newPurchaseStatus: ReceiptPaymentBadgeStatus;
  newPurchaseMessage: string;
}

export function formatRupeesShort(paise: number): string {
  const safe = Math.max(0, Math.round(paise));
  if (safe % 100 === 0) {
    return `₹${(safe / 100).toLocaleString('en-IN')}`;
  }
  return `₹${(safe / 100).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function sanitizeOwnerInvoiceNumber(invoiceNumber: string, fallbackId: string): string {
  const trimmed = (invoiceNumber || '').trim();
  if (!trimmed || trimmed.toUpperCase().startsWith('INV-IDEM-')) {
    return `#${fallbackId}`;
  }
  return trimmed;
}

export function buildCombinedReceiptViewModel(
  result: UiCombinedCheckoutResult
): CombinedReceiptViewModel {
  const { invoice, payment, customerBalance, updatedInvoices } = result;

  const receivedTodayPaise = parseMoneyToPaise(payment.amount) ?? 0;
  const remainingToCollectPaise = Math.max(0, parseMoneyToPaise(customerBalance) ?? 0);

  const newPurchaseTotalPaise = Math.max(0, parseMoneyToPaise(invoice.totalAmount) ?? 0);
  const newPurchasePaidPaise = Math.max(0, parseMoneyToPaise(invoice.paidAmount) ?? 0);
  const newPurchasePendingPaise = Math.max(0, parseMoneyToPaise(invoice.balanceDue) ?? 0);

  const previousAllocations = payment.allocations.filter(a => a.invoiceId !== invoice.id);
  const previousDuesPaidPaise = previousAllocations.reduce(
    (sum, alloc) => sum + Math.max(0, parseMoneyToPaise(alloc.allocatedAmount) ?? 0),
    0
  );

  const updatedById = new Map(updatedInvoices.map(u => [String(u.id), u]));
  const previousDuesItems: PreviousDueLineSummary[] = previousAllocations.map(alloc => {
    const paidPaise = Math.max(0, parseMoneyToPaise(alloc.allocatedAmount) ?? 0);
    const updated = updatedById.get(alloc.invoiceId);
    const remainingPaise = updated
      ? Math.max(0, parseMoneyToPaise(updated.balance_due) ?? 0)
      : 0;
    const status: ReceiptPaymentBadgeStatus =
      remainingPaise === 0
        ? 'PAID'
        : paidPaise > 0
        ? 'PARTIALLY PAID'
        : 'PAYMENT PENDING';
    return {
      id: alloc.id,
      invoiceNumber: sanitizeOwnerInvoiceNumber(
        alloc.invoiceNumber || updated?.invoice_number || '',
        alloc.invoiceId
      ),
      paidPaise,
      remainingPaise,
      status,
    };
  });

  const remainingOldDuesPaise = Math.max(0, remainingToCollectPaise - newPurchasePendingPaise);

  let previousDuesStatus: ReceiptPaymentBadgeStatus | null = null;
  let previousDuesMessage: string | null = null;
  if (previousDuesItems.length > 0 || remainingOldDuesPaise > 0) {
    if (remainingOldDuesPaise === 0) {
      previousDuesStatus = 'PAID';
      previousDuesMessage = 'Previous dues are fully paid.';
    } else if (previousDuesPaidPaise > 0) {
      previousDuesStatus = 'PARTIALLY PAID';
      previousDuesMessage = `${formatRupeesShort(remainingOldDuesPaise)} is still pending from previous dues.`;
    } else {
      previousDuesStatus = 'PAYMENT PENDING';
      previousDuesMessage = `${formatRupeesShort(remainingOldDuesPaise)} is still pending from previous dues.`;
    }
  }

  const newPurchaseStatus: ReceiptPaymentBadgeStatus =
    newPurchasePendingPaise === 0
      ? 'PAID'
      : newPurchasePaidPaise > 0
      ? 'PARTIALLY PAID'
      : 'PAYMENT PENDING';

  const newPurchaseMessage =
    newPurchasePendingPaise === 0
      ? 'New purchase is fully paid.'
      : `${formatRupeesShort(newPurchasePendingPaise)} is still pending for the new purchase.`;

  const overallStatus: ReceiptPaymentBadgeStatus =
    remainingToCollectPaise === 0
      ? 'PAID'
      : receivedTodayPaise > 0
      ? 'PARTIALLY PAID'
      : 'PAYMENT PENDING';

  const displayInvoiceLabel = sanitizeOwnerInvoiceNumber(invoice.invoiceNumber, invoice.id);

  return {
    displayInvoiceLabel,
    overallStatus,
    receivedTodayPaise,
    remainingToCollectPaise,
    previousDuesPaidPaise,
    remainingOldDuesPaise,
    previousDuesStatus,
    previousDuesMessage,
    previousDuesItems,
    newPurchaseTotalPaise,
    newPurchasePaidPaise,
    newPurchasePendingPaise,
    newPurchaseStatus,
    newPurchaseMessage,
  };
}
