import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { customerPaymentsApi, invoicesApi } from '../../services/businessApi';
import {
  allocatePaymentFifo,
  buildCreateCustomerPaymentRequest,
  computePaymentAllocationSummary,
  formatPaiseToMoney,
  generateIdempotencyKey,
  mapCustomerPaymentDtoToUi,
  mapInvoiceDtoToUi,
  parseMoneyToPaise,
  type UiCustomerPayment,
  type UiInvoice,
} from '../../services/businessAdapters';
import { money } from '../../services';
import type { CreateCustomerPaymentResponse, PaymentCollectionMethod } from '../../types/api';
import { Badge, Icon, Modal, input, primary, secondary } from '../UI';
import {
  canRetryAmbiguousAttempt,
  classifyPaymentSubmitError,
  computeDeterministicPaymentNumber,
  reconcileAmbiguousAttempt,
  type AmbiguousPaymentAttempt,
} from './paymentAttemptState';
import { checkSessionStorageWritable } from './paymentAttemptStorage';

function formatShortDate(iso: string): string {
  if (!iso) return 'Issued';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

function buildInitialAllocInputs(attempt: AmbiguousPaymentAttempt | null): Record<string, string> {
  if (!attempt) return {};
  const map: Record<string, string> = {};
  for (const alloc of attempt.payload.allocations) {
    map[String(alloc.invoice_id)] =
      typeof alloc.allocated_amount === 'number'
        ? alloc.allocated_amount.toFixed(2)
        : String(alloc.allocated_amount);
  }
  return map;
}

export interface RecordCustomerPaymentModalProps {
  userId: string;
  shopId: string;
  customer: {
    id: string;
    name: string;
    phone: string;
    balance: number;
  };
  ambiguousAttempt: AmbiguousPaymentAttempt | null;
  storageBlockedError?: string | null;
  onAmbiguousAttemptChange: (attempt: AmbiguousPaymentAttempt | null) => { ok: boolean; error: string | null };
  onClose: () => void;
  onSuccess: (response: CreateCustomerPaymentResponse) => void;
  onConflictRefresh?: () => void;
  onOpenReceipt?: (payment: UiCustomerPayment, remainingBalance: string | number) => void;
}

const COLLECTION_METHODS: PaymentCollectionMethod[] = ['Cash', 'UPI', 'Card'];

export function RecordCustomerPaymentModal({
  userId,
  shopId,
  customer,
  ambiguousAttempt,
  storageBlockedError,
  onAmbiguousAttemptChange,
  onClose,
  onSuccess,
  onConflictRefresh,
  onOpenReceipt,
}: RecordCustomerPaymentModalProps) {
  const customerIdNum = Number(customer.id);

  const [openInvoices, setOpenInvoices] = useState<UiInvoice[]>([]);
  const [invoicesLoading, setInvoicesLoading] = useState(true);
  const [invoicesError, setInvoicesError] = useState<string | null>(null);
  const fetchSeqRef = useRef(0);

  const [recentPayments, setRecentPayments] = useState<UiCustomerPayment[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [showHistoryPanel, setShowHistoryPanel] = useState(Boolean(ambiguousAttempt));
  const historySeqRef = useRef(0);

  const [amountInput, setAmountInput] = useState(() =>
    ambiguousAttempt ? String(ambiguousAttempt.payload.amount) : ''
  );
  const [paymentMethod, setPaymentMethod] = useState<PaymentCollectionMethod>(() =>
    ambiguousAttempt ? ambiguousAttempt.payload.payment_method : 'Cash'
  );
  const [notes, setNotes] = useState(() =>
    ambiguousAttempt ? (ambiguousAttempt.payload.notes ?? '') : ''
  );
  const [allocInputs, setAllocInputs] = useState<Record<string, string>>(() =>
    buildInitialAllocInputs(ambiguousAttempt)
  );

  const [submitError, setSubmitError] = useState<string | null>(null);
  const [reconcileNotice, setReconcileNotice] = useState<string | null>(null);
  const [integrityError, setIntegrityError] = useState<string | null>(null);
  const [recoveredPayment, setRecoveredPayment] = useState<UiCustomerPayment | null>(null);
  const [conflictDetected, setConflictDetected] = useState(false);
  const [staleBalanceError, setStaleBalanceError] = useState(false);
  const [needsBalanceReview, setNeedsBalanceReview] = useState(false);
  const [localStorageError, setLocalStorageError] = useState<string | null>(() => {
    const check = checkSessionStorageWritable();
    return check.available ? null : check.error;
  });
  const [submitting, setSubmitting] = useState(false);

  const submittingRef = useRef(false);

  const loadOpenInvoices = useCallback(async (): Promise<UiInvoice[]> => {
    if (!Number.isInteger(customerIdNum) || customerIdNum < 1) {
      setOpenInvoices([]);
      setInvoicesLoading(false);
      setInvoicesError('Invalid customer ID.');
      return [];
    }
    const seq = ++fetchSeqRef.current;
    setInvoicesLoading(true);
    setInvoicesError(null);
    try {
      const firstPage = await invoicesApi.list({ customer_id: customerIdNum, page: 1, per_page: 100 });
      if (seq !== fetchSeqRef.current) return [];
      const allDtos = [...firstPage.items];
      const maxPages = Math.min(firstPage.pagination.pages || 1, 10);
      for (let p = 2; p <= maxPages; p += 1) {
        const next = await invoicesApi.list({ customer_id: customerIdNum, page: p, per_page: 100 });
        if (seq !== fetchSeqRef.current) return [];
        allDtos.push(...next.items);
      }

      const collectible = allDtos
        .map(mapInvoiceDtoToUi)
        .filter(inv => inv.returnStatus !== 'full' && (parseMoneyToPaise(inv.balanceDue) ?? 0) > 0)
        .sort((a, b) => {
          const aMs = a.issuedAt ? Date.parse(a.issuedAt) : Number.NaN;
          const bMs = b.issuedAt ? Date.parse(b.issuedAt) : Number.NaN;
          if (Number.isFinite(aMs) && Number.isFinite(bMs) && aMs !== bMs) {
            return aMs - bMs;
          }
          return (Number(a.id) || 0) - (Number(b.id) || 0);
        });

      setOpenInvoices(collectible);
      return collectible;
    } catch (err) {
      if (seq !== fetchSeqRef.current) return [];
      setOpenInvoices([]);
      setInvoicesError(err instanceof Error ? err.message : 'Unable to load customer open invoices.');
      return [];
    } finally {
      if (seq === fetchSeqRef.current) {
        setInvoicesLoading(false);
      }
    }
  }, [customerIdNum]);

  const loadRecentPaymentHistory = useCallback(async (): Promise<UiCustomerPayment[] | null> => {
    if (!Number.isInteger(customerIdNum) || customerIdNum < 1) {
      return null;
    }
    const seq = ++historySeqRef.current;
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const res = await customerPaymentsApi.list(customerIdNum, { page: 1, per_page: 10 });
      if (seq !== historySeqRef.current) return null;
      const mapped = res.items.map(mapCustomerPaymentDtoToUi);
      setRecentPayments(mapped);
      return mapped;
    } catch (err) {
      if (seq !== historySeqRef.current) return null;
      setHistoryError(err instanceof Error ? err.message : 'Unable to load payment history.');
      return null;
    } finally {
      if (seq === historySeqRef.current) {
        setHistoryLoading(false);
      }
    }
  }, [customerIdNum]);

  useEffect(() => {
    void loadOpenInvoices();
  }, [loadOpenInvoices]);

  const totalCollectiblePaise = useMemo(
    () => openInvoices.reduce((acc, inv) => acc + (parseMoneyToPaise(inv.balanceDue) ?? 0), 0),
    [openInvoices]
  );

  const summary = useMemo(
    () =>
      computePaymentAllocationSummary(
        amountInput,
        openInvoices.map(inv => allocInputs[inv.id] ?? '')
      ),
    [amountInput, openInvoices, allocInputs]
  );

  const hasAllocationExceedingDue = useMemo(
    () =>
      openInvoices.some(inv => {
        const raw = (allocInputs[inv.id] ?? '').trim();
        if (!raw) return false;
        const allocPaise = parseMoneyToPaise(raw);
        const duePaise = parseMoneyToPaise(inv.balanceDue) ?? 0;
        return allocPaise === null || allocPaise > duePaise;
      }),
    [openInvoices, allocInputs]
  );

  const currentPayloadValidation = useMemo(() => {
    const nonEmptyAllocations = openInvoices
      .filter(inv => {
        const raw = (allocInputs[inv.id] ?? '').trim();
        return raw !== '' && raw !== '0' && raw !== '0.0' && raw !== '0.00';
      })
      .map(inv => ({
        invoiceId: inv.id,
        invoiceNumber: inv.invoiceNumber,
        allocatedAmountInput: (allocInputs[inv.id] ?? '').trim(),
        balanceDue: inv.balanceDue,
      }));

    return buildCreateCustomerPaymentRequest({
      amountInput,
      paymentMethod,
      notes,
      allocations: nonEmptyAllocations,
    });
  }, [openInvoices, allocInputs, amountInput, paymentMethod, notes]);

  const retryGuard = useMemo(
    () =>
      canRetryAmbiguousAttempt(
        ambiguousAttempt,
        'payload' in currentPayloadValidation ? currentPayloadValidation.payload : null,
        { userId, shopId, customerId: customer.id }
      ),
    [ambiguousAttempt, currentPayloadValidation, userId, shopId, customer.id]
  );

  const effectiveStorageError = storageBlockedError || localStorageError;

  function handleAutoAllocateFifo() {
    setSubmitError(null);
    const targetInput = amountInput.trim() || formatPaiseToMoney(totalCollectiblePaise);
    if (!amountInput.trim() && totalCollectiblePaise > 0) {
      setAmountInput(targetInput);
    }
    const result = allocatePaymentFifo(openInvoices, targetInput);
    if ('error' in result) {
      setSubmitError(result.error);
      return;
    }
    const nextMap: Record<string, string> = {};
    for (const line of result.allocations) {
      nextMap[line.invoiceId] = line.allocatedAmount;
    }
    setAllocInputs(nextMap);
    if (Number(result.remainingUnallocated) > 0) {
      setSubmitError(
        `Payment exceeds total collectible invoice balance (${formatPaiseToMoney(totalCollectiblePaise)}). Adjust payment amount to match.`
      );
    }
  }

  async function runReconciliation(targetAttempt: AmbiguousPaymentAttempt | null, clearOnUnconfirmedNonIdem = false) {
    setShowHistoryPanel(true);
    setReconcileNotice(null);
    setIntegrityError(null);
    onConflictRefresh?.();
    const [, fetchedPayments] = await Promise.all([loadOpenInvoices(), loadRecentPaymentHistory()]);

    setNeedsBalanceReview(false);
    setStaleBalanceError(false);
    setConflictDetected(false);

    if (targetAttempt && fetchedPayments) {
      const result = await reconcileAmbiguousAttempt(targetAttempt, fetchedPayments);
      if (result.status === 'matched' && result.matchedPayment) {
        setRecoveredPayment(result.matchedPayment);
        onAmbiguousAttemptChange(null);
        setSubmitError(null);
        setReconcileNotice(
          `Previous payment ${result.matchedPayment.paymentNumber} (${money(Number(result.matchedPayment.amount))}) was already recorded on the server. Do not submit it again.`
        );
      } else if (result.status === 'integrity_error') {
        setIntegrityError(result.reason || 'Payment reconciliation integrity error.');
        onAmbiguousAttemptChange(targetAttempt);
      } else if (clearOnUnconfirmedNonIdem) {
        onAmbiguousAttemptChange(null);
      } else {
        onAmbiguousAttemptChange(targetAttempt);
        setReconcileNotice(
          `No payment matching ${targetAttempt.expectedPaymentNumber} was found in recent history yet. Because server visibility may be delayed or uncertain, modified attempts remain blocked and the original idempotency key is preserved.`
        );
      }
    } else if (targetAttempt && !fetchedPayments) {
      onAmbiguousAttemptChange(targetAttempt);
      setReconcileNotice(
        'Could not fetch payment history to reconcile the uncertain attempt. Modified attempts remain blocked and the original idempotency key is preserved.'
      );
    } else {
      setSubmitError(null);
    }
  }

  async function handleRefreshInvoicesAndHistory() {
    await runReconciliation(ambiguousAttempt, false);
  }

  async function handleSubmit() {
    if (submittingRef.current || submitting || needsBalanceReview || recoveredPayment || integrityError) return;
    if (!ambiguousAttempt && effectiveStorageError) {
      setSubmitError(effectiveStorageError);
      return;
    }

    if (ambiguousAttempt) {
      if (!retryGuard.allowed) {
        setSubmitError(retryGuard.reason);
        return;
      }
    } else if ('error' in currentPayloadValidation) {
      setSubmitError(currentPayloadValidation.error);
      return;
    }

    let attemptToSend: AmbiguousPaymentAttempt;
    if (ambiguousAttempt) {
      attemptToSend = ambiguousAttempt;
    } else {
      const idemKey = generateIdempotencyKey();
      const expectedPaymentNumber = await computeDeterministicPaymentNumber(shopId, customer.id, idemKey);
      attemptToSend = {
        userId,
        shopId,
        customerId: customer.id,
        idempotencyKey: idemKey,
        expectedPaymentNumber,
        payload: (currentPayloadValidation as { payload: AmbiguousPaymentAttempt['payload'] }).payload,
        startedAtMs: Date.now(),
      };
      // Persist before POST so even a browser reload mid-flight preserves the attempt for reconciliation.
      const saved = onAmbiguousAttemptChange(attemptToSend);
      if (!saved.ok) {
        setLocalStorageError(
          saved.error ||
            'Unable to persist payment attempt in sessionStorage. New payment attempts are blocked.'
        );
        setSubmitError(
          saved.error ||
            'Unable to persist payment attempt in sessionStorage. New payment attempts are blocked.'
        );
        return;
      }
    }

    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    setReconcileNotice(null);
    setIntegrityError(null);
    setConflictDetected(false);
    setStaleBalanceError(false);

    try {
      const response = await customerPaymentsApi.create(
        customerIdNum,
        attemptToSend.payload,
        attemptToSend.idempotencyKey
      );
      onAmbiguousAttemptChange(null);
      onSuccess(response);
    } catch (err) {
      const classified = classifyPaymentSubmitError(err);
      if (classified.disposition === 'reconcile_409') {
        setConflictDetected(true);
        setShowHistoryPanel(true);
        setSubmitError(classified.message);
        const isDuplicateIdem = classified.message.toLowerCase().includes('duplicate payment');
        await runReconciliation(attemptToSend, !isDuplicateIdem);
      } else if (classified.disposition === 'definite_stale_400') {
        onAmbiguousAttemptChange(null);
        setStaleBalanceError(true);
        setNeedsBalanceReview(true);
        setSubmitError(
          `${classified.message} Click "Refresh Invoices & Payment History" to load current invoice balances before submitting again.`
        );
      } else if (classified.disposition === 'definite_rejection') {
        onAmbiguousAttemptChange(null);
        setSubmitError(classified.message);
      } else {
        // Ambiguous outcome (HTTP 408, 429, 5xx, unexpected status, or network/timeout error):
        // preserve exact attempt + idempotency key in parent state and sessionStorage.
        const saved = onAmbiguousAttemptChange(attemptToSend);
        if (!saved.ok) {
          setLocalStorageError(saved.error);
        }
        setSubmitError(classified.message);
      }
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  const canSubmit =
    !submitting &&
    !invoicesLoading &&
    !needsBalanceReview &&
    !recoveredPayment &&
    !integrityError &&
    (!effectiveStorageError || Boolean(ambiguousAttempt)) &&
    openInvoices.length > 0 &&
    summary.isExactMatch &&
    !hasAllocationExceedingDue &&
    retryGuard.allowed;

  const showRefreshAction = Boolean(ambiguousAttempt || conflictDetected || staleBalanceError || integrityError);

  return (
    <Modal title={`Record Payment · ${customer.name}`} close={onClose}>
      <div className="space-y-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
          <div>
            <p className="text-sm font-bold text-slate-900">{customer.name}</p>
            <p className="mt-0.5 font-mono text-slate-600">{customer.phone}</p>
          </div>
          <div className="text-right">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Current Outstanding Balance
            </p>
            <p
              className={`mt-0.5 font-mono text-lg font-bold tabular-nums ${
                customer.balance > 0 ? 'text-rose-600' : 'text-emerald-700'
              }`}
            >
              {money(customer.balance)}
            </p>
          </div>
        </div>

        {recoveredPayment && (
          <div
            role="status"
            className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-900"
          >
            <p className="font-bold">Payment Already Recorded ({recoveredPayment.paymentNumber})</p>
            <p className="mt-1">
              Amount: <strong className="font-mono">{money(Number(recoveredPayment.amount))}</strong> ·{' '}
              {recoveredPayment.paymentMethod} ·{' '}
              {recoveredPayment.paidAt ? formatShortDate(recoveredPayment.paidAt) : 'Recorded'}
            </p>
            {recoveredPayment.allocations.length > 0 && (
              <p className="mt-1 font-mono text-[11px]">
                Allocations:{' '}
                {recoveredPayment.allocations
                  .map(a => `${a.invoiceNumber || `#${a.invoiceId}`}: ${money(Number(a.allocatedAmount))}`)
                  .join(', ')}
              </p>
            )}
            <div className="mt-2.5 flex flex-wrap gap-2">
              {onOpenReceipt && (
                <button
                  type="button"
                  className="rounded-lg border border-emerald-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 cursor-pointer"
                  onClick={() => {
                    onConflictRefresh?.();
                    onOpenReceipt(recoveredPayment, customer.balance);
                  }}
                >
                  View Receipt
                </button>
              )}
            </div>
          </div>
        )}

        {effectiveStorageError && !ambiguousAttempt && (
          <div role="alert" className="rounded-xl border border-red-300 bg-red-50 p-3.5 text-xs text-red-900">
            <p className="font-bold">Session Storage Unavailable — New Payments Blocked</p>
            <p className="mt-1">{effectiveStorageError}</p>
          </div>
        )}

        {integrityError && (
          <div role="alert" className="rounded-xl border border-red-300 bg-red-50 p-3.5 text-xs text-red-900">
            <p className="font-bold">Reconciliation Integrity Error</p>
            <p className="mt-1">{integrityError}</p>
          </div>
        )}

        {ambiguousAttempt && (
          <div
            role="alert"
            className="rounded-xl border border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-950"
          >
            <p className="font-bold">Previous Payment Outcome Unknown</p>
            <p className="mt-1">
              Attempted {money(Number(ambiguousAttempt.payload.amount))} via {ambiguousAttempt.payload.payment_method} (ref{' '}
              <span className="font-mono">{ambiguousAttempt.expectedPaymentNumber}</span>). The original idempotency key
              is preserved across modal closure.
            </p>
            {!retryGuard.allowed && retryGuard.reason && (
              <p className="mt-1.5 font-medium text-red-700">{retryGuard.reason}</p>
            )}
            {reconcileNotice && <p className="mt-1.5 font-medium">{reconcileNotice}</p>}
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block space-y-1.5">
            <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Payment Amount (₹)
            </span>
            <input
              type="number"
              min="0.01"
              step="0.01"
              placeholder={totalCollectiblePaise > 0 ? formatPaiseToMoney(totalCollectiblePaise) : '0.00'}
              className={`${input} font-mono`}
              value={amountInput}
              disabled={submitting || Boolean(recoveredPayment)}
              onChange={e => {
                setAmountInput(e.target.value);
                setSubmitError(null);
              }}
            />
          </label>

          <div className="space-y-1.5">
            <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Payment Method
            </span>
            <div className="grid grid-cols-3 gap-1.5 pt-0.5" role="group" aria-label="Payment collection method">
              {COLLECTION_METHODS.map(m => (
                <button
                  key={m}
                  type="button"
                  disabled={submitting || Boolean(recoveredPayment)}
                  aria-pressed={paymentMethod === m}
                  className={`min-h-10 rounded-xl text-xs font-semibold transition cursor-pointer ${
                    paymentMethod === m
                      ? 'bg-blue-600 text-white shadow-2xs'
                      : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                  onClick={() => {
                    setPaymentMethod(m);
                    setSubmitError(null);
                  }}
                >
                  {m}
                </button>
              ))}
            </div>
          </div>
        </div>

        <label className="block space-y-1.5">
          <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Notes (Optional)
          </span>
          <input
            type="text"
            maxLength={255}
            placeholder="Reference number, UPI transaction ID, or remarks"
            className={input}
            value={notes}
            disabled={submitting || Boolean(recoveredPayment)}
            onChange={e => {
              setNotes(e.target.value);
              setSubmitError(null);
            }}
          />
        </label>

        <div className="overflow-hidden rounded-xl border border-slate-200">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-3.5 py-2.5">
            <div>
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-600">
                Open Collectible Invoices ({openInvoices.length})
              </span>
              {openInvoices.length > 0 && (
                <span className="ml-2 font-mono text-[11px] text-slate-500">
                  Total Collectible: {money(totalCollectiblePaise / 100)}
                </span>
              )}
            </div>
            <button
              type="button"
              disabled={submitting || invoicesLoading || openInvoices.length === 0 || Boolean(recoveredPayment)}
              onClick={handleAutoAllocateFifo}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 text-[11px] font-semibold text-blue-700 transition hover:bg-blue-100 disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
            >
              Auto-Allocate (Oldest First)
            </button>
          </div>

          {invoicesError ? (
            <div className="flex items-center justify-between gap-2 bg-red-50 px-4 py-3 text-red-700">
              <span>{invoicesError}</span>
              <button
                type="button"
                onClick={() => void loadOpenInvoices()}
                className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          ) : invoicesLoading ? (
            <p className="bg-white px-4 py-6 text-center text-slate-500" role="status">
              Loading open invoices...
            </p>
          ) : openInvoices.length === 0 ? (
            <p className="bg-white px-4 py-6 text-center text-slate-500">
              No open invoices with collectible balance for this customer.
            </p>
          ) : (
            <div className="max-h-64 overflow-y-auto bg-white">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 border-b border-slate-100 bg-slate-50 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3 py-2">Invoice</th>
                    <th className="px-3 py-2 text-right">Original</th>
                    <th className="px-3 py-2 text-right">Initial Paid</th>
                    <th className="px-3 py-2 text-right">Balance Due</th>
                    <th className="px-3 py-2 text-right">Allocate (₹)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {openInvoices.map(inv => {
                    const duePaise = parseMoneyToPaise(inv.balanceDue) ?? 0;
                    const rawVal = allocInputs[inv.id] ?? '';
                    const parsedVal = rawVal.trim() ? parseMoneyToPaise(rawVal) : 0;
                    const rowInvalid =
                      rawVal.trim() !== '' && (parsedVal === null || parsedVal > duePaise);
                    return (
                      <tr key={inv.id} className="hover:bg-slate-50/70">
                        <td className="px-3 py-2.5 align-top">
                          <div className="flex flex-wrap items-center gap-1">
                            <span className="font-mono font-bold text-blue-600">{inv.invoiceNumber}</span>
                            {inv.returnStatus === 'partial' && <Badge tone="amber">Partial Return</Badge>}
                          </div>
                          <p className="mt-0.5 text-[11px] text-slate-500">{formatShortDate(inv.issuedAt)}</p>
                        </td>
                        <td className="px-3 py-2.5 align-top text-right font-mono text-slate-700 tabular-nums">
                          {money(Number(inv.totalAmount))}
                        </td>
                        <td className="px-3 py-2.5 align-top text-right font-mono text-slate-500 tabular-nums">
                          {money(Number(inv.paidAmount))}
                        </td>
                        <td className="px-3 py-2.5 align-top text-right font-mono font-bold text-rose-600 tabular-nums">
                          {money(Number(inv.balanceDue))}
                        </td>
                        <td className="px-3 py-2.5 align-top text-right">
                          <div className="inline-flex items-center justify-end gap-1">
                            <input
                              type="number"
                              min="0"
                              max={inv.balanceDue}
                              step="0.01"
                              placeholder="0.00"
                              aria-label={`Allocate amount for ${inv.invoiceNumber}`}
                              disabled={submitting || Boolean(recoveredPayment)}
                              className={`h-8 w-24 rounded-lg border px-2 text-right font-mono text-xs outline-none ${
                                rowInvalid
                                  ? 'border-red-400 bg-red-50 text-red-700'
                                  : 'border-slate-200 bg-white text-slate-900 focus:border-blue-500'
                              }`}
                              value={rawVal}
                              onChange={e => {
                                const val = e.target.value;
                                setAllocInputs(prev => ({ ...prev, [inv.id]: val }));
                                setSubmitError(null);
                              }}
                            />
                            <button
                              type="button"
                              disabled={submitting || Boolean(recoveredPayment)}
                              title="Allocate full balance due"
                              className="h-8 rounded-lg border border-slate-200 bg-slate-50 px-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-100 cursor-pointer"
                              onClick={() => {
                                setAllocInputs(prev => ({ ...prev, [inv.id]: inv.balanceDue }));
                                setSubmitError(null);
                              }}
                            >
                              Full
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="grid grid-cols-3 gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs">
          <div>
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Payment Amount</p>
            <p className="mt-0.5 font-mono font-bold text-slate-900 tabular-nums">
              ₹{summary.paymentAmount}
            </p>
          </div>
          <div>
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Allocated Total</p>
            <p className="mt-0.5 font-mono font-bold text-slate-900 tabular-nums">
              ₹{summary.allocatedTotal}
            </p>
          </div>
          <div className="text-right">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Unallocated</p>
            <p
              className={`mt-0.5 font-mono font-bold tabular-nums ${
                summary.isExactMatch
                  ? 'text-emerald-700'
                  : summary.remainingUnallocatedPaise < 0
                  ? 'text-red-600'
                  : 'text-amber-700'
              }`}
            >
              ₹{summary.remainingUnallocated}
            </p>
          </div>
        </div>

        {showHistoryPanel && (
          <div className="overflow-hidden rounded-xl border border-slate-200">
            <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-600">
              <span>Recent Payment History</span>
              {historyLoading && <span className="font-normal text-slate-500">Refreshing...</span>}
            </div>
            {historyError ? (
              <p className="bg-red-50 px-3.5 py-2.5 text-red-700">{historyError}</p>
            ) : recentPayments.length === 0 ? (
              <p className="bg-white px-3.5 py-3 text-slate-500">
                No recent customer payments returned by server.
              </p>
            ) : (
              <div className="max-h-36 divide-y divide-slate-100 overflow-y-auto bg-white">
                {recentPayments.map(p => (
                  <div key={p.id} className="flex items-center justify-between gap-2 px-3.5 py-2">
                    <div className="min-w-0">
                      <span className="font-mono font-semibold text-blue-600">{p.paymentNumber}</span>{' '}
                      <span className="text-slate-600">· {p.paymentMethod}</span>{' '}
                      <span className="text-slate-400">
                        · {p.paidAt ? formatShortDate(p.paidAt) : 'Recorded'}
                      </span>
                    </div>
                    <strong className="shrink-0 font-mono text-emerald-700 tabular-nums">
                      {money(Number(p.amount))}
                    </strong>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {submitError && (
          <div
            role="alert"
            className={`rounded-xl border px-3.5 py-2.5 text-xs font-medium ${
              ambiguousAttempt || conflictDetected || staleBalanceError || integrityError
                ? 'border-amber-200 bg-amber-50 text-amber-900'
                : 'border-red-200 bg-red-50 text-red-700'
            }`}
          >
            <p>{submitError}</p>
            {showRefreshAction && (
              <div className="mt-2 flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={invoicesLoading || historyLoading}
                  className="rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50 cursor-pointer"
                  onClick={() => void handleRefreshInvoicesAndHistory()}
                >
                  Refresh Invoices &amp; Payment History
                </button>
              </div>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <button type="button" className={secondary} disabled={submitting} onClick={onClose}>
            {recoveredPayment ? 'Close' : 'Cancel'}
          </button>
          {!recoveredPayment && (
            <button
              type="button"
              className={primary}
              disabled={!canSubmit}
              onClick={() => void handleSubmit()}
            >
              <Icon name="check" className="h-4 w-4" />
              {submitting
                ? 'Recording Payment...'
                : ambiguousAttempt
                ? 'Retry Same Payment'
                : 'Record Payment'}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}
