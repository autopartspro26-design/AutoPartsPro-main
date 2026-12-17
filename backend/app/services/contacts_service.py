from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import OperationalError

from app.extensions import db
from app.models import AuditLog, Customer, Supplier
from app.services.auth_registration_service import (
    MYSQL_DEADLOCK_ERRNO,
    RegistrationValidationError,
    normalize_email,
)

PROTECTED_CONTACT_FIELDS = {
    "id",
    "shop_id",
    "legacy_id",
    "balance",
    "is_active",
    "user_id",
    "owner_user_id",
    "created_at",
    "updated_at",
}
EDITABLE_CONTACT_FIELDS = {"name", "phone", "email", "address", "gstin"}


class ContactValidationError(ValueError):
    """Raised when customer or supplier input fails validation."""


class ContactNotFoundError(LookupError):
    """Raised when a customer or supplier does not exist in the authenticated shop."""


@dataclass(frozen=True, slots=True)
class _ContactSpec:
    model: type[Customer] | type[Supplier]
    entity_type: str
    label: str


CUSTOMER_SPEC = _ContactSpec(model=Customer, entity_type="customer", label="Customer")
SUPPLIER_SPEC = _ContactSpec(model=Supplier, entity_type="supplier", label="Supplier")


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_required_str(value: object, *, field: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContactValidationError(f"{field} is required.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ContactValidationError(f"{field} must not exceed {max_len} characters.")
    return cleaned


def _parse_optional_str(value: object, *, field: str, max_len: int, uppercase: bool = False) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ContactValidationError(f"{field} must be a string.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ContactValidationError(f"{field} must not exceed {max_len} characters.")
    return cleaned.upper() if uppercase else cleaned


def _parse_optional_email(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ContactValidationError("email must be a string.")
    cleaned = value.strip()
    if not cleaned:
        return ""
    try:
        return normalize_email(cleaned)
    except RegistrationValidationError as exc:
        raise ContactValidationError("email must be a valid email address.") from exc


def serialize_contact(contact: Customer | Supplier) -> dict:
    """Serialize a shop-scoped Customer or Supplier record."""
    return {
        "id": contact.id,
        "shop_id": contact.shop_id,
        "name": contact.name,
        "phone": contact.phone,
        "email": contact.email,
        "address": contact.address,
        "gstin": contact.gstin,
        "balance": f"{Decimal(contact.balance):.2f}",
        "is_active": contact.is_active,
        "created_at": contact.created_at.isoformat() if contact.created_at else None,
        "updated_at": contact.updated_at.isoformat() if contact.updated_at else None,
    }


def _validate_create_payload(payload: dict) -> dict[str, str]:
    if not isinstance(payload, dict) or not payload:
        raise ContactValidationError("Request body must be a non-empty JSON object.")
    if any(field in payload for field in PROTECTED_CONTACT_FIELDS):
        raise ContactValidationError("Protected contact fields cannot be supplied.")
    unknown = set(payload.keys()) - EDITABLE_CONTACT_FIELDS
    if unknown:
        raise ContactValidationError(f"Unsupported contact fields: {', '.join(sorted(unknown))}.")

    return {
        "name": _parse_required_str(payload.get("name"), field="name", max_len=150),
        "phone": _parse_required_str(payload.get("phone"), field="phone", max_len=30),
        "email": _parse_optional_email(payload.get("email")),
        "address": _parse_optional_str(payload.get("address"), field="address", max_len=255),
        "gstin": _parse_optional_str(payload.get("gstin"), field="gstin", max_len=20, uppercase=True),
    }


def _validate_update_payload(payload: dict) -> dict[str, str]:
    if not isinstance(payload, dict) or not payload:
        raise ContactValidationError("Request body must be a non-empty JSON object.")
    if any(field in payload for field in PROTECTED_CONTACT_FIELDS):
        raise ContactValidationError("Protected contact fields cannot be modified.")
    unknown = set(payload.keys()) - EDITABLE_CONTACT_FIELDS
    if unknown:
        raise ContactValidationError(f"Unsupported contact fields: {', '.join(sorted(unknown))}.")

    updates: dict[str, str] = {}
    if "name" in payload:
        updates["name"] = _parse_required_str(payload["name"], field="name", max_len=150)
    if "phone" in payload:
        updates["phone"] = _parse_required_str(payload["phone"], field="phone", max_len=30)
    if "email" in payload:
        updates["email"] = _parse_optional_email(payload["email"])
    if "address" in payload:
        updates["address"] = _parse_optional_str(payload["address"], field="address", max_len=255)
    if "gstin" in payload:
        updates["gstin"] = _parse_optional_str(payload["gstin"], field="gstin", max_len=20, uppercase=True)

    if not updates:
        raise ContactValidationError("At least one editable contact field is required.")
    return updates


def _list_contacts(
    spec: _ContactSpec,
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    q: str = "",
    include_inactive: bool = False,
) -> dict:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ContactValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise ContactValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    if not isinstance(q, str):
        raise ContactValidationError("Query parameter 'q' must be a string.")

    model = spec.model
    stmt = select(model).where(model.shop_id == shop_id)
    if not include_inactive:
        stmt = stmt.where(model.is_active.is_(True))

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                model.name.ilike(pattern, escape="\\"),
                model.phone.ilike(pattern, escape="\\"),
                model.email.ilike(pattern, escape="\\"),
                model.gstin.ilike(pattern, escape="\\"),
            )
        )

    total = db.session.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar_one()

    rows = (
        db.session.execute(
            stmt.order_by(model.id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
        .scalars()
        .all()
    )

    pages = (total + per_page - 1) // per_page if total > 0 else 0
    return {
        "items": [serialize_contact(row) for row in rows],
        "pagination": {
            "page": page,
            "per_page": per_page,
            "total": total,
            "pages": pages,
        },
    }


def _get_contact(spec: _ContactSpec, *, shop_id: int, contact_id: int) -> dict:
    model = spec.model
    contact = db.session.execute(
        select(model).where(model.id == contact_id, model.shop_id == shop_id)
    ).scalar_one_or_none()
    if contact is None:
        raise ContactNotFoundError(f"{spec.label} not found.")
    return serialize_contact(contact)


def _create_contact(
    spec: _ContactSpec,
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    fields = _validate_create_payload(payload)
    model = spec.model

    for attempt in range(3):
        try:
            contact = model(
                shop_id=shop_id,
                name=fields["name"],
                phone=fields["phone"],
                email=fields["email"],
                address=fields["address"],
                gstin=fields["gstin"],
                balance=Decimal("0.00"),
                is_active=True,
            )
            db.session.add(contact)
            db.session.flush()

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type=f"{spec.entity_type}_created",
                    entity_type=spec.entity_type,
                    entity_id=contact.id,
                    entity_label=contact.name,
                    summary=f"{spec.label} created",
                    details_json={"phone": contact.phone, "gstin": contact.gstin},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_contact(contact)
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ContactValidationError(f"Unable to create {spec.entity_type} due to concurrent update.")


def _update_contact(
    spec: _ContactSpec,
    *,
    shop_id: int,
    contact_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    updates = _validate_update_payload(payload)
    model = spec.model

    for attempt in range(3):
        try:
            contact = db.session.execute(
                select(model)
                .where(model.id == contact_id, model.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if contact is None:
                db.session.rollback()
                raise ContactNotFoundError(f"{spec.label} not found.")

            for key, val in updates.items():
                setattr(contact, key, val)

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type=f"{spec.entity_type}_updated",
                    entity_type=spec.entity_type,
                    entity_id=contact.id,
                    entity_label=contact.name,
                    summary=f"{spec.label} details updated",
                    details_json={"updated_fields": sorted(updates.keys())},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_contact(contact)
        except ContactNotFoundError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ContactNotFoundError(f"{spec.label} not found.")


def _deactivate_contact(
    spec: _ContactSpec,
    *,
    shop_id: int,
    contact_id: int,
    actor_user_id: int,
    actor_role: str,
) -> dict:
    model = spec.model

    for attempt in range(3):
        try:
            contact = db.session.execute(
                select(model)
                .where(model.id == contact_id, model.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if contact is None:
                db.session.rollback()
                raise ContactNotFoundError(f"{spec.label} not found.")

            already_inactive = not contact.is_active
            contact.is_active = False

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type=f"{spec.entity_type}_deactivated",
                    entity_type=spec.entity_type,
                    entity_id=contact.id,
                    entity_label=contact.name,
                    summary=(
                        f"{spec.label} deactivated"
                        if not already_inactive
                        else f"{spec.label} deactivation confirmed"
                    ),
                    details_json={"already_inactive": already_inactive},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_contact(contact)
        except ContactNotFoundError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ContactNotFoundError(f"{spec.label} not found.")


def list_customers(**kwargs) -> dict:
    """List shop-scoped customers with search, pagination, and active filtering."""
    return _list_contacts(CUSTOMER_SPEC, **kwargs)


def get_customer(*, shop_id: int, customer_id: int) -> dict:
    """Retrieve a single shop-scoped customer by ID."""
    return _get_contact(CUSTOMER_SPEC, shop_id=shop_id, contact_id=customer_id)


def create_customer(*, shop_id: int, actor_user_id: int, actor_role: str, payload: dict) -> dict:
    """Atomically create a customer and record an AuditLog."""
    return _create_contact(
        CUSTOMER_SPEC,
        shop_id=shop_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        payload=payload,
    )


def update_customer(
    *,
    shop_id: int,
    customer_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically update editable customer fields and record an AuditLog."""
    return _update_contact(
        CUSTOMER_SPEC,
        shop_id=shop_id,
        contact_id=customer_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        payload=payload,
    )


def deactivate_customer(*, shop_id: int, customer_id: int, actor_user_id: int, actor_role: str) -> dict:
    """Soft-deactivate a shop-scoped customer (is_active=False) and record an AuditLog."""
    return _deactivate_contact(
        CUSTOMER_SPEC,
        shop_id=shop_id,
        contact_id=customer_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )


def list_suppliers(**kwargs) -> dict:
    """List shop-scoped suppliers with search, pagination, and active filtering."""
    return _list_contacts(SUPPLIER_SPEC, **kwargs)


def get_supplier(*, shop_id: int, supplier_id: int) -> dict:
    """Retrieve a single shop-scoped supplier by ID."""
    return _get_contact(SUPPLIER_SPEC, shop_id=shop_id, contact_id=supplier_id)


def create_supplier(*, shop_id: int, actor_user_id: int, actor_role: str, payload: dict) -> dict:
    """Atomically create a supplier and record an AuditLog."""
    return _create_contact(
        SUPPLIER_SPEC,
        shop_id=shop_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        payload=payload,
    )


def update_supplier(
    *,
    shop_id: int,
    supplier_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Atomically update editable supplier fields and record an AuditLog."""
    return _update_contact(
        SUPPLIER_SPEC,
        shop_id=shop_id,
        contact_id=supplier_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        payload=payload,
    )


def deactivate_supplier(*, shop_id: int, supplier_id: int, actor_user_id: int, actor_role: str) -> dict:
    """Soft-deactivate a shop-scoped supplier (is_active=False) and record an AuditLog."""
    return _deactivate_contact(
        SUPPLIER_SPEC,
        shop_id=shop_id,
        contact_id=supplier_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
    )
