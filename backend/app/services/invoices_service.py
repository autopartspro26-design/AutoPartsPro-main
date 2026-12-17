from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import math
import uuid

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (
    AuditLog,
    Customer,
    CustomerPayment,
    CustomerPaymentAllocation,
    Invoice,
    InvoiceItem,
    InvoiceReturn,
    Product,
    Shop,
    StockMovement,
    User,
)
from app.models.base import utc_now
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO
from app.services.catalogue_service import MAX_INT32, MAX_MONEY, _escape_like
from app.services.payments_service import (
    compute_invoice_collectible_balance,
    compute_invoice_payment_status,
    serialize_payment,
)
from app.services.shop_service import get_max_billing_staff_discount_percent

VALID_PAYMENT_STATUSES = {"", "paid", "partial", "unpaid"}
VALID_RETURN_STATUSES = {"", "none", "partial", "full"}
VALID_PAYMENT_METHODS = {"Cash", "UPI", "Card", "Credit"}
ALLOWED_INVOICE_FIELDS = {
    "customer_id",
    "customer_name",
    "customer_phone",
    "discount_percent",
    "payment_method",
    "paid_amount",
    "items",
}
ALLOWED_INVOICE_ITEM_FIELDS = {"product_id", "quantity"}
ALLOWED_COMBINED_CHECKOUT_FIELDS = {
    "customer_id",
    "discount_percent",
    "payment_method",
    "total_tendered",
    "notes",
    "items",
    "old_invoice_allocations",
    "new_invoice_allocated_amount",
}
ALLOWED_OLD_ALLOCATION_FIELDS = {"invoice_id", "allocated_amount"}
VALID_COMBINED_PAYMENT_METHODS = {"Cash", "UPI", "Card"}
PROTECTED_INVOICE_FIELDS = {
    "id",
    "shop_id",
    "user_id",
    "created_by_user_id",
    "invoice_number",
    "subtotal",
    "discount_amount",
    "tax_amount",
    "total_amount",
    "balance_due",
    "payment_status",
    "return_status",
    "unit_price",
    "cost_price_snapshot",
    "cost_price",
    "line_total",
    "issued_at",
    "created_at",
    "updated_at",
}


class InvoiceValidationError(ValueError):
    """Raised when invoice query parameters or creation input fail validation."""


class InvoicePermissionError(PermissionError):
    """Raised when an actor exceeds role-permitted invoice bounds (e.g. discount cap)."""


class InvoiceNotFoundError(LookupError):
    """Raised when an invoice, customer, or product does not exist in the authenticated shop."""


class InvoiceConflictError(ValueError):
    """Raised when an invoice violates stock availability, active status, or concurrency constraints."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _validate_pagination(page: int, per_page: int) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise InvoiceValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise InvoiceValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    return page, per_page


def _parse_iso_date(value: str, *, field: str, end_of_day: bool) -> datetime | None:
    clean = value.strip()
    if not clean:
        return None
    try:
        parsed = datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError as exc:
        raise InvoiceValidationError(f"Query parameter '{field}' must be in YYYY-MM-DD format.") from exc
    base = datetime.combine(parsed, time.min)
    return base + timedelta(days=1) if end_of_day else base


def _payment_status_for(invoice: Invoice) -> str:
    returns = list(getattr(invoice, "returns", None) or [])
    return compute_invoice_payment_status(invoice, returns)


def serialize_invoice_item(item, *, include_cost: bool = True) -> dict:
    data = {
        "id": item.id,
        "shop_id": item.shop_id,
        "invoice_id": item.invoice_id,
        "product_id": item.product_id,
        "product_name": item.product_name_snapshot,
        "sku": item.sku_snapshot,
        "unit_price": f"{Decimal(item.unit_price):.2f}",
        "quantity": item.quantity,
        "line_total": f"{Decimal(item.line_total):.2f}",
    }
    if include_cost:
        data["cost_price_snapshot"] = (
            f"{Decimal(item.cost_price_snapshot):.2f}"
            if item.cost_price_snapshot is not None
            else None
        )
    return data


def serialize_invoice(invoice: Invoice, *, include_cost: bool = True) -> dict:
    total_amt = Decimal(invoice.total_amount)
    paid_amt = Decimal(invoice.paid_amount)
    returns = list(getattr(invoice, "returns", None) or [])
    balance_due = compute_invoice_collectible_balance(invoice, returns)
    return {
        "id": invoice.id,
        "shop_id": invoice.shop_id,
        "invoice_number": invoice.invoice_number,
        "customer_id": invoice.customer_id,
        "customer_name": invoice.customer_name,
        "customer_phone": invoice.customer_phone,
        "issued_at": invoice.issued_at.isoformat() if invoice.issued_at else None,
        "subtotal": f"{Decimal(invoice.subtotal):.2f}",
        "discount_amount": f"{Decimal(invoice.discount_amount):.2f}",
        "tax_amount": f"{Decimal(invoice.tax_amount):.2f}",
        "total_amount": f"{total_amt:.2f}",
        "paid_amount": f"{paid_amt:.2f}",
        "balance_due": f"{balance_due:.2f}",
        "payment_method": invoice.payment_method,
        "payment_status": compute_invoice_payment_status(invoice, returns),
        "return_status": invoice.return_status,
        "created_by_user_id": invoice.created_by_user_id,
        "created_at": invoice.created_at.isoformat() if invoice.created_at else None,
        "items": [serialize_invoice_item(item, include_cost=include_cost) for item in invoice.items],
    }


def list_invoices(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    customer_id: int | None = None,
    payment_status: str = "",
    return_status: str = "",
    date_from: str = "",
    date_to: str = "",
    q: str = "",
    include_cost: bool = True,
) -> dict:
    """List shop-scoped invoices with pagination, filters, search, and deterministic ordering."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    if customer_id is not None and (isinstance(customer_id, bool) or not isinstance(customer_id, int) or customer_id < 1):
        raise InvoiceValidationError("Query parameter 'customer_id' must be a positive integer.")
    if not isinstance(q, str):
        raise InvoiceValidationError("Query parameter 'q' must be a string.")

    clean_pay = payment_status.strip().lower()
    if clean_pay not in VALID_PAYMENT_STATUSES:
        raise InvoiceValidationError("Query parameter 'payment_status' must be one of: paid, partial, unpaid.")

    clean_ret = return_status.strip().lower()
    if clean_ret not in VALID_RETURN_STATUSES:
        raise InvoiceValidationError("Query parameter 'return_status' must be one of: none, partial, full.")

    start_dt = _parse_iso_date(date_from, field="date_from", end_of_day=False)
    end_dt = _parse_iso_date(date_to, field="date_to", end_of_day=True)
    if start_dt and end_dt and start_dt >= end_dt:
        raise InvoiceValidationError("'date_from' cannot be after 'date_to'.")

    stmt = select(Invoice).where(Invoice.shop_id == shop_id)
    if customer_id is not None:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    if clean_pay:
        returns_agg = (
            select(
                InvoiceReturn.invoice_id.label("invoice_id"),
                func.coalesce(func.sum(InvoiceReturn.refund_amount), Decimal("0.00")).label("total_refunded"),
                func.coalesce(func.sum(InvoiceReturn.balance_adjusted), Decimal("0.00")).label("total_bal_adj"),
            )
            .where(InvoiceReturn.shop_id == shop_id)
            .group_by(InvoiceReturn.invoice_id)
            .subquery()
        )
        stmt = stmt.outerjoin(returns_agg, returns_agg.c.invoice_id == Invoice.id)
        total_refunded = func.coalesce(returns_agg.c.total_refunded, Decimal("0.00"))
        total_bal_adj = func.coalesce(returns_agg.c.total_bal_adj, Decimal("0.00"))
        rem_by_refund = Invoice.total_amount - total_refunded - Invoice.paid_amount
        rem_by_adj = Invoice.total_amount - Invoice.paid_amount - total_bal_adj
        is_settled_expr = or_(
            Invoice.return_status == "full",
            rem_by_refund <= Decimal("0.00"),
            rem_by_adj <= Decimal("0.00"),
        )
        has_collectible_expr = and_(
            Invoice.return_status != "full",
            rem_by_refund > Decimal("0.00"),
            rem_by_adj > Decimal("0.00"),
        )
        if clean_pay == "paid":
            stmt = stmt.where(is_settled_expr)
        elif clean_pay == "partial":
            stmt = stmt.where(has_collectible_expr, Invoice.paid_amount > Decimal("0.00"))
        elif clean_pay == "unpaid":
            stmt = stmt.where(has_collectible_expr, Invoice.paid_amount <= Decimal("0.00"))
    if clean_ret:
        stmt = stmt.where(Invoice.return_status == clean_ret)
    if start_dt is not None:
        stmt = stmt.where(Invoice.issued_at >= start_dt)
    if end_dt is not None:
        stmt = stmt.where(Invoice.issued_at < end_dt)

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                Invoice.invoice_number.ilike(pattern, escape="\\"),
                Invoice.customer_name.ilike(pattern, escape="\\"),
                Invoice.customer_phone.ilike(pattern, escape="\\"),
            )
        )

    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.session.execute(
            stmt.options(selectinload(Invoice.items))
            .order_by(Invoice.issued_at.desc(), Invoice.id.desc())
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )
    pages = (total + safe_per_page - 1) // safe_per_page if total > 0 else 0
    return {
        "items": [serialize_invoice(inv, include_cost=include_cost) for inv in rows],
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
    }


def get_invoice(*, shop_id: int, invoice_id: int, include_cost: bool = True) -> dict:
    """Retrieve a single shop-scoped invoice with all historical item snapshots."""
    invoice = db.session.execute(
        select(Invoice)
        .options(selectinload(Invoice.items))
        .where(Invoice.id == invoice_id, Invoice.shop_id == shop_id)
    ).scalar_one_or_none()
    if invoice is None:
        raise InvoiceNotFoundError("Invoice not found.")
    return serialize_invoice(invoice, include_cost=include_cost)


def _parse_money_non_neg(value: object, *, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise InvoiceValidationError(f"{field} must be a non-negative decimal.")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise InvoiceValidationError(f"{field} must be a finite decimal.")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise InvoiceValidationError(f"{field} must be a valid decimal.") from exc
    if not dec.is_finite() or dec < Decimal("0"):
        raise InvoiceValidationError(f"{field} must be a non-negative decimal.")
    if dec > MAX_MONEY:
        raise InvoiceValidationError(f"{field} must not exceed {MAX_MONEY}.")
    quantized = dec.quantize(Decimal("0.01"))
    if dec != quantized and abs(dec - quantized) > Decimal("0"):
        raise InvoiceValidationError(f"{field} must have at most 2 decimal places.")
    return quantized


def _parse_discount_percent(value: object) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, bool):
        raise InvoiceValidationError("discount_percent must be a number between 0 and 100.")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise InvoiceValidationError("discount_percent must be finite.")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise InvoiceValidationError("discount_percent must be a valid number.") from exc
    if not dec.is_finite() or dec < Decimal("0") or dec > Decimal("100"):
        raise InvoiceValidationError("discount_percent must be between 0 and 100.")
    return dec


def _validate_create_invoice_payload(payload: dict) -> dict:
    if not isinstance(payload, dict) or not payload:
        raise InvoiceValidationError("Request body must be a non-empty JSON object.")
    if any(field in payload for field in PROTECTED_INVOICE_FIELDS):
        raise InvoiceValidationError("Protected invoice fields cannot be supplied.")
    unknown = set(payload.keys()) - ALLOWED_INVOICE_FIELDS
    if unknown:
        raise InvoiceValidationError(f"Unsupported invoice fields: {', '.join(sorted(unknown))}.")

    customer_id = payload.get("customer_id")
    if customer_id is not None:
        if isinstance(customer_id, bool) or not isinstance(customer_id, int) or customer_id < 1 or customer_id > MAX_INT32:
            raise InvoiceValidationError("customer_id must be a positive integer or null.")

    raw_name = payload.get("customer_name")
    if raw_name is None:
        walkin_name = "Walk-in Customer"
    elif not isinstance(raw_name, str):
        raise InvoiceValidationError("customer_name must be a string.")
    else:
        cleaned_name = raw_name.strip()
        if len(cleaned_name) > 150:
            raise InvoiceValidationError("customer_name must not exceed 150 characters.")
        walkin_name = cleaned_name or "Walk-in Customer"

    raw_phone = payload.get("customer_phone")
    if raw_phone is None:
        walkin_phone = ""
    elif not isinstance(raw_phone, str):
        raise InvoiceValidationError("customer_phone must be a string.")
    else:
        walkin_phone = raw_phone.strip()
        if len(walkin_phone) > 30:
            raise InvoiceValidationError("customer_phone must not exceed 30 characters.")

    discount_percent = _parse_discount_percent(payload.get("discount_percent"))

    payment_method = payload.get("payment_method")
    if not isinstance(payment_method, str) or payment_method.strip() not in VALID_PAYMENT_METHODS:
        raise InvoiceValidationError("payment_method must be one of: Cash, UPI, Card, Credit.")
    clean_method = payment_method.strip()

    raw_paid = payload.get("paid_amount")
    if clean_method == "Credit":
        if raw_paid is not None:
            paid_dec = _parse_money_non_neg(raw_paid, field="paid_amount")
            if paid_dec != Decimal("0.00"):
                raise InvoiceValidationError("Credit invoices must have paid_amount equal to 0.00.")
        parsed_paid: Decimal | None = Decimal("0.00")
    else:
        parsed_paid = _parse_money_non_neg(raw_paid, field="paid_amount") if raw_paid is not None else None

    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise InvoiceValidationError("items must be a non-empty array.")

    seen_products: set[int] = set()
    validated_items: list[tuple[int, int]] = []
    for raw_item in raw_items:
        if not isinstance(raw_item, dict):
            raise InvoiceValidationError("Each invoice item must be a JSON object.")
        if any(field in raw_item for field in PROTECTED_INVOICE_FIELDS):
            raise InvoiceValidationError("Protected invoice item fields cannot be supplied.")
        item_unknown = set(raw_item.keys()) - ALLOWED_INVOICE_ITEM_FIELDS
        if item_unknown:
            raise InvoiceValidationError(
                f"Unsupported invoice item fields: {', '.join(sorted(item_unknown))}."
            )

        product_id = raw_item.get("product_id")
        if (
            isinstance(product_id, bool)
            or not isinstance(product_id, int)
            or product_id < 1
            or product_id > MAX_INT32
        ):
            raise InvoiceValidationError("Each item product_id must be a positive integer.")
        if product_id in seen_products:
            raise InvoiceValidationError("Duplicate product_id values are not permitted in the same invoice.")
        seen_products.add(product_id)

        qty = raw_item.get("quantity")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > MAX_INT32:
            raise InvoiceValidationError("Each item quantity must be a positive integer.")
        validated_items.append((product_id, qty))

    return {
        "customer_id": customer_id,
        "walkin_name": walkin_name,
        "walkin_phone": walkin_phone,
        "discount_percent": discount_percent,
        "payment_method": clean_method,
        "paid_amount": parsed_paid,
        "items": validated_items,
    }


def create_invoice(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically create an invoice, deduct stock, write StockMovements, update customer balance, and log AuditLog."""
    parsed = _validate_create_invoice_payload(payload)
    customer_id = parsed["customer_id"]
    validated_items = parsed["items"]
    sorted_product_ids = sorted(pid for pid, _qty in validated_items)

    for attempt in range(3):
        now = utc_now()
        try:
            if actor_role == "Billing Staff":
                shop = db.session.execute(
                    select(Shop).where(Shop.id == shop_id)
                ).scalar_one_or_none()
                max_allowed = get_max_billing_staff_discount_percent(shop)
                if parsed["discount_percent"] > max_allowed:
                    db.session.rollback()
                    formatted_max = f"{max_allowed:.2f}".rstrip("0").rstrip(".")
                    raise InvoicePermissionError(
                        f"Role '{actor_role}' cannot apply discounts above {formatted_max}%."
                    )

            customer = None
            if customer_id is not None:
                customer = db.session.execute(
                    select(Customer)
                    .where(Customer.id == customer_id, Customer.shop_id == shop_id)
                    .with_for_update()
                ).scalar_one_or_none()
                if customer is None:
                    db.session.rollback()
                    raise InvoiceNotFoundError("Customer not found.")
                if not customer.is_active:
                    db.session.rollback()
                    raise InvoiceConflictError("Cannot create invoice for an inactive customer.")
                snapshot_name = customer.name
                snapshot_phone = customer.phone
            else:
                snapshot_name = parsed["walkin_name"]
                snapshot_phone = parsed["walkin_phone"]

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
                raise InvoiceNotFoundError("One or more products were not found.")

            computed_lines: list[tuple[Product, int, Decimal, Decimal, Decimal]] = []
            subtotal = Decimal("0.00")
            for pid, qty in validated_items:
                product = products_by_id[pid]
                if not product.is_active:
                    db.session.rollback()
                    raise InvoiceConflictError("Cannot create invoice for an inactive product.")
                if product.stock < qty:
                    db.session.rollback()
                    raise InvoiceConflictError(f"Insufficient stock for '{product.name}'.")

                unit_price = Decimal(product.selling_price).quantize(Decimal("0.01"))
                cost_snapshot = Decimal(product.cost_price).quantize(Decimal("0.01"))
                line_total = (unit_price * qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if line_total > MAX_MONEY:
                    db.session.rollback()
                    raise InvoiceValidationError("Invoice line total exceeds maximum allowed amount.")
                subtotal = (subtotal + line_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if subtotal > MAX_MONEY:
                    db.session.rollback()
                    raise InvoiceValidationError("Invoice subtotal exceeds maximum allowed amount.")
                computed_lines.append((product, qty, unit_price, cost_snapshot, line_total))

            discount_amount = (
                subtotal * parsed["discount_percent"] / Decimal("100")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            net_after_discount = subtotal - discount_amount
            tax_amount = (
                (net_after_discount * Decimal("0.18"))
                .quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                .quantize(Decimal("0.01"))
            )
            total_amount = (net_after_discount + tax_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if total_amount > MAX_MONEY:
                db.session.rollback()
                raise InvoiceValidationError("Invoice total exceeds maximum allowed amount.")

            paid_amount = parsed["paid_amount"]
            if paid_amount is None:
                paid_amount = total_amount
            elif paid_amount > total_amount:
                db.session.rollback()
                raise InvoiceValidationError("paid_amount cannot exceed invoice total_amount.")

            balance_due = (total_amount - paid_amount).quantize(Decimal("0.01"))
            if customer is not None and balance_due > Decimal("0.00"):
                new_balance = (Decimal(customer.balance) + balance_due).quantize(Decimal("0.01"))
                if new_balance > MAX_MONEY:
                    db.session.rollback()
                    raise InvoiceValidationError("Resulting customer balance exceeds maximum allowed amount.")
                customer.balance = new_balance

            invoice_number = f"INV-{uuid.uuid4().hex[:12].upper()}"
            invoice = Invoice(
                shop_id=shop_id,
                invoice_number=invoice_number,
                customer_id=customer.id if customer is not None else None,
                customer_name=snapshot_name,
                customer_phone=snapshot_phone,
                issued_at=now,
                subtotal=subtotal,
                discount_amount=discount_amount,
                tax_amount=tax_amount,
                total_amount=total_amount,
                paid_amount=paid_amount,
                payment_method=parsed["payment_method"],
                return_status="none",
                created_by_user_id=actor_user_id,
            )
            db.session.add(invoice)
            db.session.flush()

            if paid_amount > Decimal("0.00"):
                init_payment = CustomerPayment(
                    shop_id=shop_id,
                    payment_number=f"PAY-{uuid.uuid4().hex[:12].upper()}",
                    customer_id=customer.id if customer is not None else None,
                    amount=paid_amount,
                    payment_method=parsed["payment_method"],
                    paid_at=now,
                    notes=f"Initial payment for {invoice_number}",
                    created_by_user_id=actor_user_id,
                )
                db.session.add(init_payment)
                db.session.flush()
                db.session.add(
                    CustomerPaymentAllocation(
                        shop_id=shop_id,
                        payment_id=init_payment.id,
                        invoice_id=invoice.id,
                        allocated_amount=paid_amount,
                    )
                )

            for product, qty, unit_price, cost_snapshot, line_total in computed_lines:
                db.session.add(
                    InvoiceItem(
                        shop_id=shop_id,
                        invoice_id=invoice.id,
                        product_id=product.id,
                        product_name_snapshot=product.name,
                        sku_snapshot=product.sku,
                        unit_price=unit_price,
                        cost_price_snapshot=cost_snapshot,
                        quantity=qty,
                        line_total=line_total,
                    )
                )
                product.stock -= qty
                db.session.add(
                    StockMovement(
                        shop_id=shop_id,
                        movement_code=f"MOV-{uuid.uuid4().hex[:12].upper()}",
                        product_id=product.id,
                        product_name_snapshot=product.name,
                        quantity=-qty,
                        movement_kind="sale",
                        reason=f"Sold on {invoice_number}",
                        reference_type="invoice",
                        reference_id=invoice.id,
                        user_id=actor_user_id,
                        actor_role=actor_role,
                        occurred_at=now,
                    )
                )

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="invoice_created",
                    entity_type="invoice",
                    entity_id=invoice.id,
                    entity_label=invoice_number,
                    summary=f"Created invoice {invoice_number} for {snapshot_name}",
                    details_json={
                        "customer_id": customer.id if customer is not None else None,
                        "customer_name": snapshot_name,
                        "payment_method": parsed["payment_method"],
                        "total_amount": f"{total_amount:.2f}",
                        "paid_amount": f"{paid_amount:.2f}",
                        "item_count": len(computed_lines),
                    },
                    user_id=actor_user_id,
                    actor_role=actor_role,
                    occurred_at=now,
                )
            )
            db.session.commit()
            return serialize_invoice(invoice, include_cost=(actor_role != "Billing Staff"))
        except (InvoiceValidationError, InvoicePermissionError, InvoiceNotFoundError, InvoiceConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            raise InvoiceConflictError("Invoice could not be created due to a conflict.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise InvoiceConflictError("Unable to create invoice due to concurrent update.")


def _validate_combined_checkout_payload(payload: dict, *, idempotency_key: str | None) -> dict:
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise InvoiceValidationError("Idempotency-Key header is required for combined checkout.")
    clean_idem = idempotency_key.strip()
    if len(clean_idem) > 128:
        raise InvoiceValidationError("Idempotency-Key must not exceed 128 characters.")

    if not isinstance(payload, dict) or not payload:
        raise InvoiceValidationError("Request body must be a non-empty JSON object.")
    if any(field in payload for field in PROTECTED_INVOICE_FIELDS):
        raise InvoiceValidationError("Protected invoice fields cannot be supplied.")
    unknown = set(payload.keys()) - ALLOWED_COMBINED_CHECKOUT_FIELDS
    if unknown:
        raise InvoiceValidationError(f"Unsupported combined checkout fields: {', '.join(sorted(unknown))}.")

    customer_id = payload.get("customer_id")
    if (
        isinstance(customer_id, bool)
        or not isinstance(customer_id, int)
        or customer_id < 1
        or customer_id > MAX_INT32
    ):
        raise InvoiceValidationError("customer_id must be a positive integer for combined checkout.")

    method = payload.get("payment_method")
    if not isinstance(method, str) or method.strip() not in VALID_COMBINED_PAYMENT_METHODS:
        raise InvoiceValidationError("payment_method must be one of: Cash, UPI, Card.")
    clean_method = method.strip()

    discount_percent = _parse_discount_percent(payload.get("discount_percent", 0))

    total_tendered = _parse_money_non_neg(payload.get("total_tendered"), field="total_tendered")
    if total_tendered <= Decimal("0.00"):
        raise InvoiceValidationError("total_tendered must be greater than zero.")

    raw_notes = payload.get("notes")
    if raw_notes is None:
        clean_notes = None
    elif not isinstance(raw_notes, str):
        raise InvoiceValidationError("notes must be a string or null.")
    else:
        clean_notes = raw_notes.strip() or None
        if clean_notes is not None and len(clean_notes) > 255:
            raise InvoiceValidationError("notes must not exceed 255 characters.")

    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise InvoiceValidationError("items must be a non-empty list.")
    seen_products: set[int] = set()
    validated_items: list[tuple[int, int]] = []
    for raw_item in raw_items:
        if not isinstance(raw_item, dict):
            raise InvoiceValidationError("Each invoice item must be a JSON object.")
        if any(field in raw_item for field in PROTECTED_INVOICE_FIELDS):
            raise InvoiceValidationError("Protected invoice item fields cannot be supplied.")
        item_unknown = set(raw_item.keys()) - ALLOWED_INVOICE_ITEM_FIELDS
        if item_unknown:
            raise InvoiceValidationError(
                f"Unsupported invoice item fields: {', '.join(sorted(item_unknown))}."
            )
        pid = raw_item.get("product_id")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid < 1 or pid > MAX_INT32:
            raise InvoiceValidationError("Each item product_id must be a positive integer.")
        if pid in seen_products:
            raise InvoiceValidationError("Duplicate product_id values are not permitted in the same invoice.")
        seen_products.add(pid)
        qty = raw_item.get("quantity")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > MAX_INT32:
            raise InvoiceValidationError("Each item quantity must be a positive integer.")
        validated_items.append((pid, qty))

    raw_old_allocs = payload.get("old_invoice_allocations")
    if not isinstance(raw_old_allocs, list):
        raise InvoiceValidationError("old_invoice_allocations must be a list.")
    seen_invoices: set[int] = set()
    old_allocations: list[tuple[int, Decimal]] = []
    old_alloc_sum = Decimal("0.00")
    for idx, entry in enumerate(raw_old_allocs):
        if not isinstance(entry, dict):
            raise InvoiceValidationError(f"old_invoice_allocations[{idx}] must be an object.")
        unknown_alloc = set(entry.keys()) - ALLOWED_OLD_ALLOCATION_FIELDS
        if unknown_alloc:
            raise InvoiceValidationError(
                f"Unsupported allocation fields: {', '.join(sorted(unknown_alloc))}."
            )
        inv_id = entry.get("invoice_id")
        if isinstance(inv_id, bool) or not isinstance(inv_id, int) or inv_id < 1 or inv_id > MAX_INT32:
            raise InvoiceValidationError(f"old_invoice_allocations[{idx}].invoice_id must be a positive integer.")
        if inv_id in seen_invoices:
            raise InvoiceValidationError("Duplicate invoice_id values are not permitted in old_invoice_allocations.")
        seen_invoices.add(inv_id)
        alloc_amt = _parse_money_non_neg(
            entry.get("allocated_amount"), field=f"old_invoice_allocations[{idx}].allocated_amount"
        )
        if alloc_amt <= Decimal("0.00"):
            raise InvoiceValidationError(
                f"old_invoice_allocations[{idx}].allocated_amount must be greater than zero."
            )
        old_alloc_sum = (old_alloc_sum + alloc_amt).quantize(Decimal("0.01"))
        old_allocations.append((inv_id, alloc_amt))

    new_inv_alloc = _parse_money_non_neg(
        payload.get("new_invoice_allocated_amount"), field="new_invoice_allocated_amount"
    )

    if (old_alloc_sum + new_inv_alloc).quantize(Decimal("0.01")) != total_tendered:
        raise InvoiceValidationError(
            "Sum of old_invoice_allocations and new_invoice_allocated_amount must exactly equal total_tendered."
        )

    return {
        "idempotency_key": clean_idem,
        "customer_id": customer_id,
        "discount_percent": discount_percent,
        "payment_method": clean_method,
        "total_tendered": total_tendered,
        "notes": clean_notes,
        "items": validated_items,
        "old_allocations": old_allocations,
        "new_invoice_allocated_amount": new_inv_alloc,
    }


def _resolve_existing_combined_checkout(
    *,
    shop_id: int,
    fixed_invoice_number: str,
    fixed_payment_number: str,
    parsed: dict,
    include_cost: bool,
) -> dict | None:
    existing_inv = db.session.execute(
        select(Invoice)
        .options(selectinload(Invoice.items), selectinload(Invoice.returns))
        .where(Invoice.shop_id == shop_id, Invoice.invoice_number == fixed_invoice_number)
    ).scalar_one_or_none()
    existing_pay = db.session.execute(
        select(CustomerPayment)
        .options(selectinload(CustomerPayment.allocations).selectinload(CustomerPaymentAllocation.invoice))
        .where(CustomerPayment.shop_id == shop_id, CustomerPayment.payment_number == fixed_payment_number)
    ).scalar_one_or_none()

    if existing_inv is None and existing_pay is None:
        return None
    if existing_inv is None or existing_pay is None:
        raise InvoiceConflictError("Idempotency-Key was already used for a different operation.")

    existing_items = sorted((it.product_id, it.quantity) for it in existing_inv.items)
    requested_items = sorted(parsed["items"])
    existing_old_allocs = sorted(
        (alloc.invoice_id, Decimal(alloc.allocated_amount).quantize(Decimal("0.01")))
        for alloc in existing_pay.allocations
        if alloc.invoice_id != existing_inv.id
    )
    requested_old_allocs = sorted(parsed["old_allocations"])
    expected_discount_amount = (
        Decimal(existing_inv.subtotal) * parsed["discount_percent"] / Decimal("100")
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    same_payload = (
        existing_inv.customer_id == parsed["customer_id"]
        and existing_pay.customer_id == parsed["customer_id"]
        and existing_pay.payment_method == parsed["payment_method"]
        and (existing_pay.notes or None) == parsed["notes"]
        and Decimal(existing_inv.discount_amount).quantize(Decimal("0.01")) == expected_discount_amount
        and Decimal(existing_pay.amount).quantize(Decimal("0.01")) == parsed["total_tendered"]
        and Decimal(existing_inv.paid_amount).quantize(Decimal("0.01")) == parsed["new_invoice_allocated_amount"]
        and existing_items == requested_items
        and existing_old_allocs == requested_old_allocs
    )
    if not same_payload:
        raise InvoiceConflictError("Idempotency-Key was already used for a different checkout payload.")

    customer = db.session.execute(
        select(Customer).where(Customer.id == parsed["customer_id"], Customer.shop_id == shop_id)
    ).scalar_one_or_none()
    creator_name = None
    if existing_pay.created_by_user_id is not None:
        creator_name = db.session.execute(
            select(User.full_name).where(User.id == existing_pay.created_by_user_id)
        ).scalar_one_or_none()

    audit_row = db.session.execute(
        select(AuditLog).where(
            AuditLog.shop_id == shop_id,
            AuditLog.event_type == "customer_payment_recorded",
            AuditLog.entity_type == "customer_payment",
            AuditLog.entity_id == existing_pay.id,
        )
    ).scalar_one_or_none()
    audit_details = audit_row.details_json if audit_row and isinstance(audit_row.details_json, dict) else {}
    snapshot_balance = audit_details.get("post_checkout_customer_balance")
    snapshot_updated_invoices = audit_details.get("post_checkout_updated_invoices")

    if isinstance(snapshot_balance, str) and isinstance(snapshot_updated_invoices, list):
        customer_balance_str = snapshot_balance
        updated_invoices = snapshot_updated_invoices
    else:
        old_inv_ids = [iid for iid, _ in requested_old_allocs]
        updated_invoices = []
        if old_inv_ids:
            old_invs = (
                db.session.execute(
                    select(Invoice)
                    .options(selectinload(Invoice.returns))
                    .where(Invoice.shop_id == shop_id, Invoice.id.in_(old_inv_ids))
                    .order_by(Invoice.id.asc())
                )
                .scalars()
                .all()
            )
            for old_inv in old_invs:
                returns = list(getattr(old_inv, "returns", None) or [])
                updated_invoices.append(
                    {
                        "id": old_inv.id,
                        "invoice_number": old_inv.invoice_number,
                        "paid_amount": f"{Decimal(old_inv.paid_amount):.2f}",
                        "balance_due": f"{compute_invoice_collectible_balance(old_inv, returns):.2f}",
                        "payment_status": compute_invoice_payment_status(old_inv, returns),
                    }
                )
        customer_balance_str = f"{Decimal(customer.balance):.2f}" if customer is not None else "0.00"

    return {
        "invoice": serialize_invoice(existing_inv, include_cost=include_cost),
        "payment": serialize_payment(existing_pay, creator_name=creator_name),
        "customer_balance": customer_balance_str,
        "updated_invoices": updated_invoices,
        "idempotent_replay": True,
    }


def combined_checkout(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    """Atomically create a new invoice, deduct stock, allocate old+new dues, and record ONE CustomerPayment."""
    parsed = _validate_combined_checkout_payload(payload, idempotency_key=idempotency_key)
    customer_id = parsed["customer_id"]
    validated_items = parsed["items"]
    sorted_product_ids = sorted(pid for pid, _qty in validated_items)
    old_allocations = parsed["old_allocations"]
    sorted_old_invoice_ids = sorted(iid for iid, _amt in old_allocations)
    include_cost = actor_role != "Billing Staff"

    digest = hashlib.sha256(
        f"{shop_id}:{customer_id}:{parsed['idempotency_key']}".encode("utf-8")
    ).hexdigest()[:16].upper()
    fixed_invoice_number = f"INV-IDEM-{digest}"
    fixed_payment_number = f"PAY-IDEM-{digest}"

    for attempt in range(3):
        now = utc_now()
        try:
            if actor_role == "Billing Staff":
                shop = db.session.execute(
                    select(Shop).where(Shop.id == shop_id)
                ).scalar_one_or_none()
                max_allowed = get_max_billing_staff_discount_percent(shop)
                if parsed["discount_percent"] > max_allowed:
                    db.session.rollback()
                    formatted_max = f"{max_allowed:.2f}".rstrip("0").rstrip(".")
                    raise InvoicePermissionError(
                        f"Role '{actor_role}' cannot apply discounts above {formatted_max}%."
                    )

            existing_result = _resolve_existing_combined_checkout(
                shop_id=shop_id,
                fixed_invoice_number=fixed_invoice_number,
                fixed_payment_number=fixed_payment_number,
                parsed=parsed,
                include_cost=include_cost,
            )
            if existing_result is not None:
                return existing_result

            # 1. Lock Customer FIRST
            customer = db.session.execute(
                select(Customer)
                .where(Customer.id == customer_id, Customer.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if customer is None:
                db.session.rollback()
                raise InvoiceNotFoundError("Customer not found.")
            if not customer.is_active:
                db.session.rollback()
                raise InvoiceConflictError("Cannot perform combined checkout for an inactive customer.")

            # 2. Lock Product rows in ascending ID order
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
                raise InvoiceNotFoundError("One or more products were not found.")

            # 3. Lock target old Invoice rows in ascending ID order
            old_invoices_by_id: dict[int, Invoice] = {}
            returns_by_old_invoice: dict[int, list[InvoiceReturn]] = {}
            if sorted_old_invoice_ids:
                locked_old_invoices = (
                    db.session.execute(
                        select(Invoice)
                        .where(Invoice.shop_id == shop_id, Invoice.id.in_(sorted_old_invoice_ids))
                        .order_by(Invoice.id.asc())
                        .with_for_update()
                    )
                    .scalars()
                    .all()
                )
                old_invoices_by_id = {inv.id: inv for inv in locked_old_invoices}
                if len(old_invoices_by_id) != len(sorted_old_invoice_ids):
                    db.session.rollback()
                    raise InvoiceNotFoundError("One or more selected old invoices were not found.")

                return_rows = (
                    db.session.execute(
                        select(InvoiceReturn).where(
                            InvoiceReturn.shop_id == shop_id,
                            InvoiceReturn.invoice_id.in_(sorted_old_invoice_ids),
                        )
                    )
                    .scalars()
                    .all()
                )
                returns_by_old_invoice = {iid: [] for iid in sorted_old_invoice_ids}
                for ret in return_rows:
                    returns_by_old_invoice[ret.invoice_id].append(ret)

                for iid, alloc_amt in old_allocations:
                    old_inv = old_invoices_by_id[iid]
                    if old_inv.customer_id != customer.id:
                        db.session.rollback()
                        raise InvoiceValidationError("All allocated old invoices must belong to this customer.")
                    if old_inv.return_status == "full":
                        db.session.rollback()
                        raise InvoiceConflictError(
                            f"Invoice {old_inv.invoice_number} is fully returned and cannot accept payments."
                        )
                    collectible = compute_invoice_collectible_balance(old_inv, returns_by_old_invoice[iid])
                    if alloc_amt > collectible:
                        db.session.rollback()
                        raise InvoiceConflictError(
                            f"Allocated amount ({alloc_amt:.2f}) exceeds remaining collectible balance "
                            f"({collectible:.2f}) for invoice {old_inv.invoice_number}."
                        )

            # 4. Compute new invoice totals using existing Decimal + ROUND_HALF_UP rules
            computed_lines: list[tuple[Product, int, Decimal, Decimal, Decimal]] = []
            subtotal = Decimal("0.00")
            for pid, qty in validated_items:
                product = products_by_id[pid]
                if not product.is_active:
                    db.session.rollback()
                    raise InvoiceConflictError("Cannot create invoice for an inactive product.")
                if product.stock < qty:
                    db.session.rollback()
                    raise InvoiceConflictError(f"Insufficient stock for '{product.name}'.")

                unit_price = Decimal(product.selling_price).quantize(Decimal("0.01"))
                cost_snapshot = Decimal(product.cost_price).quantize(Decimal("0.01"))
                line_total = (unit_price * qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if line_total > MAX_MONEY:
                    db.session.rollback()
                    raise InvoiceValidationError("Invoice line total exceeds maximum allowed amount.")
                subtotal = (subtotal + line_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if subtotal > MAX_MONEY:
                    db.session.rollback()
                    raise InvoiceValidationError("Invoice subtotal exceeds maximum allowed amount.")
                computed_lines.append((product, qty, unit_price, cost_snapshot, line_total))

            discount_amount = (
                subtotal * parsed["discount_percent"] / Decimal("100")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            net_after_discount = subtotal - discount_amount
            tax_amount = (
                (net_after_discount * Decimal("0.18"))
                .quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                .quantize(Decimal("0.01"))
            )
            total_amount = (net_after_discount + tax_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if total_amount > MAX_MONEY:
                db.session.rollback()
                raise InvoiceValidationError("Invoice total exceeds maximum allowed amount.")

            new_inv_alloc = parsed["new_invoice_allocated_amount"]
            if new_inv_alloc > total_amount:
                db.session.rollback()
                raise InvoiceValidationError("new_invoice_allocated_amount cannot exceed new invoice total_amount.")

            total_tendered = parsed["total_tendered"]
            new_customer_balance = (
                Decimal(customer.balance) + total_amount - total_tendered
            ).quantize(Decimal("0.01"))
            if new_customer_balance < Decimal("0.00") or new_customer_balance > MAX_MONEY:
                db.session.rollback()
                raise InvoiceValidationError("Resulting customer balance is out of valid bounds.")

            # 5. Create Invoice + Items + StockMovements + stock deductions
            invoice = Invoice(
                shop_id=shop_id,
                invoice_number=fixed_invoice_number,
                customer_id=customer.id,
                customer_name=customer.name,
                customer_phone=customer.phone,
                issued_at=now,
                subtotal=subtotal,
                discount_amount=discount_amount,
                tax_amount=tax_amount,
                total_amount=total_amount,
                paid_amount=new_inv_alloc,
                payment_method=parsed["payment_method"],
                return_status="none",
                created_by_user_id=actor_user_id,
            )
            db.session.add(invoice)
            db.session.flush()

            for product, qty, unit_price, cost_snapshot, line_total in computed_lines:
                db.session.add(
                    InvoiceItem(
                        shop_id=shop_id,
                        invoice_id=invoice.id,
                        product_id=product.id,
                        product_name_snapshot=product.name,
                        sku_snapshot=product.sku,
                        unit_price=unit_price,
                        cost_price_snapshot=cost_snapshot,
                        quantity=qty,
                        line_total=line_total,
                    )
                )
                product.stock -= qty
                db.session.add(
                    StockMovement(
                        shop_id=shop_id,
                        movement_code=f"MOV-{uuid.uuid4().hex[:12].upper()}",
                        product_id=product.id,
                        product_name_snapshot=product.name,
                        quantity=-qty,
                        movement_kind="sale",
                        reason=f"Sold on {fixed_invoice_number}",
                        reference_type="invoice",
                        reference_id=invoice.id,
                        user_id=actor_user_id,
                        actor_role=actor_role,
                        occurred_at=now,
                    )
                )

            # 6. Create ONE CustomerPayment and its CustomerPaymentAllocation rows
            payment = CustomerPayment(
                shop_id=shop_id,
                payment_number=fixed_payment_number,
                customer_id=customer.id,
                amount=total_tendered,
                payment_method=parsed["payment_method"],
                paid_at=now,
                notes=parsed["notes"],
                created_by_user_id=actor_user_id,
            )
            db.session.add(payment)
            db.session.flush()

            updated_invoices: list[dict] = []
            inv_numbers: dict[int, str] = {invoice.id: fixed_invoice_number}
            for iid, alloc_amt in old_allocations:
                old_inv = old_invoices_by_id[iid]
                inv_numbers[old_inv.id] = old_inv.invoice_number
                db.session.add(
                    CustomerPaymentAllocation(
                        shop_id=shop_id,
                        payment_id=payment.id,
                        invoice_id=old_inv.id,
                        allocated_amount=alloc_amt,
                    )
                )
                old_inv.paid_amount = (Decimal(old_inv.paid_amount) + alloc_amt).quantize(Decimal("0.01"))
                rem_due = compute_invoice_collectible_balance(old_inv, returns_by_old_invoice[iid])
                updated_invoices.append(
                    {
                        "id": old_inv.id,
                        "invoice_number": old_inv.invoice_number,
                        "paid_amount": f"{Decimal(old_inv.paid_amount):.2f}",
                        "balance_due": f"{rem_due:.2f}",
                        "payment_status": compute_invoice_payment_status(old_inv, returns_by_old_invoice[iid]),
                    }
                )

            if new_inv_alloc > Decimal("0.00"):
                db.session.add(
                    CustomerPaymentAllocation(
                        shop_id=shop_id,
                        payment_id=payment.id,
                        invoice_id=invoice.id,
                        allocated_amount=new_inv_alloc,
                    )
                )

            customer.balance = new_customer_balance

            db.session.add_all(
                [
                    AuditLog(
                        shop_id=shop_id,
                        event_type="invoice_created",
                        entity_type="invoice",
                        entity_id=invoice.id,
                        entity_label=fixed_invoice_number,
                        summary=f"Created combined-checkout invoice {fixed_invoice_number} for {customer.name}",
                        details_json={
                            "customer_id": customer.id,
                            "customer_name": customer.name,
                            "payment_method": parsed["payment_method"],
                            "total_amount": f"{total_amount:.2f}",
                            "paid_amount": f"{new_inv_alloc:.2f}",
                            "item_count": len(computed_lines),
                        },
                        user_id=actor_user_id,
                        actor_role=actor_role,
                        occurred_at=now,
                    ),
                    AuditLog(
                        shop_id=shop_id,
                        event_type="customer_payment_recorded",
                        entity_type="customer_payment",
                        entity_id=payment.id,
                        entity_label=fixed_payment_number,
                        summary=f"Recorded {parsed['payment_method']} combined payment of {total_tendered:.2f} for {customer.name}",
                        details_json={
                            "customer_id": customer.id,
                            "amount": f"{total_tendered:.2f}",
                            "payment_method": parsed["payment_method"],
                            "new_invoice_id": invoice.id,
                            "new_invoice_allocated_amount": f"{new_inv_alloc:.2f}",
                            "old_invoice_allocations": [
                                {"invoice_id": iid, "allocated_amount": f"{amt:.2f}"}
                                for iid, amt in old_allocations
                            ],
                            "post_checkout_customer_balance": f"{new_customer_balance:.2f}",
                            "post_checkout_updated_invoices": updated_invoices,
                        },
                        user_id=actor_user_id,
                        actor_role=actor_role,
                        occurred_at=now,
                    ),
                ]
            )

            creator_name = db.session.execute(
                select(User.full_name).where(User.id == actor_user_id)
            ).scalar_one_or_none()

            db.session.commit()
            return {
                "invoice": serialize_invoice(invoice, include_cost=include_cost),
                "payment": serialize_payment(payment, creator_name=creator_name, invoice_numbers=inv_numbers),
                "customer_balance": f"{Decimal(customer.balance):.2f}",
                "updated_invoices": updated_invoices,
                "idempotent_replay": False,
            }
        except (InvoiceValidationError, InvoicePermissionError, InvoiceNotFoundError, InvoiceConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            # Concurrent duplicate submission race: check whether the winner committed an identical payload
            existing_result = _resolve_existing_combined_checkout(
                shop_id=shop_id,
                fixed_invoice_number=fixed_invoice_number,
                fixed_payment_number=fixed_payment_number,
                parsed=parsed,
                include_cost=include_cost,
            )
            if existing_result is not None:
                return existing_result
            if attempt < 2:
                continue
            raise InvoiceConflictError("Combined checkout could not be completed due to a conflict.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise InvoiceConflictError("Unable to complete combined checkout due to concurrent update.")
