from datetime import datetime, timezone
from decimal import Decimal
import re
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import AuditLog, Invoice, Purchase, Shop, SixMonthArchive, StockMovement
from app.models.base import utc_now
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO
from app.services.catalogue_service import _escape_like
from app.services.dashboard_service import _resolve_timezone
from app.services.inventory_service import serialize_stock_movement
from app.services.invoices_service import serialize_invoice
from app.services.purchases_service import serialize_purchase
from app.services.reports_service import compute_period_report_core, resolve_reporting_period

ALLOWED_ARCHIVE_FIELDS = {"period_key", "confirm_review", "notes", "pdf_initiated_at", "backup_initiated_at"}
PROTECTED_ARCHIVE_FIELDS = {
    "id",
    "shop_id",
    "archive_code",
    "period_label",
    "start_date",
    "end_date",
    "archived_at",
    "archived_by_user_id",
    "archived_by_role",
    "record_counts_json",
    "totals_json",
    "invoice_ids_json",
    "purchase_ids_json",
    "movement_ids_json",
    "product_snapshot_json",
}
VALID_ARCHIVE_SORTS = {"newest", "oldest"}
BACKUP_CHUNK_SIZE = 500


class ArchiveValidationError(ValueError):
    """Raised when archive request parameters or payload fail validation."""


class ArchiveNotFoundError(LookupError):
    """Raised when an archive does not exist in the authenticated shop."""


class ArchiveConflictError(ValueError):
    """Raised when an archive already exists for the shop and period."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _validate_pagination(page: int, per_page: int) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ArchiveValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise ArchiveValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    return page, per_page


def serialize_archive(arc: SixMonthArchive, *, include_snapshots: bool = False) -> dict:
    data = {
        "id": arc.id,
        "shop_id": arc.shop_id,
        "archive_code": arc.archive_code,
        "period_key": arc.period_key,
        "period_label": arc.period_label,
        "start_date": arc.start_date.isoformat() if arc.start_date else None,
        "end_date": arc.end_date.isoformat() if arc.end_date else None,
        "archived_at": arc.archived_at.isoformat() if arc.archived_at else None,
        "archived_by_user_id": arc.archived_by_user_id,
        "archived_by_role": arc.archived_by_role,
        "pdf_initiated_at": arc.pdf_initiated_at.isoformat() if arc.pdf_initiated_at else None,
        "backup_initiated_at": arc.backup_initiated_at.isoformat() if arc.backup_initiated_at else None,
        "notes": arc.notes,
        "record_counts": arc.record_counts_json or {},
        "totals": arc.totals_json or {},
    }
    if include_snapshots:
        data["invoice_ids"] = arc.invoice_ids_json or []
        data["purchase_ids"] = arc.purchase_ids_json or []
        data["movement_ids"] = arc.movement_ids_json or []
        data["product_snapshot"] = arc.product_snapshot_json or []
    return data


def _get_pending_periods(*, shop_id: int, now_utc: datetime | None = None) -> list[dict]:
    tz = _resolve_timezone()
    ref_utc = now_utc.replace(tzinfo=timezone.utc) if now_utc else datetime.now(timezone.utc)
    local_now = ref_utc.astimezone(tz).date()

    candidate_keys: set[str] = set()
    cur_half = "H1" if local_now.month <= 6 else "H2"
    if cur_half == "H1":
        candidate_keys.add(f"{local_now.year - 1}-H2")
    else:
        candidate_keys.add(f"{local_now.year}-H1")

    min_dts: list[datetime] = []
    max_dts: list[datetime] = []
    for model, col in (
        (Invoice, Invoice.issued_at),
        (Purchase, Purchase.purchased_at),
        (StockMovement, StockMovement.occurred_at),
    ):
        row_min, row_max = db.session.execute(
            select(func.min(col), func.max(col)).where(model.shop_id == shop_id)
        ).one()
        if row_min is not None:
            min_dts.append(row_min)
        if row_max is not None:
            max_dts.append(row_max)

    if min_dts and max_dts:
        min_local = min(min_dts).replace(tzinfo=timezone.utc).astimezone(tz).date()
        max_local = max(max_dts).replace(tzinfo=timezone.utc).astimezone(tz).date()
        yr = min_local.year
        half_idx = 0 if min_local.month <= 6 else 1
        end_yr = max_local.year
        end_half_idx = 0 if max_local.month <= 6 else 1
        while (yr, half_idx) <= (end_yr, end_half_idx):
            candidate_keys.add(f"{yr}-{'H1' if half_idx == 0 else 'H2'}")
            if half_idx == 0:
                half_idx = 1
            else:
                half_idx = 0
                yr += 1

    archived_keys = set(
        db.session.execute(select(SixMonthArchive.period_key).where(SixMonthArchive.shop_id == shop_id)).scalars().all()
    )

    pending: list[dict] = []
    for pkey in sorted(candidate_keys, reverse=True):
        if pkey in archived_keys:
            continue
        pinfo = resolve_reporting_period(scope="six_month", key=pkey, now_utc=ref_utc)
        if not pinfo["is_completed"]:
            continue
        s_utc, e_utc = pinfo["start_utc"], pinfo["end_utc"]
        has_inv = (
            db.session.execute(
                select(Invoice.id).where(Invoice.shop_id == shop_id, Invoice.issued_at >= s_utc, Invoice.issued_at < e_utc).limit(1)
            ).scalar_one_or_none()
            is not None
        )
        has_pur = (
            db.session.execute(
                select(Purchase.id).where(Purchase.shop_id == shop_id, Purchase.purchased_at >= s_utc, Purchase.purchased_at < e_utc).limit(1)
            ).scalar_one_or_none()
            is not None
        )
        has_mov = (
            db.session.execute(
                select(StockMovement.id).where(StockMovement.shop_id == shop_id, StockMovement.occurred_at >= s_utc, StockMovement.occurred_at < e_utc).limit(1)
            ).scalar_one_or_none()
            is not None
        )
        if has_inv or has_pur or has_mov:
            pending.append(
                {
                    "key": pinfo["key"],
                    "label": pinfo["label"],
                    "start_date": pinfo["start_date"],
                    "end_date": pinfo["end_date"],
                    "is_completed": True,
                }
            )
    return pending


def list_archives(
    *,
    shop_id: int,
    page: int = 1,
    per_page: int = 20,
    year: str = "",
    q: str = "",
    sort: str = "newest",
    now_utc: datetime | None = None,
) -> dict:
    """List shop-scoped six-month archives with filtering, sorting, pagination, and pending periods."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    if not isinstance(q, str) or not isinstance(year, str):
        raise ArchiveValidationError("Query parameters 'year' and 'q' must be strings.")
    clean_sort = (sort or "newest").strip().lower()
    if clean_sort not in VALID_ARCHIVE_SORTS:
        raise ArchiveValidationError("Query parameter 'sort' must be one of: newest, oldest.")

    stmt = select(SixMonthArchive).where(SixMonthArchive.shop_id == shop_id)

    clean_year = year.strip()
    if clean_year and clean_year.lower() != "all":
        if not re.fullmatch(r"\d{4}", clean_year):
            raise ArchiveValidationError("Query parameter 'year' must be a 4-digit year or 'all'.")
        stmt = stmt.where(SixMonthArchive.period_key.like(f"{clean_year}-%"))

    clean_q = q.strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                SixMonthArchive.period_label.ilike(pattern, escape="\\"),
                SixMonthArchive.archive_code.ilike(pattern, escape="\\"),
                SixMonthArchive.notes.ilike(pattern, escape="\\"),
            )
        )

    total = db.session.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    order_clause = (
        (SixMonthArchive.period_key.desc(), SixMonthArchive.id.desc())
        if clean_sort == "newest"
        else (SixMonthArchive.period_key.asc(), SixMonthArchive.id.asc())
    )
    rows = (
        db.session.execute(
            stmt.order_by(*order_clause)
            .offset((safe_page - 1) * safe_per_page)
            .limit(safe_per_page)
        )
        .scalars()
        .all()
    )
    pages = (total + safe_per_page - 1) // safe_per_page if total > 0 else 0
    return {
        "items": [serialize_archive(a, include_snapshots=False) for a in rows],
        "pagination": {
            "page": safe_page,
            "per_page": safe_per_page,
            "total": total,
            "pages": pages,
        },
        "pending_periods": _get_pending_periods(shop_id=shop_id, now_utc=now_utc),
    }


def get_archive(*, shop_id: int, archive_id: int) -> dict:
    """Retrieve a single shop-scoped six-month archive with snapshots."""
    arc = db.session.execute(
        select(SixMonthArchive).where(SixMonthArchive.id == archive_id, SixMonthArchive.shop_id == shop_id)
    ).scalar_one_or_none()
    if arc is None:
        raise ArchiveNotFoundError("Archive not found.")
    return {"archive": serialize_archive(arc, include_snapshots=True)}


def _parse_optional_iso_dt(value: object, field: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ArchiveValidationError(f"{field} must be an ISO-8601 datetime string.")
    clean = value.strip()
    if not clean:
        return None
    try:
        parsed = datetime.fromisoformat(clean.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ArchiveValidationError(f"{field} must be a valid ISO-8601 datetime string.") from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _validate_create_archive_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ArchiveValidationError("Request body must be a valid JSON object.")
    if any(field in payload for field in PROTECTED_ARCHIVE_FIELDS):
        raise ArchiveValidationError("Protected archive fields cannot be supplied.")
    unknown = set(payload.keys()) - ALLOWED_ARCHIVE_FIELDS
    if unknown:
        raise ArchiveValidationError(f"Unsupported archive fields: {', '.join(sorted(unknown))}.")

    raw_key = payload.get("period_key")
    if not isinstance(raw_key, str) or not re.fullmatch(r"\d{4}-(H1|H2)", raw_key.strip().upper()):
        raise ArchiveValidationError("period_key must be in YYYY-H1 or YYYY-H2 format.")
    period_key = raw_key.strip().upper()

    confirm_review = payload.get("confirm_review")
    if not isinstance(confirm_review, bool) or confirm_review is not True:
        raise ArchiveValidationError("confirm_review must be explicitly set to true.")

    raw_notes = payload.get("notes")
    if raw_notes is None:
        notes = None
    elif not isinstance(raw_notes, str):
        raise ArchiveValidationError("notes must be a string or null.")
    else:
        cleaned = raw_notes.strip()
        if len(cleaned) > 1000:
            raise ArchiveValidationError("notes must not exceed 1000 characters.")
        notes = cleaned or None

    pdf_initiated_at = _parse_optional_iso_dt(payload.get("pdf_initiated_at"), "pdf_initiated_at")
    backup_initiated_at = _parse_optional_iso_dt(payload.get("backup_initiated_at"), "backup_initiated_at")

    return {
        "period_key": period_key,
        "notes": notes,
        "pdf_initiated_at": pdf_initiated_at,
        "backup_initiated_at": backup_initiated_at,
    }


def create_archive(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
    now_utc: datetime | None = None,
) -> dict:
    """Atomically create a non-destructive six-month archive snapshot and AuditLog entry."""
    parsed = _validate_create_archive_payload(payload)
    period_key = parsed["period_key"]
    period_info = resolve_reporting_period(scope="six_month", key=period_key, now_utc=now_utc)
    if not period_info["is_completed"]:
        raise ArchiveValidationError("Only completed six-month periods can be archived.")

    start_utc = period_info["start_utc"]
    end_utc = period_info["end_utc"]

    for attempt in range(3):
        now = utc_now()
        try:
            # Lock Shop row to serialize concurrent archive creation on the same shop
            shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()
            if shop is None:
                db.session.rollback()
                raise ArchiveNotFoundError("Shop not found.")

            existing = db.session.execute(
                select(SixMonthArchive).where(
                    SixMonthArchive.shop_id == shop_id,
                    SixMonthArchive.period_key == period_key,
                )
            ).scalar_one_or_none()
            if existing is not None:
                db.session.rollback()
                raise ArchiveConflictError(f"Period {period_key} has already been archived.")

            core = compute_period_report_core(shop_id=shop_id, period_info=period_info)
            invoice_ids = sorted(
                [inv.id for inv in core["active_invoices"]] + [inv.id for inv in core["returned_invoices"]]
            )
            purchase_ids = list(
                db.session.execute(
                    select(Purchase.id)
                    .where(
                        Purchase.shop_id == shop_id,
                        Purchase.purchased_at >= start_utc,
                        Purchase.purchased_at < end_utc,
                    )
                    .order_by(Purchase.id.asc())
                )
                .scalars()
                .all()
            )
            movement_ids = list(
                db.session.execute(
                    select(StockMovement.id)
                    .where(
                        StockMovement.shop_id == shop_id,
                        StockMovement.occurred_at >= start_utc,
                        StockMovement.occurred_at < end_utc,
                    )
                    .order_by(StockMovement.id.asc())
                )
                .scalars()
                .all()
            )

            record_counts = {
                "products": len(core["products"]),
                "invoices": len(invoice_ids),
                "active_invoices": len(core["active_invoices"]),
                "returned_invoices": len(core["returned_invoices"]),
                "purchases": len(purchase_ids),
                "movements": len(movement_ids),
            }

            archive_code = f"ARC-{period_key}-{uuid.uuid4().hex[:8].upper()}"
            archive = SixMonthArchive(
                shop_id=shop_id,
                archive_code=archive_code,
                period_key=period_key,
                period_label=period_info["label"],
                start_date=start_utc,
                end_date=end_utc,
                archived_at=now,
                archived_by_user_id=actor_user_id,
                archived_by_role=actor_role,
                pdf_initiated_at=parsed["pdf_initiated_at"],
                backup_initiated_at=parsed["backup_initiated_at"],
                notes=parsed["notes"],
                record_counts_json=record_counts,
                totals_json=core["totals"],
                invoice_ids_json=invoice_ids,
                purchase_ids_json=purchase_ids,
                movement_ids_json=movement_ids,
                product_snapshot_json=core["products"],
            )
            db.session.add(archive)
            db.session.flush()

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="six_month_archive_created",
                    entity_type="six_month_archive",
                    entity_id=archive.id,
                    entity_label=archive.period_key,
                    summary=f"Archived six-month period {archive.period_label} ({archive.archive_code})",
                    details_json={
                        "archive_id": archive.id,
                        "archive_code": archive.archive_code,
                        "period_key": archive.period_key,
                        "record_counts": record_counts,
                        "net_sales": core["totals"]["net_sales"],
                        "purchase_total": core["totals"]["purchase_total"],
                    },
                    user_id=actor_user_id,
                    actor_role=actor_role,
                    occurred_at=now,
                )
            )
            db.session.commit()
            return {"archive": serialize_archive(archive, include_snapshots=True)}
        except (ArchiveValidationError, ArchiveNotFoundError, ArchiveConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            raise ArchiveConflictError(f"Period {period_key} has already been archived.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise ArchiveConflictError("Unable to create archive due to concurrent update.")


def _chunked(seq: list[int], size: int = BACKUP_CHUNK_SIZE):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def get_archive_backup(*, shop_id: int, archive_id: int) -> tuple[dict, str]:
    """Build a structured JSON backup for a shop-scoped six-month archive using chunked queries."""
    arc = db.session.execute(
        select(SixMonthArchive).where(SixMonthArchive.id == archive_id, SixMonthArchive.shop_id == shop_id)
    ).scalar_one_or_none()
    if arc is None:
        raise ArchiveNotFoundError("Archive not found.")

    shop = db.session.execute(select(Shop).where(Shop.id == shop_id)).scalar_one_or_none()
    shop_info = {"id": shop_id, "name": shop.name if shop else ""}

    invoices_data: list[dict] = []
    for chunk in _chunked(list(arc.invoice_ids_json or [])):
        rows = (
            db.session.execute(
                select(Invoice)
                .options(selectinload(Invoice.items))
                .where(Invoice.shop_id == shop_id, Invoice.id.in_(chunk))
                .order_by(Invoice.id.asc())
            )
            .scalars()
            .all()
        )
        invoices_data.extend(serialize_invoice(inv, include_cost=True) for inv in rows)

    purchases_data: list[dict] = []
    for chunk in _chunked(list(arc.purchase_ids_json or [])):
        rows = (
            db.session.execute(
                select(Purchase)
                .options(selectinload(Purchase.items))
                .where(Purchase.shop_id == shop_id, Purchase.id.in_(chunk))
                .order_by(Purchase.id.asc())
            )
            .scalars()
            .all()
        )
        purchases_data.extend(serialize_purchase(p) for p in rows)

    movements_data: list[dict] = []
    for chunk in _chunked(list(arc.movement_ids_json or [])):
        rows = (
            db.session.execute(
                select(StockMovement)
                .where(StockMovement.shop_id == shop_id, StockMovement.id.in_(chunk))
                .order_by(StockMovement.id.asc())
            )
            .scalars()
            .all()
        )
        movements_data.extend(serialize_stock_movement(m) for m in rows)

    exported_at = datetime.now(timezone.utc)
    payload = {
        "schema_version": "autoparts-pro-backup-v1",
        "exported_at": exported_at.isoformat(),
        "shop": shop_info,
        "archive": serialize_archive(arc, include_snapshots=False),
        "summary": arc.totals_json or {},
        "record_counts": arc.record_counts_json or {},
        "product_snapshot": arc.product_snapshot_json or [],
        "records": {
            "invoices": invoices_data,
            "purchases": purchases_data,
            "movements": movements_data,
        },
    }
    filename = f"autoparts_backup_{arc.period_key}_{exported_at.strftime('%Y-%m-%d')}.json"
    return payload, filename
