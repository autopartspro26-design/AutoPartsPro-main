import {
  computeAutoCombinedCheckoutAllocation,
  parseMoneyToPaise,
  type UiInvoice,
} from '../../services/businessAdapters';

export interface PosCombinedAllocationState {
  payment: string;
  autoMode: boolean;
  oldAllocations: Record<string, string>;
  newInvoiceAllocInput: string;
}

/**
 * Pure state transition for POS combined checkout when Received Today (`payment`)
 * or underlying cart/invoice inputs change.
 *
 * - Never mutates state when an unresolved pending attempt exists.
 * - Resets allocations to zero and restores `autoMode = true` when tender is empty/zero/invalid.
 * - In `autoMode`, recalculates oldest-first allocations from the exact tender amount.
 * - When `autoMode` is false (deliberate manual override with positive tender), preserves manual allocations.
 */
export function computeNextPosCombinedState(params: {
  nextPayment: string;
  currentAutoMode: boolean;
  currentOldAllocations: Record<string, string>;
  currentNewInvoiceAllocInput: string;
  openInvoices: ReadonlyArray<UiInvoice>;
  newInvoiceTotalPaise: number;
  hasPendingAttempt: boolean;
}): PosCombinedAllocationState {
  const {
    nextPayment,
    currentAutoMode,
    currentOldAllocations,
    currentNewInvoiceAllocInput,
    openInvoices,
    newInvoiceTotalPaise,
    hasPendingAttempt,
  } = params;

  if (hasPendingAttempt) {
    return {
      payment: nextPayment,
      autoMode: currentAutoMode,
      oldAllocations: currentOldAllocations,
      newInvoiceAllocInput: currentNewInvoiceAllocInput,
    };
  }

  const parsedTendered = parseMoneyToPaise(nextPayment);
  const hasPositiveTender = parsedTendered !== null && parsedTendered > 0;

  if (!hasPositiveTender) {
    return {
      payment: nextPayment,
      autoMode: true,
      oldAllocations: {},
      newInvoiceAllocInput: '0.00',
    };
  }

  if (!currentAutoMode) {
    return {
      payment: nextPayment,
      autoMode: false,
      oldAllocations: currentOldAllocations,
      newInvoiceAllocInput: currentNewInvoiceAllocInput,
    };
  }

  const auto = computeAutoCombinedCheckoutAllocation(
    openInvoices,
    newInvoiceTotalPaise,
    nextPayment
  );
  return {
    payment: nextPayment,
    autoMode: true,
    oldAllocations: auto.oldAllocationsMap,
    newInvoiceAllocInput: auto.newInvoiceAllocatedAmount,
  };
}
