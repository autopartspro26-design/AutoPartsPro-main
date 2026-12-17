from datetime import datetime, time, timedelta
from decimal import Decimal
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.extensions import db
from app.models import AuditLog, Product, Purchase, PurchaseItem, StockMovement, Supplier
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO
from app.services.catalogue_service import MAX_INT32, MAX_MONEY, _escape_like
from app.models.base import utc_now

ALLOWED_PURCHASE_FIELDS = {"supplier_id", "items"}
ALLOWED_PURCHASE_ITEM_FIELDS = {"product_id", "quantity"}
PROTECTED_PURCHASE_FIELDS = {
    "id",
    "shop_id",
    "user_id",
    "created_by_user_id",
    "purchase_number",
    "supplier_name",
    "total_amount",
    "unit_cost",
    "cost_price",
    "line_total",
    "created_at",
    "updated_at",
}


class PurchaseValidationError(ValueError):
    """Raised when purchase input fails validation or numeric bounds."""


class PurchaseNotFoundError(LookupError):
    """Raised when a purchase, supplier, or product does not exist in the authenticated shop."""


class PurchaseConflictError(ValueError):
    """Raised when a purchase references an inactive supplier/product or hits a concurrency conflict."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _validate_pagination(page: int, per_page: int) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise PurchaseValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise PurchaseValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    return page, per_page


def _parse_iso_date(value: str, *, field: str, end_of_day: bool) -> datetime | None:
    clean = value.strip()
    if not clean:
        return None
    try:
        parsed = datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError as exc:
        raise PurchaseValidationError(f"Query parameter '{field}' must be in YYYY-MM-DD format.") from exc
    base = datetime.combine(parsed, time.min)
    return base + timedelta(days=1) if end_of_day else base


def serialize_purchase_item(item: PurchaseItem) -> dict:
    return {
        "id": item.id,
        "shop_id": item.shop_id,
        "purchase_id": item.purchase_id,
        "product_id": item.product_id,
        "product_name": item.product_name_snapshot,
        "unit_cost": f"{Decimal(item.unit_cost):.2f}",
        "quantity": item.quantity,
        "line_total": f"{Decimal(item.line_total):.2f}",
    }


def serialize_purchase(purchase: Purchase) -> dict:
    return {
        "id": purchase.id,
        "shop_id": purchase.shop_id,
        "purchase_number": purchase.purchase_number,
        "supplier_id": purchase.supplier_id,
        "supplier_name": purchase.supplier_name,
        "purchased_at": purchase.purchased_at.isoformat() if purchase.purchased_at else None,
        "total_amount": f"{Decimal(purchase.total_amount):.2f}",
        "created_by_user_id": purchase.created_by_user_id,
        "created_at": purchase.created_at.isoformat() if purchase.created_at else None,
        "items": [serialize_purchase_item(item) for item in purchase.items],
    }


def list_purchases(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    supplier_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
    q: str = "",
) -> dict:
    """List shop-scoped purchases with pagination, supplier/date filters, and search."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    if supplier_id is not None and (isinstance(supplier_id, bool) or not isinstance(supplier_id, int) or supplier_id < 1):
        raise PurchaseValidationError("Query parameter 'supplier_id' must be a positive integer.")
    if not isinstance(q, str):
        raise PurchaseValidationError("Query parameter 'q' must be a string.")

    start_dt = _parse_iso_date(date_from, field="date_from", end_of_day=False)
    end_dt = _parse_iso_date(date_to, field="date_to", end_of_day=True)
    if start_dt and end_dt and start_dt >= end_dt:
        raise PurchaseValidationError("'date_from' cannot be after 'date_to'.")

    stmt = select(Purchase).where(Purchase.shop_id == shop_id)
    if supplier_id is not None:
        stmt = stmt.where(Purchase.supplier_id == supplier_id)
    if start_dt is not None:
        stmt = stmt.where(Purchase.purchased_at >= start_dt)
    if end_dt is not None:
        stmt = stmt.where(Purchase.purchased_at < end_dt)

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                Purchase.purchase_number.ilike(pattern, escape="\\"),
                Purchase.supplier_name.ilike(pattern, escape="\\"),
                Purchase.items.any(PurchaseItem.product_name_snapshot.ilike(pattern, escape="\\")),
            )
        )

    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.session.execute(
            stmt.order_by(Purchase.purchased_at.desc(), Purchase.id.desc())
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )
    pages = (total + safe_per_page - 1) // safe_per_page if total > 0 else 0
    return {
        "items": [serialize_purchase(p) for p in rows],
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
    }


def get_purchase(*, shop_id: int, purchase_id: int) -> dict:
    """Retrieve a single shop-scoped purchase with all items."""
    purchase = db.session.execute(
        select(Purchase).where(Purchase.id == purchase_id, Purchase.shop_id == shop_id)
    ).scalar_one_or_none()
    if purchase is None:
        raise PurchaseNotFoundError("Purchase not found.")
    return serialize_purchase(purchase)


def _validate_purchase_payload(payload: dict) -> tuple[int, list[tuple[int, int]]]:
    if not isinstance(payload, dict) or not payload:
        raise PurchaseValidationError("Request body must be a non-empty JSON object.")
    if any(field in payload for field in PROTECTED_PURCHASE_FIELDS):
        raise PurchaseValidationError("Protected purchase fields cannot be supplied.")
    unknown = set(payload.keys()) - ALLOWED_PURCHASE_FIELDS
    if unknown:
        raise PurchaseValidationError(f"Unsupported purchase fields: {', '.join(sorted(unknown))}.")

    supplier_id = payload.get("supplier_id")
    if isinstance(supplier_id, bool) or not isinstance(supplier_id, int) or supplier_id < 1 or supplier_id > MAX_INT32:
        raise PurchaseValidationError("supplier_id must be a positive integer.")

    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise PurchaseValidationError("items must be a non-empty array.")

    seen_products: set[int] = set()
    validated_items: list[tuple[int, int]] = []
    for raw_item in raw_items:
        if not isinstance(raw_item, dict):
            raise PurchaseValidationError("Each purchase item must be a JSON object.")
        if any(field in raw_item for field in PROTECTED_PURCHASE_FIELDS):
            raise PurchaseValidationError("Protected purchase item fields cannot be supplied.")
        item_unknown = set(raw_item.keys()) - ALLOWED_PURCHASE_ITEM_FIELDS
        if item_unknown:
            raise PurchaseValidationError(
                f"Unsupported purchase item fields: {', '.join(sorted(item_unknown))}."
            )

        product_id = raw_item.get("product_id")
        if (
            isinstance(product_id, bool)
            or not isinstance(product_id, int)
            or product_id < 1
            or product_id > MAX_INT32
        ):
            raise PurchaseValidationError("Each item product_id must be a positive integer.")
        if product_id in seen_products:
            raise PurchaseValidationError("Duplicate product_id values are not permitted in the same purchase.")
        seen_products.add(product_id)

        qty = raw_item.get("quantity")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > MAX_INT32:
            raise PurchaseValidationError("Each item quantity must be a positive integer.")

        validated_items.append((product_id, qty))

    return supplier_id, validated_items


def create_purchase(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically record a purchase, update stock & supplier balance, and write StockMovements + AuditLog."""
    supplier_id, validated_items = _validate_purchase_payload(payload)
    sorted_product_ids = sorted(pid for pid, _qty in validated_items)

    for attempt in range(3):
        now = utc_now()
        try:
            supplier = db.session.execute(
                select(Supplier)
                .where(Supplier.id == supplier_id, Supplier.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if supplier is None:
                db.session.rollback()
                raise PurchaseNotFoundError("Supplier not found.")
            if not supplier.is_active:
                db.session.rollback()
                raise PurchaseConflictError("Cannot create purchase for an inactive supplier.")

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
                raise PurchaseNotFoundError("One or more products were not found.")

            computed_lines: list[tuple[Product, int, Decimal, Decimal]] = []
            total_amount = Decimal("0.00")
            for pid, qty in validated_items:
                product = products_by_id[pid]
                if not product.is_active:
                    db.session.rollback()
                    raise PurchaseConflictError("Cannot create purchase for an inactive product.")
                if product.stock + qty > MAX_INT32:
                    db.session.rollback()
                    raise PurchaseValidationError("Resulting product stock exceeds maximum allowed integer.")

                unit_cost = Decimal(product.cost_price).quantize(Decimal("0.01"))
                line_total = (unit_cost * qty).quantize(Decimal("0.01"))
                if line_total > MAX_MONEY:
                    db.session.rollback()
                    raise PurchaseValidationError("Purchase line total exceeds maximum allowed amount.")
                total_amount = (total_amount + line_total).quantize(Decimal("0.01"))
                if total_amount > MAX_MONEY:
                    db.session.rollback()
                    raise PurchaseValidationError("Purchase total exceeds maximum allowed amount.")
                computed_lines.append((product, qty, unit_cost, line_total))

            new_supplier_balance = (Decimal(supplier.balance) + total_amount).quantize(Decimal("0.01"))
            if new_supplier_balance > MAX_MONEY:
                db.session.rollback()
                raise PurchaseValidationError("Resulting supplier balance exceeds maximum allowed amount.")

            purchase_number = f"PUR-{uuid.uuid4().hex[:12].upper()}"
            purchase = Purchase(
                shop_id=shop_id,
                purchase_number=purchase_number,
                supplier_id=supplier.id,
                supplier_name=supplier.name,
                purchased_at=now,
                total_amount=total_amount,
                created_by_user_id=actor_user_id,
            )
            db.session.add(purchase)
            db.session.flush()

            for product, qty, unit_cost, line_total in computed_lines:
                db.session.add(
                    PurchaseItem(
                        shop_id=shop_id,
                        purchase_id=purchase.id,
                        product_id=product.id,
                        product_name_snapshot=product.name,
                        unit_cost=unit_cost,
                        quantity=qty,
                        line_total=line_total,
                    )
                )
                product.stock += qty
                db.session.add(
                    StockMovement(
                        shop_id=shop_id,
                        movement_code=f"MOV-{uuid.uuid4().hex[:12].upper()}",
                        product_id=product.id,
                        product_name_snapshot=product.name,
                        quantity=qty,
                        movement_kind="purchase",
                        reason=f"Purchased from {supplier.name}",
                        reference_type="purchase",
                        reference_id=purchase.id,
                        user_id=actor_user_id,
                        actor_role=actor_role,
                        occurred_at=now,
                    )
                )

            supplier.balance = new_supplier_balance
            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="purchase_created",
                    entity_type="purchase",
                    entity_id=purchase.id,
                    entity_label=purchase.purchase_number,
                    summary=f"Recorded purchase {purchase.purchase_number} from {supplier.name}",
                    details_json={
                        "supplier_id": supplier.id,
                        "supplier_name": supplier.name,
                        "item_count": len(computed_lines),
                        "total_amount": f"{total_amount:.2f}",
                    },
                    user_id=actor_user_id,
                    actor_role=actor_role,
                    occurred_at=now,
                )
            )
            db.session.commit()
            return serialize_purchase(purchase)
        except (PurchaseValidationError, PurchaseNotFoundError, PurchaseConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            raise PurchaseConflictError("Purchase could not be recorded due to a conflict.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise PurchaseConflictError("Unable to record purchase due to concurrent update.")
