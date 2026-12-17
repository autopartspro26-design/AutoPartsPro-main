from datetime import datetime, time, timedelta
import re

from sqlalchemy import func, or_, select

from app.extensions import db
from app.models import AuditLog
from app.services.catalogue_service import _escape_like

SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|token|jwt|csrf|session_id|api_key|authorization)",
    re.IGNORECASE,
)


class ActivityValidationError(ValueError):
    """Raised when activity log query parameters fail validation."""


class ActivityNotFoundError(LookupError):
    """Raised when an activity log entry does not exist in the authenticated shop."""


def _validate_pagination(page: int, per_page: int) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ActivityValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise ActivityValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    return page, per_page


def _parse_iso_date(value: str, *, field: str, end_of_day: bool) -> datetime | None:
    clean = value.strip()
    if not clean:
        return None
    try:
        parsed = datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ActivityValidationError(f"Query parameter '{field}' must be in YYYY-MM-DD format.") from exc
    base = datetime.combine(parsed, time.min)
    return base + timedelta(days=1) if end_of_day else base


def redact_details(value):
    """Recursively redact sensitive keys from audit log JSON metadata."""
    if isinstance(value, dict):
        cleaned = {}
        for k, v in value.items():
            if isinstance(k, str) and SENSITIVE_KEY_RE.search(k):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_details(v)
        return cleaned
    if isinstance(value, list):
        return [redact_details(item) for item in value]
    return value


def serialize_activity_log(log: AuditLog) -> dict:
    return {
        "id": log.id,
        "shop_id": log.shop_id,
        "event_type": log.event_type,
        "entity_type": log.entity_type,
        "entity_id": log.entity_id,
        "entity_label": log.entity_label,
        "summary": log.summary,
        "details": redact_details(log.details_json) if log.details_json is not None else None,
        "actor_user_id": log.user_id,
        "actor_role": log.actor_role,
        "occurred_at": log.occurred_at.isoformat() if log.occurred_at else None,
    }


def list_activity_logs(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    event_type: str = "",
    entity_type: str = "",
    actor_user_id: int | None = None,
    actor_role: str = "",
    date_from: str = "",
    date_to: str = "",
    q: str = "",
) -> dict:
    """List shop-scoped audit logs with filters, search, pagination, and deterministic ordering."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    if actor_user_id is not None and (
        isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id < 1
    ):
        raise ActivityValidationError("Query parameter 'actor_user_id' must be a positive integer.")
    if not isinstance(q, str):
        raise ActivityValidationError("Query parameter 'q' must be a string.")

    start_dt = _parse_iso_date(date_from, field="date_from", end_of_day=False)
    end_dt = _parse_iso_date(date_to, field="date_to", end_of_day=True)
    if start_dt and end_dt and start_dt >= end_dt:
        raise ActivityValidationError("'date_from' cannot be after 'date_to'.")

    stmt = select(AuditLog).where(AuditLog.shop_id == shop_id)

    clean_event = event_type.strip()
    if clean_event:
        stmt = stmt.where(AuditLog.event_type == clean_event)

    clean_entity = entity_type.strip()
    if clean_entity:
        stmt = stmt.where(AuditLog.entity_type == clean_entity)

    if actor_user_id is not None:
        stmt = stmt.where(AuditLog.user_id == actor_user_id)

    clean_role = actor_role.strip()
    if clean_role:
        stmt = stmt.where(AuditLog.actor_role == clean_role)

    if start_dt is not None:
        stmt = stmt.where(AuditLog.occurred_at >= start_dt)
    if end_dt is not None:
        stmt = stmt.where(AuditLog.occurred_at < end_dt)

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                AuditLog.entity_label.ilike(pattern, escape="\\"),
                AuditLog.summary.ilike(pattern, escape="\\"),
                AuditLog.event_type.ilike(pattern, escape="\\"),
            )
        )

    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.session.execute(
            stmt.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )
    pages = (total + safe_per_page - 1) // safe_per_page if total > 0 else 0
    return {
        "items": [serialize_activity_log(row) for row in rows],
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
    }


def get_activity_log(*, shop_id: int, log_id: int) -> dict:
    """Retrieve a single shop-scoped audit log entry."""
    log = db.session.execute(
        select(AuditLog).where(AuditLog.id == log_id, AuditLog.shop_id == shop_id)
    ).scalar_one_or_none()
    if log is None:
        raise ActivityNotFoundError("Activity log not found.")
    return serialize_activity_log(log)
