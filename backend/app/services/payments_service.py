from decimal import Decimal, InvalidOperation
import hashlib
import math
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (
    AuditLog,
    Customer,
    CustomerPayment,
    CustomerPaymentAllocation,
    Invoice,
    InvoiceReturn,
    User,
)
from app.models.base import utc_now
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO
from app.services.catalogue_service import MAX_INT32, MAX_MONEY

VALID_COLLECTION_METHODS = {"Cash", "UPI", "Card"}
ALLOWED_PAYMENT_FIELDS = {"amount", "payment_method", "notes", "allocations", "idempotency_key"}
ALLOWED_ALLOCATION_FIELDS = {"invoice_id", "allocated_amount"}


class PaymentValidationError(ValueError):
    """Raised when customer payment input fails validation."""


class PaymentNotFoundError(LookupError):
    """Raised when customer or invoice cannot be found in the authenticated shop."""


class PaymentConflictError(RuntimeError):
    """Raised on duplicate submission, inactive customer, or overpayment/return conflict."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _parse_positive_money(value: object, *, field: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise PaymentValidationError(f"{field} must be a positive number.")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise PaymentValidationError(f"{field} must be finite.")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise PaymentValidationError(f"{field} must be a valid number.") from exc
    if not dec.is_finite() or dec <= Decimal("0.00"):
        raise PaymentValidationError(f"{field} must be greater than zero.")
    if dec > MAX_MONEY:
        raise PaymentValidationError(f"{field} exceeds maximum allowed amount.")
    quantized = dec.quantize(Decimal("0.01"))
    if quantized != dec:
        raise PaymentValidationError(f"{field} must have at most 2 decimal places.")
    return quantized


def compute_invoice_collectible_balance(invoice: Invoice, returns: list[InvoiceReturn]) -> Decimal:
    """Compute remaining collectible balance for an invoice accounting for paid_amount and returns."""
    if invoice.return_status == "full":
        return Decimal("0.00")
    inv_total = Decimal(invoice.total_amount)
    paid_amt = Decimal(invoice.paid_amount)
    total_refunded = sum((Decimal(r.refund_amount) for r in returns), Decimal("0.00"))
    total_bal_adj = sum((Decimal(r.balance_adjusted) for r in returns), Decimal("0.00"))
    return max(
        Decimal("0.00"),
        min(
            (inv_total - total_refunded - paid_amt).quantize(Decimal("0.01")),
            (inv_total - paid_amt - total_bal_adj).quantize(Decimal("0.01")),
        ),
    )


def compute_invoice_payment_status(invoice: Invoice, returns: list[InvoiceReturn]) -> str:
    """Compute invoice payment_status against its return-aware collectible balance."""
    collectible = compute_invoice_collectible_balance(invoice, returns)
    if collectible <= Decimal("0.00"):
        return "paid"
    if Decimal(invoice.paid_amount) > Decimal("0.00"):
        return "partial"
    return "unpaid"


def serialize_payment(
    payment: CustomerPayment,
    *,
    creator_name: str | None = None,
    invoice_numbers: dict[int, str] | None = None,
) -> dict:
    inv_map = invoice_numbers or {}
    return {
        "id": payment.id,
        "shop_id": payment.shop_id,
        "payment_number": payment.payment_number,
        "customer_id": payment.customer_id,
        "amount": f"{Decimal(payment.amount):.2f}",
        "payment_method": payment.payment_method,
        "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
        "notes": payment.notes,
        "created_by_user_id": payment.created_by_user_id,
        "created_by_name": creator_name,
        "created_at": payment.created_at.isoformat() if payment.created_at else None,
        "allocations": [
            {
                "id": alloc.id,
                "invoice_id": alloc.invoice_id,
                "invoice_number": inv_map.get(alloc.invoice_id)
                or (alloc.invoice.invoice_number if alloc.invoice is not None else None),
                "allocated_amount": f"{Decimal(alloc.allocated_amount):.2f}",
            }
            for alloc in sorted(payment.allocations, key=lambda a: a.id)
        ],
    }


def list_customer_payments(
    *,
    shop_id: int,
    customer_id: int,
    page: int = 1,
    per_page: int = 20,
) -> dict:
    """List paginated payment history for a customer in the authenticated shop."""
    if page < 1:
        raise PaymentValidationError("page must be at least 1.")
    if per_page < 1 or per_page > 100:
        raise PaymentValidationError("per_page must be between 1 and 100.")

    customer = db.session.execute(
        select(Customer).where(Customer.id == customer_id, Customer.shop_id == shop_id)
    ).scalar_one_or_none()
    if customer is None:
        raise PaymentNotFoundError("Customer not found.")

    base_stmt = select(CustomerPayment).where(
        CustomerPayment.shop_id == shop_id,
        CustomerPayment.customer_id == customer_id,
    )
    total = db.session.execute(
        select(func.count()).select_from(base_stmt.subquery())
    ).scalar_one()

    rows = (
        db.session.execute(
            base_stmt.options(
                selectinload(CustomerPayment.allocations).selectinload(CustomerPaymentAllocation.invoice)
            )
            .order_by(CustomerPayment.paid_at.desc(), CustomerPayment.id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
        .scalars()
        .all()
    )

    creator_ids = {p.created_by_user_id for p in rows if p.created_by_user_id is not None}
    creators: dict[int, str] = {}
    if creator_ids:
        user_rows = db.session.execute(
            select(User.id, User.full_name).where(User.id.in_(creator_ids))
        ).all()
        creators = {uid: name for uid, name in user_rows}

    pages = math.ceil(total / per_page) if total > 0 else 0
    return {
        "items": [
            serialize_payment(
                p,
                creator_name=creators.get(p.created_by_user_id) if p.created_by_user_id else None,
            )
            for p in rows
        ],
        "pagination": {
            "page": page,
            "per_page": per_page,
            "total": total,
            "pages": pages,
            "has_next": page < pages,
            "has_prev": page > 1 and pages > 0,
        },
    }


def _validate_payment_payload(payload: dict, *, idempotency_key: str | None) -> dict:
    if not isinstance(payload, dict) or not payload:
        raise PaymentValidationError("Request body must be a non-empty JSON object.")
    unknown = set(payload.keys()) - ALLOWED_PAYMENT_FIELDS
    if unknown:
        raise PaymentValidationError(f"Unsupported payment fields: {', '.join(sorted(unknown))}.")

    amount = _parse_positive_money(payload.get("amount"), field="amount")

    method = payload.get("payment_method")
    if not isinstance(method, str) or method.strip() not in VALID_COLLECTION_METHODS:
        raise PaymentValidationError("payment_method must be one of: Cash, UPI, Card.")
    clean_method = method.strip()

    raw_notes = payload.get("notes")
    if raw_notes is None:
        clean_notes = None
    elif not isinstance(raw_notes, str):
        raise PaymentValidationError("notes must be a string or null.")
    else:
        clean_notes = raw_notes.strip() or None
        if clean_notes is not None and len(clean_notes) > 255:
            raise PaymentValidationError("notes must not exceed 255 characters.")

    raw_idem = idempotency_key if idempotency_key is not None else payload.get("idempotency_key")
    clean_idem: str | None = None
    if raw_idem is not None:
        if not isinstance(raw_idem, str):
            raise PaymentValidationError("idempotency_key must be a string.")
        stripped_idem = raw_idem.strip()
        if not stripped_idem:
            raise PaymentValidationError("idempotency_key must not be empty.")
        if len(stripped_idem) > 128:
            raise PaymentValidationError("idempotency_key must not exceed 128 characters.")
        clean_idem = stripped_idem

    raw_allocs = payload.get("allocations")
    if not isinstance(raw_allocs, list) or not raw_allocs:
        raise PaymentValidationError("allocations must be a non-empty list.")

    seen_invoice_ids: set[int] = set()
    allocations: list[tuple[int, Decimal]] = []
    alloc_sum = Decimal("0.00")

    for idx, entry in enumerate(raw_allocs):
        if not isinstance(entry, dict):
            raise PaymentValidationError(f"allocations[{idx}] must be an object.")
        unknown_alloc = set(entry.keys()) - ALLOWED_ALLOCATION_FIELDS
        if unknown_alloc:
            raise PaymentValidationError(
                f"Unsupported allocation fields: {', '.join(sorted(unknown_alloc))}."
            )
        inv_id = entry.get("invoice_id")
        if isinstance(inv_id, bool) or not isinstance(inv_id, int) or inv_id < 1 or inv_id > MAX_INT32:
            raise PaymentValidationError(f"allocations[{idx}].invoice_id must be a positive integer.")
        if inv_id in seen_invoice_ids:
            raise PaymentValidationError("Duplicate invoice_id values are not allowed in allocations.")
        seen_invoice_ids.add(inv_id)

        alloc_amt = _parse_positive_money(
            entry.get("allocated_amount"), field=f"allocations[{idx}].allocated_amount"
        )
        alloc_sum = (alloc_sum + alloc_amt).quantize(Decimal("0.01"))
        allocations.append((inv_id, alloc_amt))

    if alloc_sum != amount:
        raise PaymentValidationError("Sum of allocated_amount values must exactly equal payment amount.")

    return {
        "amount": amount,
        "payment_method": clean_method,
        "notes": clean_notes,
        "idempotency_key": clean_idem,
        "allocations": allocations,
    }


def record_customer_payment(
    *,
    shop_id: int,
    customer_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
    idempotency_key: str | None = None,
) -> dict:
    """Atomically record a customer payment and allocate it across specific shop invoices."""
    parsed = _validate_payment_payload(payload, idempotency_key=idempotency_key)
    amount = parsed["amount"]
    allocations = parsed["allocations"]
    sorted_invoice_ids = sorted(inv_id for inv_id, _amt in allocations)

    if parsed["idempotency_key"] is not None:
        digest = hashlib.sha256(
            f"{shop_id}:{customer_id}:{parsed['idempotency_key']}".encode("utf-8")
        ).hexdigest()[:16].upper()
        fixed_payment_number: str | None = f"PAY-IDEM-{digest}"
    else:
        fixed_payment_number = None

    for attempt in range(3):
        now = utc_now()
        try:
            # 1. Lock Customer FIRST
            customer = db.session.execute(
                select(Customer)
                .where(Customer.id == customer_id, Customer.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if customer is None:
                db.session.rollback()
                raise PaymentNotFoundError("Customer not found.")
            if not customer.is_active:
                db.session.rollback()
                raise PaymentConflictError("Cannot record payment for an inactive customer.")

            # 2. Duplicate submission check (before allocating)
            if fixed_payment_number is not None:
                existing_pay = db.session.execute(
                    select(CustomerPayment.id).where(
                        CustomerPayment.shop_id == shop_id,
                        CustomerPayment.payment_number == fixed_payment_number,
                    )
                ).scalar_one_or_none()
                if existing_pay is not None:
                    db.session.rollback()
                    raise PaymentConflictError("Duplicate payment submission.")

            # 3. Lock target Invoice rows in ascending ID order
            locked_invoices = (
                db.session.execute(
                    select(Invoice)
                    .where(Invoice.shop_id == shop_id, Invoice.id.in_(sorted_invoice_ids))
                    .order_by(Invoice.id.asc())
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            invoices_by_id = {inv.id: inv for inv in locked_invoices}
            if len(invoices_by_id) != len(sorted_invoice_ids):
                db.session.rollback()
                raise PaymentNotFoundError("One or more invoices were not found.")

            # Load returns for locked invoices to compute return-aware collectible balances
            return_rows = (
                db.session.execute(
                    select(InvoiceReturn).where(
                        InvoiceReturn.shop_id == shop_id,
                        InvoiceReturn.invoice_id.in_(sorted_invoice_ids),
                    )
                )
                .scalars()
                .all()
            )
            returns_by_invoice: dict[int, list[InvoiceReturn]] = {iid: [] for iid in sorted_invoice_ids}
            for ret in return_rows:
                returns_by_invoice[ret.invoice_id].append(ret)

            for inv_id, alloc_amt in allocations:
                inv = invoices_by_id[inv_id]
                if inv.customer_id != customer.id:
                    db.session.rollback()
                    raise PaymentValidationError("All allocated invoices must belong to this customer.")
                if inv.return_status == "full":
                    db.session.rollback()
                    raise PaymentConflictError(
                        f"Invoice {inv.invoice_number} is fully returned and cannot accept payments."
                    )
                collectible = compute_invoice_collectible_balance(inv, returns_by_invoice[inv_id])
                if alloc_amt > collectible:
                    db.session.rollback()
                    raise PaymentConflictError(
                        f"Allocated amount ({alloc_amt:.2f}) exceeds remaining collectible balance "
                        f"({collectible:.2f}) for invoice {inv.invoice_number}."
                    )

            if amount > Decimal(customer.balance):
                db.session.rollback()
                raise PaymentConflictError(
                    f"Payment amount ({amount:.2f}) exceeds customer's outstanding balance ({Decimal(customer.balance):.2f})."
                )

            payment_number = fixed_payment_number or f"PAY-{uuid.uuid4().hex[:12].upper()}"
            payment = CustomerPayment(
                shop_id=shop_id,
                payment_number=payment_number,
                customer_id=customer.id,
                amount=amount,
                payment_method=parsed["payment_method"],
                paid_at=now,
                notes=parsed["notes"],
                created_by_user_id=actor_user_id,
            )
            db.session.add(payment)
            db.session.flush()

            updated_invoices: list[dict] = []
            inv_numbers: dict[int, str] = {}
            for inv_id, alloc_amt in allocations:
                inv = invoices_by_id[inv_id]
                inv_numbers[inv.id] = inv.invoice_number
                db.session.add(
                    CustomerPaymentAllocation(
                        shop_id=shop_id,
                        payment_id=payment.id,
                        invoice_id=inv.id,
                        allocated_amount=alloc_amt,
                    )
                )
                inv.paid_amount = (Decimal(inv.paid_amount) + alloc_amt).quantize(Decimal("0.01"))
                remaining_due = compute_invoice_collectible_balance(inv, returns_by_invoice[inv.id])
                updated_invoices.append(
                    {
                        "id": inv.id,
                        "invoice_number": inv.invoice_number,
                        "paid_amount": f"{Decimal(inv.paid_amount):.2f}",
                        "balance_due": f"{remaining_due:.2f}",
                        "payment_status": compute_invoice_payment_status(inv, returns_by_invoice[inv.id]),
                    }
                )

            customer.balance = max(
                Decimal("0.00"),
                (Decimal(customer.balance) - amount).quantize(Decimal("0.01")),
            )

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="customer_payment_recorded",
                    entity_type="customer_payment",
                    entity_id=payment.id,
                    entity_label=payment_number,
                    summary=f"Recorded {parsed['payment_method']} payment of {amount:.2f} for {customer.name}",
                    details_json={
                        "customer_id": customer.id,
                        "amount": f"{amount:.2f}",
                        "payment_method": parsed["payment_method"],
                        "allocations": [
                            {"invoice_id": iid, "allocated_amount": f"{amt:.2f}"}
                            for iid, amt in allocations
                        ],
                    },
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )

            creator = db.session.execute(
                select(User.full_name).where(User.id == actor_user_id)
            ).scalar_one_or_none()

            db.session.commit()
            return {
                "payment": serialize_payment(
                    payment, creator_name=creator, invoice_numbers=inv_numbers
                ),
                "customer_balance": f"{Decimal(customer.balance):.2f}",
                "updated_invoices": updated_invoices,
            }
        except (PaymentValidationError, PaymentNotFoundError, PaymentConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            if fixed_payment_number is not None:
                raise PaymentConflictError("Duplicate payment submission.") from exc
            if attempt < 2:
                continue
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise PaymentConflictError("Unable to record payment due to concurrent update.")
