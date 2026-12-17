from decimal import Decimal, InvalidOperation
import math
import uuid

from flask import current_app
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.extensions import db
from app.models import AuditLog, Product, StockMovement
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO

PROTECTED_PRODUCT_FIELDS = {"id", "shop_id", "user_id", "owner_user_id", "is_active", "created_at", "updated_at"}
EDITABLE_PRODUCT_FIELDS = {
    "name",
    "sku",
    "barcode",
    "brand",
    "category",
    "vehicle_make",
    "vehicle_model",
    "vehicle_year",
    "vehicle_variant",
    "part_number",
    "cost_price",
    "selling_price",
    "min_stock",
    "rack_location",
    "description",
    "image_url",
}
CREATE_PRODUCT_FIELDS = EDITABLE_PRODUCT_FIELDS | {"stock"}


class ProductValidationError(ValueError):
    """Raised when product input fails validation."""


class ProductConflictError(ValueError):
    """Raised when a product barcode conflicts within the same shop."""


class ProductNotFoundError(LookupError):
    """Raised when a product does not exist in the authenticated shop."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_required_str(value: object, *, field: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProductValidationError(f"{field} is required.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ProductValidationError(f"{field} must not exceed {max_len} characters.")
    return cleaned


def _parse_bounded_str(value: object, *, field: str, max_len: int, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise ProductValidationError(f"{field} must be a string.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ProductValidationError(f"{field} must not exceed {max_len} characters.")
    return cleaned


def _parse_optional_text(value: object, *, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ProductValidationError(f"{field} must be a string or null.")
    cleaned = value.strip()
    return cleaned or None


MAX_MONEY = Decimal("9999999999.99")
MAX_INT32 = 2_147_483_647


def _parse_money(value: object, *, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ProductValidationError(f"{field} must be a non-negative decimal.")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ProductValidationError(f"{field} must be a finite decimal.")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ProductValidationError(f"{field} must be a valid decimal.") from exc
    if not dec.is_finite() or dec < Decimal("0"):
        raise ProductValidationError(f"{field} must be a non-negative decimal.")
    if dec > MAX_MONEY:
        raise ProductValidationError(f"{field} must not exceed {MAX_MONEY}.")
    quantized = dec.quantize(Decimal("0.01"))
    if dec != quantized and abs(dec - quantized) > Decimal("0"):
        raise ProductValidationError(f"{field} must have at most 2 decimal places.")
    return quantized


def _parse_non_negative_int(value: object, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProductValidationError(f"{field} must be a non-negative integer.")
    if value > MAX_INT32:
        raise ProductValidationError(f"{field} must not exceed {MAX_INT32}.")
    return value


def serialize_product(product: Product, *, include_cost: bool = True) -> dict:
    data = {
        "id": product.id,
        "shop_id": product.shop_id,
        "name": product.name,
        "sku": product.sku,
        "barcode": product.barcode,
        "brand": product.brand,
        "category": product.category,
        "vehicle_make": product.vehicle_make,
        "vehicle_model": product.vehicle_model,
        "vehicle_year": product.vehicle_year,
        "vehicle_variant": product.vehicle_variant,
        "part_number": product.part_number,
        "selling_price": f"{Decimal(product.selling_price):.2f}",
        "stock": product.stock,
        "min_stock": product.min_stock,
        "rack_location": product.rack_location,
        "description": product.description,
        "image_url": product.image_url,
        "is_active": product.is_active,
        "created_at": product.created_at.isoformat() if product.created_at else None,
        "updated_at": product.updated_at.isoformat() if product.updated_at else None,
    }
    if include_cost:
        data["cost_price"] = f"{Decimal(product.cost_price):.2f}"
    return data


def list_products(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    q: str = "",
    category: str = "",
    stock_status: str = "",
    vehicle_make: str = "",
    vehicle_model: str = "",
    include_inactive: bool = False,
    include_cost: bool = True,
) -> dict:
    """List shop-scoped products with pagination, search, stock, and vehicle compatibility filters."""
    safe_page = max(1, page)
    safe_per_page = max(1, min(100, per_page))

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

    clean_make = vehicle_make.strip()
    if clean_make and clean_make != "All manufacturers":
        stmt = stmt.where(Product.vehicle_make == clean_make)

    clean_model = vehicle_model.strip()
    if clean_model:
        m_pattern = f"%{_escape_like(clean_model)}%"
        stmt = stmt.where(
            or_(
                Product.vehicle_model.ilike(m_pattern, escape="\\"),
                Product.vehicle_year.ilike(m_pattern, escape="\\"),
                Product.vehicle_variant.ilike(m_pattern, escape="\\"),
            )
        )

    clean_stock = stock_status.strip().lower()
    if clean_stock == "in":
        stmt = stmt.where(Product.stock > Product.min_stock)
    elif clean_stock == "low":
        stmt = stmt.where(Product.stock > 0, Product.stock <= Product.min_stock)
    elif clean_stock == "out":
        stmt = stmt.where(Product.stock == 0)

    total = db.session.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar_one()

    rows = (
        db.session.execute(
            stmt.order_by(Product.id.desc())
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )

    pages = max(1, (total + safe_per_page - 1) // safe_per_page) if total > 0 else 0
    return {
        "items": [serialize_product(p, include_cost=include_cost) for p in rows],
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
    }


def get_product(*, shop_id: int, product_id: int, include_cost: bool = True) -> dict:
    """Retrieve a single shop-scoped product by ID."""
    product = db.session.execute(
        select(Product).where(Product.id == product_id, Product.shop_id == shop_id)
    ).scalar_one_or_none()
    if product is None:
        raise ProductNotFoundError("Product not found.")
    return serialize_product(product, include_cost=include_cost)


def lookup_product_by_code(*, shop_id: int, code: str, include_cost: bool = True) -> dict:
    """Find an active shop-scoped product: exact barcode match first, then case-insensitive SKU."""
    if not isinstance(code, str) or not code.strip():
        raise ProductValidationError("Query parameter 'code' is required.")
    clean_code = code.strip()

    # 1. Exact barcode match
    exact = db.session.execute(
        select(Product).where(
            Product.shop_id == shop_id,
            Product.is_active.is_(True),
            Product.barcode == clean_code,
        )
    ).scalar_one_or_none()
    if exact is not None:
        return serialize_product(exact, include_cost=include_cost)

    # 2. Case-insensitive SKU fallback
    sku_match = db.session.execute(
        select(Product)
        .where(
            Product.shop_id == shop_id,
            Product.is_active.is_(True),
            func.lower(Product.sku) == clean_code.lower(),
        )
        .order_by(Product.id.asc())
        .limit(1)
    ).scalar_one_or_none()
    if sku_match is not None:
        return serialize_product(sku_match, include_cost=include_cost)

    raise ProductNotFoundError("No active product matches the provided code.")


def create_product(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically create a product, optional initial StockMovement (>0), and AuditLog."""
    if not isinstance(payload, dict) or not payload:
        raise ProductValidationError("Request body must be a non-empty JSON object.")
    if any(field in payload for field in PROTECTED_PRODUCT_FIELDS):
        raise ProductValidationError("Protected product fields cannot be supplied.")
    unknown = set(payload.keys()) - CREATE_PRODUCT_FIELDS
    if unknown:
        raise ProductValidationError(f"Unsupported product fields: {', '.join(sorted(unknown))}.")

    name = _parse_required_str(payload.get("name"), field="name", max_len=200)
    sku = _parse_required_str(payload.get("sku"), field="sku", max_len=80)
    barcode = _parse_required_str(payload.get("barcode"), field="barcode", max_len=80)
    brand = _parse_bounded_str(payload.get("brand"), field="brand", max_len=100)
    category = _parse_bounded_str(payload.get("category"), field="category", max_len=100)
    vehicle_make = _parse_bounded_str(payload.get("vehicle_make"), field="vehicle_make", max_len=100)
    vehicle_model = _parse_bounded_str(payload.get("vehicle_model"), field="vehicle_model", max_len=100)
    vehicle_year = _parse_bounded_str(payload.get("vehicle_year"), field="vehicle_year", max_len=40)
    vehicle_variant = _parse_bounded_str(payload.get("vehicle_variant"), field="vehicle_variant", max_len=100)
    part_number = _parse_bounded_str(payload.get("part_number"), field="part_number", max_len=100)
    rack_location = _parse_bounded_str(payload.get("rack_location"), field="rack_location", max_len=60)
    description = _parse_optional_text(payload.get("description"), field="description")
    image_url = _parse_optional_text(payload.get("image_url"), field="image_url")
    cost_price = _parse_money(payload.get("cost_price", "0.00"), field="cost_price")
    selling_price = _parse_money(payload.get("selling_price", "0.00"), field="selling_price")
    stock = _parse_non_negative_int(payload.get("stock", 0), field="stock")
    min_stock = _parse_non_negative_int(payload.get("min_stock", 0), field="min_stock")

    for attempt in range(3):
        try:
            existing = db.session.execute(
                select(Product.id).where(Product.shop_id == shop_id, Product.barcode == barcode)
            ).scalar_one_or_none()
            if existing is not None:
                db.session.rollback()
                raise ProductConflictError("This barcode is already registered to another item.")

            product = Product(
                shop_id=shop_id,
                name=name,
                sku=sku,
                barcode=barcode,
                brand=brand,
                category=category,
                vehicle_make=vehicle_make,
                vehicle_model=vehicle_model,
                vehicle_year=vehicle_year,
                vehicle_variant=vehicle_variant,
                part_number=part_number,
                cost_price=cost_price,
                selling_price=selling_price,
                stock=stock,
                min_stock=min_stock,
                rack_location=rack_location,
                description=description,
                image_url=image_url,
                is_active=True,
            )
            db.session.add(product)
            db.session.flush()

            if stock > 0:
                db.session.add(
                    StockMovement(
                        shop_id=shop_id,
                        movement_code=f"MOV-{uuid.uuid4().hex[:12].upper()}",
                        product_id=product.id,
                        product_name_snapshot=product.name,
                        quantity=stock,
                        movement_kind="initial",
                        reason="Initial stock registered",
                        reference_type="product",
                        reference_id=product.id,
                        user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                )

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="product_created",
                    entity_type="product",
                    entity_id=product.id,
                    entity_label=product.name,
                    summary="Product created",
                    details_json={
                        "sku": product.sku,
                        "barcode": product.barcode,
                        "initial_stock": stock,
                    },
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_product(product)
        except (ProductValidationError, ProductConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            raise ProductConflictError("This barcode is already registered to another item.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ProductConflictError("Unable to create product due to concurrent update.")


def update_product(
    *,
    shop_id: int,
    product_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically update allowed product metadata (never stock) and record an AuditLog."""
    if not isinstance(payload, dict) or not payload:
        raise ProductValidationError("Request body must be a non-empty JSON object.")
    if "stock" in payload:
        raise ProductValidationError("Stock cannot be modified through product editing; use inventory adjustments.")
    if any(field in payload for field in PROTECTED_PRODUCT_FIELDS):
        raise ProductValidationError("Protected product fields cannot be modified.")
    unknown = set(payload.keys()) - EDITABLE_PRODUCT_FIELDS
    if unknown:
        raise ProductValidationError(f"Unsupported product fields: {', '.join(sorted(unknown))}.")

    updates: dict[str, object] = {}
    if "name" in payload:
        updates["name"] = _parse_required_str(payload["name"], field="name", max_len=200)
    if "sku" in payload:
        updates["sku"] = _parse_required_str(payload["sku"], field="sku", max_len=80)
    if "barcode" in payload:
        updates["barcode"] = _parse_required_str(payload["barcode"], field="barcode", max_len=80)
    for str_field, max_len in (
        ("brand", 100),
        ("category", 100),
        ("vehicle_make", 100),
        ("vehicle_model", 100),
        ("vehicle_year", 40),
        ("vehicle_variant", 100),
        ("part_number", 100),
        ("rack_location", 60),
    ):
        if str_field in payload:
            updates[str_field] = _parse_bounded_str(payload[str_field], field=str_field, max_len=max_len)
    if "description" in payload:
        updates["description"] = _parse_optional_text(payload["description"], field="description")
    if "image_url" in payload:
        updates["image_url"] = _parse_optional_text(payload["image_url"], field="image_url")
    if "cost_price" in payload:
        updates["cost_price"] = _parse_money(payload["cost_price"], field="cost_price")
    if "selling_price" in payload:
        updates["selling_price"] = _parse_money(payload["selling_price"], field="selling_price")
    if "min_stock" in payload:
        updates["min_stock"] = _parse_non_negative_int(payload["min_stock"], field="min_stock")

    if not updates:
        raise ProductValidationError("At least one editable product field is required.")

    for attempt in range(3):
        try:
            product = db.session.execute(
                select(Product)
                .where(Product.id == product_id, Product.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if product is None:
                db.session.rollback()
                raise ProductNotFoundError("Product not found.")

            if "barcode" in updates and updates["barcode"] != product.barcode:
                dup = db.session.execute(
                    select(Product.id).where(
                        Product.shop_id == shop_id,
                        Product.barcode == updates["barcode"],
                        Product.id != product.id,
                    )
                ).scalar_one_or_none()
                if dup is not None:
                    db.session.rollback()
                    raise ProductConflictError("This barcode is already registered to another item.")

            for key, val in updates.items():
                setattr(product, key, val)

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="product_updated",
                    entity_type="product",
                    entity_id=product.id,
                    entity_label=product.name,
                    summary="Product details updated",
                    details_json={"updated_fields": sorted(updates.keys())},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_product(product)
        except (ProductValidationError, ProductConflictError, ProductNotFoundError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            raise ProductConflictError("This barcode is already registered to another item.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ProductNotFoundError("Product not found.")


def deactivate_product(
    *,
    shop_id: int,
    product_id: int,
    actor_user_id: int,
    actor_role: str,
) -> dict:
    """Safely deactivate a shop-scoped product (is_active=False) and record an AuditLog."""
    for attempt in range(3):
        try:
            product = db.session.execute(
                select(Product)
                .where(Product.id == product_id, Product.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if product is None:
                db.session.rollback()
                raise ProductNotFoundError("Product not found.")

            already_inactive = not product.is_active
            product.is_active = False

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="product_deactivated",
                    entity_type="product",
                    entity_id=product.id,
                    entity_label=product.name,
                    summary="Product deactivated" if not already_inactive else "Product deactivation confirmed",
                    details_json={"sku": product.sku, "already_inactive": already_inactive},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_product(product)
        except ProductNotFoundError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ProductNotFoundError("Product not found.")
