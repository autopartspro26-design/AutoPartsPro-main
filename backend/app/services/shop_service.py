from decimal import Decimal, InvalidOperation
import math

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.extensions import db
from app.models import AuditLog, Shop
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO

PROTECTED_SHOP_FIELDS = {"id", "shop_id", "owner_user_id", "is_active", "created_at", "updated_at"}
EDITABLE_SHOP_FIELDS = {"name", "gstin", "address", "phone", "max_billing_staff_discount_percent"}
DEFAULT_MAX_BILLING_STAFF_DISCOUNT_PERCENT = Decimal("15.00")


class ShopValidationError(ValueError):
    """Raised when a shop profile update payload is invalid."""


class ShopPermissionError(PermissionError):
    """Raised when the authenticated role lacks permission for a shop field."""


class ShopNotFoundError(LookupError):
    """Raised when the authenticated shop cannot be found."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def get_max_billing_staff_discount_percent(shop: Shop | None) -> Decimal:
    if shop is None or shop.max_billing_staff_discount_percent is None:
        return DEFAULT_MAX_BILLING_STAFF_DISCOUNT_PERCENT
    return Decimal(shop.max_billing_staff_discount_percent).quantize(Decimal("0.01"))


def serialize_shop(shop: Shop) -> dict:
    return {
        "id": shop.id,
        "name": shop.name,
        "gstin": shop.gstin,
        "address": shop.address,
        "phone": shop.phone,
        "max_billing_staff_discount_percent": float(get_max_billing_staff_discount_percent(shop)),
        "is_active": shop.is_active,
        "created_at": shop.created_at.isoformat() if shop.created_at else None,
        "updated_at": shop.updated_at.isoformat() if shop.updated_at else None,
    }


def get_shop_profile(*, shop_id: int) -> dict:
    """Retrieve the authenticated shop's profile."""
    shop = db.session.execute(select(Shop).where(Shop.id == shop_id)).scalar_one_or_none()
    if shop is None:
        raise ShopNotFoundError("Shop not found.")
    return serialize_shop(shop)


def _parse_max_discount_percent(value: object) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ShopValidationError("max_billing_staff_discount_percent must be a number between 0 and 100.")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ShopValidationError("max_billing_staff_discount_percent must be finite.")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ShopValidationError("max_billing_staff_discount_percent must be a valid number.") from exc
    if not dec.is_finite() or dec < Decimal("0") or dec > Decimal("100"):
        raise ShopValidationError("max_billing_staff_discount_percent must be between 0 and 100.")
    quantized = dec.quantize(Decimal("0.01"))
    if quantized != dec:
        raise ShopValidationError("max_billing_staff_discount_percent must have at most 2 decimal places.")
    return quantized


def _clean_optional_str(value: object, *, field: str, max_len: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ShopValidationError(f"{field} must be a string or null.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ShopValidationError(f"{field} must not exceed {max_len} characters.")
    return cleaned or None


def update_shop_profile(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically update editable shop profile fields and record an AuditLog."""
    if not isinstance(payload, dict) or not payload:
        raise ShopValidationError("Request body must be a non-empty JSON object.")

    if any(field in payload for field in PROTECTED_SHOP_FIELDS):
        raise ShopValidationError("Protected shop fields cannot be modified.")

    unknown = set(payload.keys()) - EDITABLE_SHOP_FIELDS
    if unknown:
        raise ShopValidationError(f"Unsupported shop fields: {', '.join(sorted(unknown))}.")

    if "max_billing_staff_discount_percent" in payload and actor_role not in {"Shop Owner", "Admin"}:
        raise ShopPermissionError("Only Shop Owner or Admin can update max_billing_staff_discount_percent.")

    updates: dict[str, object] = {}
    if "name" in payload:
        raw_name = payload["name"]
        if not isinstance(raw_name, str) or len(raw_name.strip()) < 2 or len(raw_name.strip()) > 150:
            raise ShopValidationError("Shop name must be between 2 and 150 characters.")
        updates["name"] = raw_name.strip()
    if "gstin" in payload:
        updates["gstin"] = _clean_optional_str(payload["gstin"], field="gstin", max_len=20)
    if "address" in payload:
        updates["address"] = _clean_optional_str(payload["address"], field="address", max_len=255)
    if "phone" in payload:
        updates["phone"] = _clean_optional_str(payload["phone"], field="phone", max_len=30)
    if "max_billing_staff_discount_percent" in payload:
        updates["max_billing_staff_discount_percent"] = _parse_max_discount_percent(
            payload["max_billing_staff_discount_percent"]
        )

    if not updates:
        raise ShopValidationError("At least one editable shop field is required.")

    for attempt in range(3):
        try:
            shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()
            if shop is None:
                db.session.rollback()
                raise ShopNotFoundError("Shop not found.")

            for key, val in updates.items():
                setattr(shop, key, val)

            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="shop_updated",
                    entity_type="shop",
                    entity_id=shop.id,
                    entity_label=shop.name,
                    summary="Shop profile updated",
                    details_json={"updated_fields": sorted(updates.keys())},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_shop(shop)
        except (ShopValidationError, ShopNotFoundError):
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ShopNotFoundError("Shop not found.")
