from datetime import datetime, time, timedelta
from decimal import Decimal
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import OperationalError

from app.extensions import db
from app.models import AuditLog, Product, StockMovement
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO
from app.services.catalogue_service import MAX_INT32, _escape_like, serialize_product

ALLOWED_ADJUSTMENT_FIELDS = {"product_id", "quantity", "reason", "movement_kind"}
PROTECTED_INVENTORY_FIELDS = {
    "id",
    "shop_id",
    "user_id",
    "actor_role",
    "movement_code",
    "previous_stock",
    "new_stock",
    "stock",
    "occurred_at",
    "created_at",
    "updated_at",
}
VALID_MOVEMENT_KINDS = {
    "purchase",
    "return",
    "restock",
    "sale",
    "adjustment_in",
    "adjustment_out",
    "initial",
}
VALID_STOCK_FILTERS = {"", "all", "in", "low", "out"}


class InventoryValidationError(ValueError):
    """Raised when inventory query or stock adjustment input fails validation."""


class InventoryNotFoundError(LookupError):
    """Raised when a requested product does not exist in the authenticated shop."""


class InventoryConflictError(ValueError):
    """Raised when a stock adjustment violates product active status or non-negative stock."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _validate_pagination(page: int, per_page: int) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise InventoryValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise InventoryValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    return page, per_page


def _parse_iso_date(value: str, *, field: str, end_of_day: bool) -> datetime | None:
    clean = value.strip()
    if not clean:
        return None
    try:
        parsed = datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError as exc:
        raise InventoryValidationError(f"Query parameter '{field}' must be in YYYY-MM-DD format.") from exc
    base = datetime.combine(parsed, time.min)
    return base + timedelta(days=1) if end_of_day else base


def _stock_status_for(product: Product) -> str:
    if product.stock == 0:
        return "out"
    if product.stock <= product.min_stock:
        return "low"
    return "in"


def serialize_inventory_item(product: Product, *, include_cost: bool = True) -> dict:
    data = serialize_product(product, include_cost=include_cost)
    data["stock_status"] = _stock_status_for(product)
    if include_cost:
        data["stock_value"] = f"{(Decimal(product.cost_price) * product.stock):.2f}"
    return data


def serialize_stock_movement(movement: StockMovement) -> dict:
    return {
        "id": movement.id,
        "shop_id": movement.shop_id,
        "movement_code": movement.movement_code,
        "product_id": movement.product_id,
        "product_name": movement.product_name_snapshot,
        "quantity": movement.quantity,
        "movement_kind": movement.movement_kind,
        "reason": movement.reason,
        "reference_type": movement.reference_type,
        "reference_id": movement.reference_id,
        "user_id": movement.user_id,
        "actor_role": movement.actor_role,
        "occurred_at": movement.occurred_at.isoformat() if movement.occurred_at else None,
    }


def list_inventory(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    q: str = "",
    category: str = "",
    stock_status: str = "",
    include_inactive: bool = False,
    include_cost: bool = True,
) -> dict:
    """List shop-scoped inventory items with summary metrics, filters, and pagination."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    if not isinstance(q, str):
        raise InventoryValidationError("Query parameter 'q' must be a string.")
    clean_stock = stock_status.strip().lower()
    if clean_stock not in VALID_STOCK_FILTERS:
        raise InventoryValidationError("Query parameter 'stock_status' must be one of: all, in, low, out.")

    base_active = select(Product).where(Product.shop_id == shop_id, Product.is_active.is_(True))
    active_products = db.session.execute(base_active).scalars().all()
    low_count = sum(1 for p in active_products if 0 < p.stock <= p.min_stock)
    out_count = sum(1 for p in active_products if p.stock == 0)
    summary: dict[str, object] = {
        "total_active_items": len(active_products),
        "low_stock_count": low_count,
        "out_of_stock_count": out_count,
    }
    if include_cost:
        total_val = sum((Decimal(p.cost_price) * p.stock for p in active_products), Decimal("0.00"))
        summary["total_valuation"] = f"{total_val:.2f}"

    stmt = select(Product).where(Product.shop_id == shop_id)
    if not include_inactive:
        stmt = stmt.where(Product.is_active.is_(True))

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                Product.name.ilike(pattern, escape="\\"),
                Product.sku.ilike(pattern, escape="\\"),
                Product.barcode.ilike(pattern, escape="\\"),
                Product.part_number.ilike(pattern, escape="\\"),
                Product.brand.ilike(pattern, escape="\\"),
            )
        )

    clean_cat = category.strip()
    if clean_cat and clean_cat != "All categories":
        stmt = stmt.where(Product.category == clean_cat)

    if clean_stock == "in":
        stmt = stmt.where(Product.stock > Product.min_stock)
    elif clean_stock == "low":
        stmt = stmt.where(Product.stock > 0, Product.stock <= Product.min_stock)
    elif clean_stock == "out":
        stmt = stmt.where(Product.stock == 0)

    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.session.execute(
            stmt.order_by(Product.id.desc())
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )
    pages = (total + safe_per_page - 1) // safe_per_page if total > 0 else 0
    return {
        "items": [serialize_inventory_item(p, include_cost=include_cost) for p in rows],
        "summary": summary,
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
    }


def list_stock_movements(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    product_id: int | None = None,
    movement_kind: str = "",
    date_from: str = "",
    date_to: str = "",
    q: str = "",
) -> dict:
    """List shop-scoped stock movements with product, kind, date, and search filters."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    if product_id is not None and (isinstance(product_id, bool) or not isinstance(product_id, int) or product_id < 1):
        raise InventoryValidationError("Query parameter 'product_id' must be a positive integer.")

    clean_kind = movement_kind.strip().lower()
    if clean_kind and clean_kind not in VALID_MOVEMENT_KINDS:
        raise InventoryValidationError("Invalid 'movement_kind' filter.")

    start_dt = _parse_iso_date(date_from, field="date_from", end_of_day=False)
    end_dt = _parse_iso_date(date_to, field="date_to", end_of_day=True)
    if start_dt and end_dt and start_dt >= end_dt:
        raise InventoryValidationError("'date_from' cannot be after 'date_to'.")

    stmt = select(StockMovement).where(StockMovement.shop_id == shop_id)
    if product_id is not None:
        stmt = stmt.where(StockMovement.product_id == product_id)
    if clean_kind:
        stmt = stmt.where(StockMovement.movement_kind == clean_kind)
    if start_dt is not None:
        stmt = stmt.where(StockMovement.occurred_at >= start_dt)
    if end_dt is not None:
        stmt = stmt.where(StockMovement.occurred_at < end_dt)

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                StockMovement.movement_code.ilike(pattern, escape="\\"),
                StockMovement.product_name_snapshot.ilike(pattern, escape="\\"),
                StockMovement.reason.ilike(pattern, escape="\\"),
            )
        )

    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.session.execute(
            stmt.order_by(StockMovement.occurred_at.desc(), StockMovement.id.desc())
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )
    pages = (total + safe_per_page - 1) // safe_per_page if total > 0 else 0
    return {
        "items": [serialize_stock_movement(m) for m in rows],
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
    }


def get_product_stock_history(
    *,
    shop_id: int,
    product_id: int,
    page: int = 1,
    per_page: int = 20,
    movement_kind: str = "",
    date_from: str = "",
    date_to: str = "",
    include_cost: bool = True,
) -> dict:
    """Return paginated stock movement history for a single shop-scoped product."""
    product = db.session.execute(
        select(Product).where(Product.id == product_id, Product.shop_id == shop_id)
    ).scalar_one_or_none()
    if product is None:
        raise InventoryNotFoundError("Product not found.")

    history = list_stock_movements(
        shop_id=shop_id,
        page=page,
        per_page=per_page,
        product_id=product.id,
        movement_kind=movement_kind,
        date_from=date_from,
        date_to=date_to,
    )
    history["product"] = serialize_inventory_item(product, include_cost=include_cost)
    return history


def adjust_inventory_stock(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically lock product, validate non-negative stock, update stock, and record StockMovement + AuditLog."""
    if not isinstance(payload, dict) or not payload:
        raise InventoryValidationError("Request body must be a non-empty JSON object.")
    if any(field in payload for field in PROTECTED_INVENTORY_FIELDS):
        raise InventoryValidationError("Protected inventory fields cannot be supplied.")
    unknown = set(payload.keys()) - ALLOWED_ADJUSTMENT_FIELDS
    if unknown:
        raise InventoryValidationError(f"Unsupported adjustment fields: {', '.join(sorted(unknown))}.")

    product_id = payload.get("product_id")
    if isinstance(product_id, bool) or not isinstance(product_id, int) or product_id < 1 or product_id > MAX_INT32:
        raise InventoryValidationError("product_id must be a positive integer.")

    quantity = payload.get("quantity")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity == 0:
        raise InventoryValidationError("quantity must be a non-zero integer.")
    if quantity < -MAX_INT32 or quantity > MAX_INT32:
        raise InventoryValidationError(f"quantity must be between {-MAX_INT32} and {MAX_INT32}.")

    reason_raw = payload.get("reason")
    if not isinstance(reason_raw, str) or not reason_raw.strip():
        raise InventoryValidationError("reason is required.")
    reason = reason_raw.strip()
    if len(reason) > 255:
        raise InventoryValidationError("reason must not exceed 255 characters.")

    raw_kind = payload.get("movement_kind")
    if raw_kind is None:
        movement_kind = "adjustment_in" if quantity > 0 else "adjustment_out"
    else:
        if not isinstance(raw_kind, str):
            raise InventoryValidationError("movement_kind must be a string.")
        movement_kind = raw_kind.strip().lower()
        if quantity > 0 and movement_kind not in {"adjustment_in", "restock"}:
            raise InventoryValidationError("Positive adjustments only allow movement_kind 'adjustment_in' or 'restock'.")
        if quantity < 0 and movement_kind != "adjustment_out":
            raise InventoryValidationError("Negative adjustments only allow movement_kind 'adjustment_out'.")

    for attempt in range(3):
        try:
            product = db.session.execute(
                select(Product)
                .where(Product.id == product_id, Product.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if product is None:
                db.session.rollback()
                raise InventoryNotFoundError("Product not found.")
            if not product.is_active:
                db.session.rollback()
                raise InventoryConflictError("Cannot adjust stock for an inactive product.")

            previous_stock = product.stock
            new_stock = previous_stock + quantity
            if new_stock < 0:
                db.session.rollback()
                raise InventoryConflictError("Insufficient stock for this adjustment.")
            if new_stock > MAX_INT32:
                db.session.rollback()
                raise InventoryValidationError(f"Resulting stock must not exceed {MAX_INT32}.")

            product.stock = new_stock
            movement = StockMovement(
                shop_id=shop_id,
                movement_code=f"MOV-{uuid.uuid4().hex[:12].upper()}",
                product_id=product.id,
                product_name_snapshot=product.name,
                quantity=quantity,
                movement_kind=movement_kind,
                reason=reason,
                reference_type="inventory_adjustment",
                reference_id=product.id,
                user_id=actor_user_id,
                actor_role=actor_role,
            )
            db.session.add(movement)
            db.session.flush()

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="stock_adjusted",
                    entity_type="product",
                    entity_id=product.id,
                    entity_label=product.name,
                    summary=f"Stock adjusted by {quantity:+d} ({previous_stock} -> {new_stock})",
                    details_json={
                        "movement_id": movement.id,
                        "movement_code": movement.movement_code,
                        "movement_kind": movement_kind,
                        "quantity": quantity,
                        "previous_stock": previous_stock,
                        "new_stock": new_stock,
                        "reason": reason,
                    },
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return {
                "product": serialize_inventory_item(product, include_cost=True),
                "movement": serialize_stock_movement(movement),
            }
        except (InventoryValidationError, InventoryNotFoundError, InventoryConflictError):
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise InventoryConflictError("Unable to adjust stock due to concurrent update.")
