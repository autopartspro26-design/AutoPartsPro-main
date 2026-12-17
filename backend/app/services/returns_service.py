from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import joinedload, selectinload

from app.extensions import db
from app.models import (
    AuditLog,
    Customer,
    Invoice,
    InvoiceItem,
    InvoiceReturn,
    InvoiceReturnItem,
    Product,
    StockMovement,
)
from app.models.base import utc_now
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO
from app.services.catalogue_service import MAX_INT32, MAX_MONEY, _escape_like
from app.services.invoices_service import serialize_invoice

ALLOWED_RETURN_FIELDS = {"items", "restock", "notes"}
ALLOWED_RETURN_ITEM_FIELDS = {"invoice_item_id", "quantity"}
PROTECTED_RETURN_FIELDS = {
    "id",
    "shop_id",
    "invoice_id",
    "return_type",
    "processed_by_user_id",
    "refund_amount",
    "balance_adjusted",
    "returned_at",
    "created_at",
    "updated_at",
}
VALID_RETURN_TYPES = {"", "full", "partial"}


class ReturnValidationError(ValueError):
    """Raised when return query parameters or payload fail validation."""


class ReturnNotFoundError(LookupError):
    """Raised when an invoice, return, or invoice item does not exist in the authenticated shop."""


class ReturnConflictError(ValueError):
    """Raised when a return violates remaining returnable quantities or invoice state."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _validate_pagination(page: int, per_page: int) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ReturnValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise ReturnValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    return page, per_page


def _parse_iso_date(value: str, *, field: str, end_of_day: bool) -> datetime | None:
    clean = value.strip()
    if not clean:
        return None
    try:
        parsed = datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ReturnValidationError(f"Query parameter '{field}' must be in YYYY-MM-DD format.") from exc
    base = datetime.combine(parsed, time.min)
    return base + timedelta(days=1) if end_of_day else base


def serialize_return_item(item: InvoiceReturnItem) -> dict:
    return {
        "id": item.id,
        "shop_id": item.shop_id,
        "invoice_id": item.invoice_id,
        "return_id": item.return_id,
        "invoice_item_id": item.invoice_item_id,
        "product_id": item.product_id,
        "quantity": item.quantity,
        "refund_amount": f"{Decimal(item.refund_amount):.2f}",
    }


def serialize_return(inv_return: InvoiceReturn) -> dict:
    inv = inv_return.invoice
    return {
        "id": inv_return.id,
        "shop_id": inv_return.shop_id,
        "invoice_id": inv_return.invoice_id,
        "invoice_number": inv.invoice_number if inv is not None else None,
        "customer_name": inv.customer_name if inv is not None else None,
        "return_type": inv_return.return_type,
        "processed_by_user_id": inv_return.processed_by_user_id,
        "refund_amount": f"{Decimal(inv_return.refund_amount):.2f}",
        "balance_adjusted": f"{Decimal(inv_return.balance_adjusted):.2f}",
        "returned_at": inv_return.returned_at.isoformat() if inv_return.returned_at else None,
        "notes": inv_return.notes,
        "items": [serialize_return_item(item) for item in inv_return.items],
    }


def list_returns(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    invoice_id: int | None = None,
    return_type: str = "",
    date_from: str = "",
    date_to: str = "",
    q: str = "",
) -> dict:
    """List shop-scoped invoice returns with pagination and filters."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    if invoice_id is not None and (isinstance(invoice_id, bool) or not isinstance(invoice_id, int) or invoice_id < 1):
        raise ReturnValidationError("Query parameter 'invoice_id' must be a positive integer.")
    if not isinstance(q, str):
        raise ReturnValidationError("Query parameter 'q' must be a string.")

    clean_type = return_type.strip().lower()
    if clean_type not in VALID_RETURN_TYPES:
        raise ReturnValidationError("Query parameter 'return_type' must be one of: full, partial.")

    start_dt = _parse_iso_date(date_from, field="date_from", end_of_day=False)
    end_dt = _parse_iso_date(date_to, field="date_to", end_of_day=True)
    if start_dt and end_dt and start_dt >= end_dt:
        raise ReturnValidationError("'date_from' cannot be after 'date_to'.")

    stmt = (
        select(InvoiceReturn)
        .join(Invoice, (Invoice.id == InvoiceReturn.invoice_id) & (Invoice.shop_id == InvoiceReturn.shop_id))
        .where(InvoiceReturn.shop_id == shop_id)
    )
    if invoice_id is not None:
        stmt = stmt.where(InvoiceReturn.invoice_id == invoice_id)
    if clean_type:
        stmt = stmt.where(InvoiceReturn.return_type == clean_type)
    if start_dt is not None:
        stmt = stmt.where(InvoiceReturn.returned_at >= start_dt)
    if end_dt is not None:
        stmt = stmt.where(InvoiceReturn.returned_at < end_dt)

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                Invoice.invoice_number.ilike(pattern, escape="\\"),
                Invoice.customer_name.ilike(pattern, escape="\\"),
                InvoiceReturn.notes.ilike(pattern, escape="\\"),
            )
        )

    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.session.execute(
            stmt.options(selectinload(InvoiceReturn.items), joinedload(InvoiceReturn.invoice))
            .order_by(InvoiceReturn.returned_at.desc(), InvoiceReturn.id.desc())
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )
    pages = (total + safe_per_page - 1) // safe_per_page if total > 0 else 0
    return {
        "items": [serialize_return(r) for r in rows],
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
    }


def list_invoice_returns(*, shop_id: int, invoice_id: int) -> dict:
    """Retrieve return history for a single shop-scoped invoice."""
    invoice = db.session.execute(
        select(Invoice).where(Invoice.id == invoice_id, Invoice.shop_id == shop_id)
    ).scalar_one_or_none()
    if invoice is None:
        raise ReturnNotFoundError("Invoice not found.")

    rows = (
        db.session.execute(
            select(InvoiceReturn)
            .options(selectinload(InvoiceReturn.items), joinedload(InvoiceReturn.invoice))
            .where(InvoiceReturn.shop_id == shop_id, InvoiceReturn.invoice_id == invoice_id)
            .order_by(InvoiceReturn.returned_at.desc(), InvoiceReturn.id.desc())
        )
        .scalars()
        .all()
    )
    return {
        "invoice_id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "return_status": invoice.return_status,
        "returns": [serialize_return(r) for r in rows],
    }


def _validate_create_return_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ReturnValidationError("Request body must be a valid JSON object.")
    if any(field in payload for field in PROTECTED_RETURN_FIELDS):
        raise ReturnValidationError("Protected return fields cannot be supplied.")
    unknown = set(payload.keys()) - ALLOWED_RETURN_FIELDS
    if unknown:
        raise ReturnValidationError(f"Unsupported return fields: {', '.join(sorted(unknown))}.")

    restock = payload.get("restock", True)
    if not isinstance(restock, bool):
        raise ReturnValidationError("restock must be a boolean.")

    raw_notes = payload.get("notes")
    if raw_notes is None:
        notes = None
    elif not isinstance(raw_notes, str):
        raise ReturnValidationError("notes must be a string or null.")
    else:
        cleaned = raw_notes.strip()
        if len(cleaned) > 255:
            raise ReturnValidationError("notes must not exceed 255 characters.")
        notes = cleaned or None

    validated_items: list[tuple[int, int]] | None = None
    if "items" in payload:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ReturnValidationError("items must be a non-empty array when provided.")
        seen_ids: set[int] = set()
        validated_items = []
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                raise ReturnValidationError("Each return item must be a JSON object.")
            if any(field in raw_item for field in PROTECTED_RETURN_FIELDS):
                raise ReturnValidationError("Protected return item fields cannot be supplied.")
            item_unknown = set(raw_item.keys()) - ALLOWED_RETURN_ITEM_FIELDS
            if item_unknown:
                raise ReturnValidationError(
                    f"Unsupported return item fields: {', '.join(sorted(item_unknown))}."
                )

            item_id = raw_item.get("invoice_item_id")
            if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id < 1 or item_id > MAX_INT32:
                raise ReturnValidationError("Each return item invoice_item_id must be a positive integer.")
            if item_id in seen_ids:
                raise ReturnValidationError("Duplicate invoice_item_id values are not permitted in the same return.")
            seen_ids.add(item_id)

            qty = raw_item.get("quantity")
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > MAX_INT32:
                raise ReturnValidationError("Each return item quantity must be a positive integer.")
            validated_items.append((item_id, qty))

    return {
        "items": validated_items,
        "restock": restock,
        "notes": notes,
    }


def create_invoice_return(
    *,
    shop_id: int,
    invoice_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically process a partial or full invoice return, restock if requested, adjust balance, and log AuditLog."""
    parsed = _validate_create_return_payload(payload)
    restock: bool = parsed["restock"]
    notes: str | None = parsed["notes"]
    requested_items: list[tuple[int, int]] | None = parsed["items"]

    for attempt in range(3):
        now = utc_now()
        try:
            # 1. Resolve customer_id (if any) and lock Customer FIRST to match create_invoice / record_customer_payment
            inv_customer_id = db.session.execute(
                select(Invoice.customer_id).where(Invoice.id == invoice_id, Invoice.shop_id == shop_id)
            ).one_or_none()
            if inv_customer_id is None:
                db.session.rollback()
                raise ReturnNotFoundError("Invoice not found.")

            customer = None
            if inv_customer_id[0] is not None:
                customer = db.session.execute(
                    select(Customer)
                    .where(Customer.id == inv_customer_id[0], Customer.shop_id == shop_id)
                    .with_for_update()
                ).scalar_one_or_none()

            # 2. Lock Invoice SECOND
            invoice = db.session.execute(
                select(Invoice)
                .where(Invoice.id == invoice_id, Invoice.shop_id == shop_id)
                .execution_options(populate_existing=True)
                .with_for_update()
            ).scalar_one_or_none()
            if invoice is None:
                db.session.rollback()
                raise ReturnNotFoundError("Invoice not found.")
            if invoice.return_status == "full":
                db.session.rollback()
                raise ReturnConflictError("Invoice has already been fully returned.")

            # Load and lock invoice items and cumulative prior returns within the locked transaction
            # (with_for_update performs a current read in MySQL REPEATABLE READ, preventing stale snapshots)
            invoice_items = (
                db.session.execute(
                    select(InvoiceItem)
                    .where(InvoiceItem.shop_id == shop_id, InvoiceItem.invoice_id == invoice.id)
                    .order_by(InvoiceItem.id.asc())
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            items_by_id = {it.id: it for it in invoice_items}

            prior_return_items = (
                db.session.execute(
                    select(InvoiceReturnItem)
                    .where(
                        InvoiceReturnItem.shop_id == shop_id,
                        InvoiceReturnItem.invoice_id == invoice.id,
                    )
                    .order_by(InvoiceReturnItem.id.asc())
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            already_returned_by_item: dict[int, int] = {}
            for pri in prior_return_items:
                already_returned_by_item[pri.invoice_item_id] = (
                    already_returned_by_item.get(pri.invoice_item_id, 0) + int(pri.quantity)
                )

            prior_returns = (
                db.session.execute(
                    select(InvoiceReturn)
                    .where(
                        InvoiceReturn.shop_id == shop_id,
                        InvoiceReturn.invoice_id == invoice.id,
                    )
                    .order_by(InvoiceReturn.id.asc())
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            already_refunded = sum((Decimal(r.refund_amount) for r in prior_returns), Decimal("0.00"))
            already_bal_adj = sum((Decimal(r.balance_adjusted) for r in prior_returns), Decimal("0.00"))

            if requested_items is None:
                selected_lines: list[tuple[InvoiceItem, int]] = []
                for it in invoice_items:
                    rem = it.quantity - already_returned_by_item.get(it.id, 0)
                    if rem > 0:
                        selected_lines.append((it, rem))
                if not selected_lines:
                    db.session.rollback()
                    raise ReturnConflictError("Invoice has already been fully returned.")
            else:
                selected_lines = []
                for req_item_id, req_qty in requested_items:
                    inv_item = items_by_id.get(req_item_id)
                    if inv_item is None:
                        db.session.rollback()
                        raise ReturnNotFoundError("One or more invoice items were not found.")
                    rem = inv_item.quantity - already_returned_by_item.get(inv_item.id, 0)
                    if req_qty > rem:
                        db.session.rollback()
                        raise ReturnConflictError(
                            f"Cannot return {req_qty} unit(s) of '{inv_item.product_name_snapshot}'; only {rem} remaining."
                        )
                    selected_lines.append((inv_item, req_qty))

            # Determine cumulative returned quantities after this return
            new_returned_by_item = dict(already_returned_by_item)
            for inv_item, qty in selected_lines:
                new_returned_by_item[inv_item.id] = new_returned_by_item.get(inv_item.id, 0) + qty

            is_final_return = all(new_returned_by_item.get(it.id, 0) == it.quantity for it in invoice_items)
            return_type = "full" if (is_final_return and len(prior_returns) == 0) else "partial"

            # 3. Lock Products in ascending ID order when restocking
            products_by_id: dict[int, Product] = {}
            if restock:
                sorted_product_ids = sorted({inv_item.product_id for inv_item, _qty in selected_lines})
                locked_products = (
                    db.session.execute(
                        select(Product)
                        .where(Product.shop_id == shop_id, Product.id.in_(sorted_product_ids))
                        .order_by(Product.id.asc())
                        .with_for_update()
                    )
                    .scalars()
                    .all()
                )
                products_by_id = {p.id: p for p in locked_products}
                if len(products_by_id) != len(sorted_product_ids):
                    db.session.rollback()
                    raise ReturnNotFoundError("One or more products were not found.")
                for inv_item, qty in selected_lines:
                    prod = products_by_id[inv_item.product_id]
                    if prod.stock + qty > MAX_INT32:
                        db.session.rollback()
                        raise ReturnValidationError("Resulting product stock exceeds maximum allowed integer.")

            # Calculate proportional refunds with exact final reconciliation
            inv_subtotal = Decimal(invoice.subtotal)
            inv_total = Decimal(invoice.total_amount)
            remaining_refundable = max(Decimal("0.00"), (inv_total - already_refunded).quantize(Decimal("0.01")))

            line_refunds: list[tuple[InvoiceItem, int, Decimal]] = []
            running_refund = Decimal("0.00")
            if inv_subtotal == Decimal("0.00"):
                for inv_item, qty in selected_lines:
                    line_refunds.append((inv_item, qty, Decimal("0.00")))
            else:
                last_idx = len(selected_lines) - 1
                for idx, (inv_item, qty) in enumerate(selected_lines):
                    if is_final_return and idx == last_idx:
                        item_refund = max(
                            Decimal("0.00"),
                            (remaining_refundable - running_refund).quantize(Decimal("0.01")),
                        )
                    else:
                        raw_share = (
                            (Decimal(inv_item.line_total) / inv_subtotal)
                            * inv_total
                            * (Decimal(qty) / Decimal(inv_item.quantity))
                        )
                        item_refund = raw_share.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        max_allowed_here = max(
                            Decimal("0.00"),
                            (remaining_refundable - running_refund).quantize(Decimal("0.01")),
                        )
                        if item_refund > max_allowed_here:
                            item_refund = max_allowed_here
                    if item_refund > MAX_MONEY:
                        db.session.rollback()
                        raise ReturnValidationError("Return item refund exceeds maximum allowed amount.")
                    running_refund = (running_refund + item_refund).quantize(Decimal("0.01"))
                    line_refunds.append((inv_item, qty, item_refund))

            total_refund = running_refund.quantize(Decimal("0.01"))
            if total_refund > MAX_MONEY:
                db.session.rollback()
                raise ReturnValidationError("Total return refund exceeds maximum allowed amount.")

            # Customer balance adjustment
            unpaid_remaining = max(
                Decimal("0.00"),
                (inv_total - Decimal(invoice.paid_amount) - already_bal_adj).quantize(Decimal("0.01")),
            )
            if customer is not None:
                balance_adjusted = min(
                    Decimal(customer.balance),
                    total_refund,
                    unpaid_remaining,
                ).quantize(Decimal("0.01"))
                customer.balance = max(
                    Decimal("0.00"),
                    (Decimal(customer.balance) - balance_adjusted).quantize(Decimal("0.01")),
                )
            else:
                balance_adjusted = Decimal("0.00")

            # Create InvoiceReturn and flush for ID
            inv_return = InvoiceReturn(
                shop_id=shop_id,
                invoice_id=invoice.id,
                return_type=return_type,
                processed_by_user_id=actor_user_id,
                refund_amount=total_refund,
                balance_adjusted=balance_adjusted,
                returned_at=now,
                notes=notes,
            )
            db.session.add(inv_return)
            db.session.flush()

            for inv_item, qty, item_refund in line_refunds:
                db.session.add(
                    InvoiceReturnItem(
                        shop_id=shop_id,
                        invoice_id=invoice.id,
                        return_id=inv_return.id,
                        invoice_item_id=inv_item.id,
                        product_id=inv_item.product_id,
                        quantity=qty,
                        refund_amount=item_refund,
                    )
                )
                if restock:
                    prod = products_by_id[inv_item.product_id]
                    prod.stock += qty
                    db.session.add(
                        StockMovement(
                            shop_id=shop_id,
                            movement_code=f"MOV-{uuid.uuid4().hex[:12].upper()}",
                            product_id=prod.id,
                            product_name_snapshot=inv_item.product_name_snapshot,
                            quantity=qty,
                            movement_kind="return",
                            reason=f"Returned invoice #{invoice.invoice_number}",
                            reference_type="invoice_return",
                            reference_id=inv_return.id,
                            user_id=actor_user_id,
                            actor_role=actor_role,
                            occurred_at=now,
                        )
                    )

            invoice.return_status = "full" if is_final_return else "partial"

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="invoice_returned",
                    entity_type="invoice_return",
                    entity_id=inv_return.id,
                    entity_label=invoice.invoice_number,
                    summary=f"Processed {return_type} return for {invoice.invoice_number}",
                    details_json={
                        "invoice_id": invoice.id,
                        "invoice_number": invoice.invoice_number,
                        "return_type": return_type,
                        "invoice_return_status": invoice.return_status,
                        "restock": restock,
                        "refund_amount": f"{total_refund:.2f}",
                        "balance_adjusted": f"{balance_adjusted:.2f}",
                        "item_count": len(line_refunds),
                    },
                    user_id=actor_user_id,
                    actor_role=actor_role,
                    occurred_at=now,
                )
            )
            db.session.commit()

            # Reload with relationships for clean serialization
            saved_return = db.session.execute(
                select(InvoiceReturn)
                .options(selectinload(InvoiceReturn.items), joinedload(InvoiceReturn.invoice))
                .where(InvoiceReturn.id == inv_return.id, InvoiceReturn.shop_id == shop_id)
            ).scalar_one()
            saved_invoice = db.session.execute(
                select(Invoice)
                .options(selectinload(Invoice.items))
                .where(Invoice.id == invoice.id, Invoice.shop_id == shop_id)
            ).scalar_one()
            return {
                "return": serialize_return(saved_return),
                "invoice": serialize_invoice(saved_invoice, include_cost=(actor_role != "Billing Staff")),
            }
        except (ReturnValidationError, ReturnNotFoundError, ReturnConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            raise ReturnConflictError("Return could not be processed due to a conflict.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ReturnConflictError("Unable to process return due to concurrent update.")
