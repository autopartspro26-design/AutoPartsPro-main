import calendar
import csv
import io
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (
    Customer,
    CustomerPayment,
    Invoice,
    InvoiceItem,
    InvoiceReturn,
    InvoiceReturnItem,
    Product,
    Purchase,
    PurchaseItem,
    SixMonthArchive,
    StockMovement,
    Supplier,
)
from app.services.dashboard_service import _local_day_utc_bounds, _resolve_timezone

VALID_REPORT_SCOPES = {"daily", "monthly", "six_month"}
VALID_EXPORT_TYPES = {
    "stock_valuation",
    "low_stock",
    "customer_outstanding",
    "supplier_outstanding",
    "purchases",
    "product_sales",
    "reconciliation",
    "payment_methods",
    "gross_profit",
    "archived_periods",
    "active_sales",
}
VIEWER_DENIED_EXPORT_TYPES = {
    "customer_outstanding",
    "supplier_outstanding",
    "active_sales",
}
CSV_INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class ReportValidationError(ValueError):
    """Raised when report or export query parameters fail validation."""


class ReportPermissionError(PermissionError):
    """Raised when a role is not permitted to access a specific report export."""


def _validate_pagination(page: int, per_page: int) -> tuple[int, int]:
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ReportValidationError("Query parameter 'page' must be an integer >= 1.")
    if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1 or per_page > 100:
        raise ReportValidationError("Query parameter 'per_page' must be an integer between 1 and 100.")
    return page, per_page


def resolve_reporting_period(
    *,
    scope: str = "six_month",
    key: str = "",
    date_from: str = "",
    date_to: str = "",
    now_utc: datetime | None = None,
) -> dict:
    """Resolve local APP_TIMEZONE reporting period into half-open UTC [start_utc, end_utc) bounds."""
    tz = _resolve_timezone()
    ref_utc = now_utc.replace(tzinfo=timezone.utc) if now_utc else datetime.now(timezone.utc)
    local_now = ref_utc.astimezone(tz)
    today_local = local_now.date()

    clean_from = (date_from or "").strip()
    clean_to = (date_to or "").strip()
    if clean_from or clean_to:
        if not (clean_from and clean_to):
            raise ReportValidationError("Both 'date_from' and 'date_to' are required when filtering by custom dates.")
        try:
            start_d = datetime.strptime(clean_from, "%Y-%m-%d").date()
            end_d = datetime.strptime(clean_to, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ReportValidationError("Custom dates must be in YYYY-MM-DD format.") from exc
        if start_d > end_d:
            raise ReportValidationError("'date_from' cannot be after 'date_to'.")
        start_utc, _ = _local_day_utc_bounds(start_d, tz)
        _, end_utc = _local_day_utc_bounds(end_d, tz)
        is_completed = ref_utc.astimezone(timezone.utc).replace(tzinfo=None) >= end_utc
        return {
            "key": f"{start_d.isoformat()}_to_{end_d.isoformat()}",
            "label": f"{start_d.strftime('%d %b %Y')} – {end_d.strftime('%d %b %Y')}",
            "scope": "custom",
            "start_date": start_utc.replace(tzinfo=timezone.utc).isoformat(),
            "end_date": end_utc.replace(tzinfo=timezone.utc).isoformat(),
            "start_utc": start_utc,
            "end_utc": end_utc,
            "is_completed": is_completed,
        }

    clean_scope = (scope or "six_month").strip().lower()
    if clean_scope not in VALID_REPORT_SCOPES:
        raise ReportValidationError("Query parameter 'scope' must be one of: daily, monthly, six_month.")
    clean_key = (key or "").strip()

    if clean_scope == "daily":
        if clean_key:
            try:
                target_d = datetime.strptime(clean_key, "%Y-%m-%d").date()
            except ValueError as exc:
                raise ReportValidationError("Daily 'key' must be in YYYY-MM-DD format.") from exc
        else:
            target_d = today_local
        start_utc, end_utc = _local_day_utc_bounds(target_d, tz)
        resolved_key = target_d.isoformat()
        label = target_d.strftime("%d %b %Y")
    elif clean_scope == "monthly":
        if clean_key:
            m = re.fullmatch(r"(\d{4})-(\d{2})", clean_key)
            if not m:
                raise ReportValidationError("Monthly 'key' must be in YYYY-MM format.")
            yr, mo = int(m.group(1)), int(m.group(2))
            if mo < 1 or mo > 12:
                raise ReportValidationError("Monthly 'key' month must be between 01 and 12.")
        else:
            yr, mo = today_local.year, today_local.month
        last_day = calendar.monthrange(yr, mo)[1]
        start_d = date(yr, mo, 1)
        end_d = date(yr, mo, last_day)
        start_utc, _ = _local_day_utc_bounds(start_d, tz)
        _, end_utc = _local_day_utc_bounds(end_d, tz)
        resolved_key = f"{yr:04d}-{mo:02d}"
        label = start_d.strftime("%B %Y")
    else:
        if clean_key:
            m = re.fullmatch(r"(\d{4})-(H1|H2)", clean_key.upper())
            if not m:
                raise ReportValidationError("Six-month 'key' must be in YYYY-H1 or YYYY-H2 format.")
            yr = int(m.group(1))
            half = m.group(2)
        else:
            yr = today_local.year
            half = "H1" if today_local.month <= 6 else "H2"
        if half == "H1":
            start_d = date(yr, 1, 1)
            end_d = date(yr, 6, 30)
            label = f"Jan – Jun {yr} (H1)"
        else:
            start_d = date(yr, 7, 1)
            end_d = date(yr, 12, 31)
            label = f"Jul – Dec {yr} (H2)"
        start_utc, _ = _local_day_utc_bounds(start_d, tz)
        _, end_utc = _local_day_utc_bounds(end_d, tz)
        resolved_key = f"{yr:04d}-{half}"

    ref_naive_utc = ref_utc.astimezone(timezone.utc).replace(tzinfo=None)
    return {
        "key": resolved_key,
        "label": label,
        "scope": clean_scope,
        "start_date": start_utc.replace(tzinfo=timezone.utc).isoformat(),
        "end_date": end_utc.replace(tzinfo=timezone.utc).isoformat(),
        "start_utc": start_utc,
        "end_utc": end_utc,
        "is_completed": ref_naive_utc >= end_utc,
    }


def compute_period_report_core(*, shop_id: int, period_info: dict) -> dict:
    """Compute full period financials, gross profit, payment breakdown, and product reconciliation."""
    start_utc: datetime = period_info["start_utc"]
    end_utc: datetime = period_info["end_utc"]

    invoices = (
        db.session.execute(
            select(Invoice)
            .options(selectinload(Invoice.items))
            .where(
                Invoice.shop_id == shop_id,
                Invoice.issued_at >= start_utc,
                Invoice.issued_at < end_utc,
            )
            .order_by(Invoice.issued_at.desc(), Invoice.id.desc())
        )
        .scalars()
        .all()
    )

    partial_ids = [inv.id for inv in invoices if inv.return_status == "partial"]
    refunds_by_invoice: dict[int, Decimal] = {}
    returned_qty_by_item: dict[int, int] = {}
    if partial_ids:
        ret_rows = db.session.execute(
            select(
                InvoiceReturn.invoice_id,
                func.coalesce(func.sum(InvoiceReturn.refund_amount), Decimal("0.00")),
            )
            .where(InvoiceReturn.shop_id == shop_id, InvoiceReturn.invoice_id.in_(partial_ids))
            .group_by(InvoiceReturn.invoice_id)
        ).all()
        refunds_by_invoice = {r[0]: Decimal(r[1]).quantize(Decimal("0.01")) for r in ret_rows}

        ret_item_rows = db.session.execute(
            select(
                InvoiceReturnItem.invoice_item_id,
                func.coalesce(func.sum(InvoiceReturnItem.quantity), 0),
            )
            .where(InvoiceReturnItem.shop_id == shop_id, InvoiceReturnItem.invoice_id.in_(partial_ids))
            .group_by(InvoiceReturnItem.invoice_item_id)
        ).all()
        returned_qty_by_item = {r[0]: int(r[1]) for r in ret_item_rows}

    gross_sales = Decimal("0.00")
    returns_total = Decimal("0.00")
    net_sales = Decimal("0.00")
    total_discount = Decimal("0.00")
    total_tax = Decimal("0.00")
    period_net_excl_tax = Decimal("0.00")
    known_cogs = Decimal("0.00")
    known_net_revenue = Decimal("0.00")
    unknown_cost_items_count = 0

    payment_methods: dict[str, Decimal] = {
        "Cash": Decimal("0.00"),
        "UPI": Decimal("0.00"),
        "Card": Decimal("0.00"),
        "Credit": Decimal("0.00"),
    }

    payment_rows = (
        db.session.execute(
            select(
                CustomerPayment.payment_method,
                func.coalesce(func.sum(CustomerPayment.amount), Decimal("0.00")),
            )
            .where(
                CustomerPayment.shop_id == shop_id,
                CustomerPayment.paid_at >= start_utc,
                CustomerPayment.paid_at < end_utc,
            )
            .group_by(CustomerPayment.payment_method)
        )
        .all()
    )
    for raw_method, raw_sum in payment_rows:
        method = raw_method if raw_method in payment_methods else "Cash"
        payment_methods[method] = (
            payment_methods[method] + Decimal(raw_sum or 0)
        ).quantize(Decimal("0.01"))

    billed_qty_by_product: dict[int, int] = {}
    sales_rev_by_product: dict[int, Decimal] = {}
    active_invoices: list[Invoice] = []
    returned_invoices: list[Invoice] = []

    for inv in invoices:
        inv_total = Decimal(inv.total_amount).quantize(Decimal("0.01"))
        gross_sales = (gross_sales + inv_total).quantize(Decimal("0.01"))

        if inv.return_status == "full":
            returned_invoices.append(inv)
            returns_total = (returns_total + inv_total).quantize(Decimal("0.01"))
            continue

        active_invoices.append(inv)
        refunded = refunds_by_invoice.get(inv.id, Decimal("0.00")) if inv.return_status == "partial" else Decimal("0.00")
        if inv.return_status == "partial":
            returns_total = (returns_total + refunded).quantize(Decimal("0.01"))
        net_inv_total = max(Decimal("0.00"), (inv_total - refunded).quantize(Decimal("0.01")))
        net_sales = (net_sales + net_inv_total).quantize(Decimal("0.01"))

        inv_sub_dec = Decimal(inv.subtotal)
        if inv.return_status == "none":
            total_discount = (total_discount + Decimal(inv.discount_amount)).quantize(Decimal("0.01"))
            total_tax = (total_tax + Decimal(inv.tax_amount)).quantize(Decimal("0.01"))
            period_net_excl_tax = (
                period_net_excl_tax + inv_sub_dec - Decimal(inv.discount_amount)
            ).quantize(Decimal("0.01"))
        else:
            # Allocate discount & tax proportionally to remaining non-returned item subtotal
            rem_sub = Decimal("0.00")
            for item in inv.items:
                ret_qty = returned_qty_by_item.get(item.id, 0)
                net_qty = max(0, int(item.quantity) - ret_qty)
                if net_qty > 0 and item.quantity > 0:
                    rem_sub += (Decimal(item.line_total) * Decimal(net_qty)) / Decimal(item.quantity)
            ratio = (rem_sub / inv_sub_dec) if inv_sub_dec > Decimal("0.00") else Decimal("0.00")
            total_discount = (
                total_discount + (Decimal(inv.discount_amount) * ratio).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            ).quantize(Decimal("0.01"))
            total_tax = (
                total_tax + (Decimal(inv.tax_amount) * ratio).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            ).quantize(Decimal("0.01"))

        for item in inv.items:
            ret_qty = returned_qty_by_item.get(item.id, 0) if inv.return_status == "partial" else 0
            net_qty = max(0, int(item.quantity) - ret_qty)
            if net_qty == 0:
                continue

            if inv_sub_dec > Decimal("0.00"):
                discount_factor = (inv_sub_dec - Decimal(inv.discount_amount)) / inv_sub_dec
                item_net_excl_tax = (
                    Decimal(item.line_total) * discount_factor * (Decimal(net_qty) / Decimal(item.quantity))
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                item_net_excl_tax = Decimal("0.00")

            if inv.return_status == "partial":
                period_net_excl_tax = (period_net_excl_tax + item_net_excl_tax).quantize(Decimal("0.01"))

            if item.cost_price_snapshot is None:
                unknown_cost_items_count += 1
            else:
                known_cogs = (known_cogs + Decimal(item.cost_price_snapshot) * net_qty).quantize(Decimal("0.01"))
                known_net_revenue = (known_net_revenue + item_net_excl_tax).quantize(Decimal("0.01"))

            billed_qty_by_product[item.product_id] = billed_qty_by_product.get(item.product_id, 0) + net_qty
            sales_rev_by_product[item.product_id] = (
                sales_rev_by_product.get(item.product_id, Decimal("0.00")) + item_net_excl_tax
            ).quantize(Decimal("0.01"))

    if unknown_cost_items_count == 0:
        known_gross_profit = (period_net_excl_tax - known_cogs).quantize(Decimal("0.01"))
    else:
        known_gross_profit = (known_net_revenue - known_cogs).quantize(Decimal("0.01"))

    purchase_total = Decimal(
        db.session.execute(
            select(func.coalesce(func.sum(Purchase.total_amount), Decimal("0.00"))).where(
                Purchase.shop_id == shop_id,
                Purchase.purchased_at >= start_utc,
                Purchase.purchased_at < end_utc,
            )
        ).scalar_one()
    ).quantize(Decimal("0.01"))

    # Product-wise reconciliation via SQL aggregations
    has_movement = exists(
        select(StockMovement.id).where(
            StockMovement.shop_id == shop_id,
            StockMovement.product_id == Product.id,
        )
    )
    candidate_products = (
        db.session.execute(
            select(Product)
            .where(
                Product.shop_id == shop_id,
                or_(Product.is_active.is_(True), Product.stock != 0, has_movement),
            )
            .order_by(Product.id.asc())
        )
        .scalars()
        .all()
    )

    post_period_rows = db.session.execute(
        select(
            StockMovement.product_id,
            func.coalesce(func.sum(StockMovement.quantity), 0),
        )
        .where(
            StockMovement.shop_id == shop_id,
            StockMovement.occurred_at >= end_utc,
        )
        .group_by(StockMovement.product_id)
    ).all()
    post_net_by_prod = {r[0]: int(r[1]) for r in post_period_rows}

    period_mov_rows = db.session.execute(
        select(
            StockMovement.product_id,
            StockMovement.movement_kind,
            func.coalesce(func.sum(StockMovement.quantity), 0),
        )
        .where(
            StockMovement.shop_id == shop_id,
            StockMovement.occurred_at >= start_utc,
            StockMovement.occurred_at < end_utc,
        )
        .group_by(StockMovement.product_id, StockMovement.movement_kind)
    ).all()
    mov_buckets_by_prod: dict[int, dict[str, int]] = {}
    for prod_id, kind, qty_sum in period_mov_rows:
        mov_buckets_by_prod.setdefault(prod_id, {})[kind] = int(qty_sum)

    pur_val_rows = db.session.execute(
        select(
            PurchaseItem.product_id,
            func.coalesce(func.sum(PurchaseItem.line_total), Decimal("0.00")),
        )
        .join(Purchase, (Purchase.id == PurchaseItem.purchase_id) & (Purchase.shop_id == PurchaseItem.shop_id))
        .where(
            Purchase.shop_id == shop_id,
            Purchase.purchased_at >= start_utc,
            Purchase.purchased_at < end_utc,
        )
        .group_by(PurchaseItem.product_id)
    ).all()
    purchase_val_by_prod = {r[0]: Decimal(r[1]).quantize(Decimal("0.01")) for r in pur_val_rows}

    product_rows: list[dict] = []
    opening_units_total = 0
    incoming_units_total = 0
    outgoing_units_total = 0
    closing_units_total = 0
    closing_valuation_total = Decimal("0.00")

    for prod in candidate_products:
        closing_stock = int(prod.stock) - post_net_by_prod.get(prod.id, 0)
        buckets = mov_buckets_by_prod.get(prod.id, {})

        inc_purchases = max(0, buckets.get("purchase", 0))
        inc_restocks = max(0, buckets.get("restock", 0))
        inc_returns = max(0, buckets.get("return", 0))
        inc_other = max(0, buckets.get("adjustment_in", 0)) + max(0, buckets.get("initial", 0))
        out_sales = abs(buckets.get("sale", 0))
        out_adjustments = abs(buckets.get("adjustment_out", 0))

        inc_total = inc_purchases + inc_restocks + inc_returns + inc_other
        out_total = out_sales + out_adjustments
        opening_stock = closing_stock - (inc_total - out_total)
        closing_val = (Decimal(max(0, closing_stock)) * Decimal(prod.cost_price)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        opening_units_total += opening_stock
        incoming_units_total += inc_total
        outgoing_units_total += out_total
        closing_units_total += closing_stock
        closing_valuation_total = (closing_valuation_total + closing_val).quantize(Decimal("0.01"))

        product_rows.append(
            {
                "product_id": prod.id,
                "name": prod.name,
                "sku": prod.sku,
                "category": prod.category,
                "brand": prod.brand,
                "rack": prod.rack_location,
                "cost_price": f"{Decimal(prod.cost_price):.2f}",
                "selling_price": f"{Decimal(prod.selling_price):.2f}",
                "opening_stock": opening_stock,
                "incoming_purchases": inc_purchases,
                "incoming_restocks": inc_restocks,
                "incoming_returns": inc_returns,
                "incoming_other": inc_other,
                "incoming_total": inc_total,
                "outgoing_sales": out_sales,
                "outgoing_adjustments": out_adjustments,
                "outgoing_total": out_total,
                "closing_stock": closing_stock,
                "billed_qty": billed_qty_by_product.get(prod.id, 0),
                "sales_revenue": f"{sales_rev_by_product.get(prod.id, Decimal('0.00')):.2f}",
                "purchase_value": f"{purchase_val_by_prod.get(prod.id, Decimal('0.00')):.2f}",
                "closing_valuation": f"{closing_val:.2f}",
            }
        )

    return {
        "period": {
            "key": period_info["key"],
            "label": period_info["label"],
            "scope": period_info["scope"],
            "start_date": period_info["start_date"],
            "end_date": period_info["end_date"],
            "is_completed": period_info["is_completed"],
        },
        "totals": {
            "opening_units": opening_units_total,
            "incoming_units": incoming_units_total,
            "outgoing_units": outgoing_units_total,
            "closing_units": closing_units_total,
            "gross_sales": f"{gross_sales:.2f}",
            "returns_total": f"{returns_total:.2f}",
            "net_sales": f"{net_sales:.2f}",
            "total_discount": f"{total_discount:.2f}",
            "total_tax": f"{total_tax:.2f}",
            "purchase_total": f"{purchase_total:.2f}",
            "net_sales_excl_tax": f"{period_net_excl_tax:.2f}",
            "known_cogs": f"{known_cogs:.2f}",
            "known_gross_profit": f"{known_gross_profit:.2f}",
            "unknown_cost_items_count": unknown_cost_items_count,
            "is_complete": unknown_cost_items_count == 0,
            "closing_valuation": f"{closing_valuation_total:.2f}",
        },
        "payment_methods": {k: f"{v:.2f}" for k, v in payment_methods.items()},
        "products": product_rows,
        "active_invoices": active_invoices,
        "returned_invoices": returned_invoices,
    }


def get_period_report(
    *,
    shop_id: int,
    scope: str = "six_month",
    key: str = "",
    date_from: str = "",
    date_to: str = "",
    page: int = 1,
    per_page: int = 50,
    now_utc: datetime | None = None,
) -> dict:
    """Return period summary, payment breakdown, existing archive metadata, and paginated product reconciliation."""
    safe_page, safe_per_page = _validate_pagination(page, per_page)
    period_info = resolve_reporting_period(
        scope=scope,
        key=key,
        date_from=date_from,
        date_to=date_to,
        now_utc=now_utc,
    )
    core = compute_period_report_core(shop_id=shop_id, period_info=period_info)

    all_products = core["products"]
    total_products = len(all_products)
    pages = (total_products + safe_per_page - 1) // safe_per_page if total_products > 0 else 0
    offset = (safe_page - 1) * safe_per_page
    paginated_products = all_products[offset : offset + safe_per_page]

    existing_archive = None
    if period_info["scope"] == "six_month":
        arc = db.session.execute(
            select(SixMonthArchive).where(
                SixMonthArchive.shop_id == shop_id,
                SixMonthArchive.period_key == period_info["key"],
            )
        ).scalar_one_or_none()
        if arc is not None:
            existing_archive = {
                "id": arc.id,
                "archive_code": arc.archive_code,
                "period_key": arc.period_key,
                "period_label": arc.period_label,
                "archived_at": arc.archived_at.isoformat() if arc.archived_at else None,
            }

    return {
        "period": core["period"],
        "totals": core["totals"],
        "payment_methods": core["payment_methods"],
        "counts": {
            "active_invoices": len(core["active_invoices"]),
            "returned_invoices": len(core["returned_invoices"]),
        },
        "existing_archive": existing_archive,
        "reconciliation": {
            "items": paginated_products,
            "pagination": {
                "page": safe_page,
                "per_page": safe_per_page,
                "total": total_products,
                "pages": pages,
            },
        },
    }


_NEGATIVE_NUMBER_RE = re.compile(r"^-\d+(?:\.\d+)?$")


def _sanitize_csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return str(value)
    text = str(value)
    if not text:
        return ""
    if _NEGATIVE_NUMBER_RE.fullmatch(text):
        return text
    stripped = text.lstrip(" \t\r")
    if text[0] in CSV_INJECTION_PREFIXES or (stripped and stripped[0] in CSV_INJECTION_PREFIXES):
        return f"'{text}"
    return text


def _build_csv_bytes(headers: list[str], rows: list[list[object]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([_sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([_sanitize_csv_cell(cell) for cell in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_report_csv(
    *,
    shop_id: int,
    actor_role: str,
    export_type: str,
    scope: str = "six_month",
    key: str = "",
    date_from: str = "",
    date_to: str = "",
    now_utc: datetime | None = None,
) -> tuple[bytes, str]:
    """Build a UTF-8 BOM CSV export with formula-injection protection and role restrictions."""
    clean_type = (export_type or "").strip().lower()
    if clean_type not in VALID_EXPORT_TYPES:
        raise ReportValidationError(
            f"Query parameter 'type' must be one of: {', '.join(sorted(VALID_EXPORT_TYPES))}."
        )
    if actor_role == "Viewer" and clean_type in VIEWER_DENIED_EXPORT_TYPES:
        raise ReportPermissionError("Insufficient permissions for this export type.")

    period_info = resolve_reporting_period(
        scope=scope,
        key=key,
        date_from=date_from,
        date_to=date_to,
        now_utc=now_utc,
    )
    start_utc = period_info["start_utc"]
    end_utc = period_info["end_utc"]
    filename = f"{clean_type}_{period_info['key']}.csv"

    if clean_type in ("stock_valuation", "low_stock"):
        stmt = select(Product).where(Product.shop_id == shop_id, Product.is_active.is_(True))
        if clean_type == "low_stock":
            stmt = stmt.where(Product.stock > 0, Product.stock <= Product.min_stock)
        products = db.session.execute(stmt.order_by(Product.id.asc())).scalars().all()
        headers = ["Product", "SKU", "Category", "Stock", "Cost", "TotalValue"]
        rows = [
            [
                p.name,
                p.sku,
                p.category,
                p.stock,
                f"{Decimal(p.cost_price):.2f}",
                f"{(Decimal(p.stock) * Decimal(p.cost_price)).quantize(Decimal('0.01')):.2f}",
            ]
            for p in products
        ]
        return _build_csv_bytes(headers, rows), filename

    if clean_type == "customer_outstanding":
        customers = (
            db.session.execute(
                select(Customer)
                .where(Customer.shop_id == shop_id, Customer.is_active.is_(True))
                .order_by(Customer.id.asc())
            )
            .scalars()
            .all()
        )
        headers = ["Customer", "Phone", "BalanceDue"]
        rows = [[c.name, c.phone, f"{Decimal(c.balance):.2f}"] for c in customers]
        return _build_csv_bytes(headers, rows), filename

    if clean_type == "supplier_outstanding":
        suppliers = (
            db.session.execute(
                select(Supplier)
                .where(Supplier.shop_id == shop_id, Supplier.is_active.is_(True))
                .order_by(Supplier.id.asc())
            )
            .scalars()
            .all()
        )
        headers = ["Supplier", "Phone", "BalancePayable"]
        rows = [[s.name, s.phone, f"{Decimal(s.balance):.2f}"] for s in suppliers]
        return _build_csv_bytes(headers, rows), filename

    if clean_type == "purchases":
        purchases = (
            db.session.execute(
                select(Purchase)
                .options(selectinload(Purchase.items))
                .where(
                    Purchase.shop_id == shop_id,
                    Purchase.purchased_at >= start_utc,
                    Purchase.purchased_at < end_utc,
                )
                .order_by(Purchase.purchased_at.desc(), Purchase.id.desc())
            )
            .scalars()
            .all()
        )
        headers = ["PurchaseNumber", "Supplier", "Items", "TotalQuantity", "Total", "Date"]
        rows = [
            [
                p.purchase_number,
                p.supplier_name,
                "; ".join(f"{it.product_name_snapshot} x{it.quantity}" for it in p.items),
                sum(it.quantity for it in p.items),
                f"{Decimal(p.total_amount):.2f}",
                p.purchased_at.isoformat() if p.purchased_at else "",
            ]
            for p in purchases
        ]
        return _build_csv_bytes(headers, rows), filename

    if clean_type == "archived_periods":
        archives = (
            db.session.execute(
                select(SixMonthArchive)
                .where(SixMonthArchive.shop_id == shop_id)
                .order_by(SixMonthArchive.period_key.desc(), SixMonthArchive.id.desc())
            )
            .scalars()
            .all()
        )
        headers = [
            "ArchiveCode",
            "Period",
            "ArchivedAt",
            "ArchivedByRole",
            "OpeningUnits",
            "IncomingUnits",
            "OutgoingUnits",
            "ClosingUnits",
            "NetSales",
            "Purchases",
        ]
        rows = [
            [
                a.archive_code,
                a.period_label,
                a.archived_at.isoformat() if a.archived_at else "",
                a.archived_by_role,
                (a.totals_json or {}).get("opening_units", 0),
                (a.totals_json or {}).get("incoming_units", 0),
                (a.totals_json or {}).get("outgoing_units", 0),
                (a.totals_json or {}).get("closing_units", 0),
                (a.totals_json or {}).get("net_sales", "0.00"),
                (a.totals_json or {}).get("purchase_total", "0.00"),
            ]
            for a in archives
        ]
        return _build_csv_bytes(headers, rows), "archived_six_month_periods.csv"

    core = compute_period_report_core(shop_id=shop_id, period_info=period_info)

    if clean_type == "product_sales":
        headers = ["Product", "SKU", "UnitsSold", "SalesRevenue", "ClosingStock"]
        rows = [
            [p["name"], p["sku"], p["billed_qty"], p["sales_revenue"], p["closing_stock"]]
            for p in core["products"]
        ]
        return _build_csv_bytes(headers, rows), filename

    if clean_type == "reconciliation":
        headers = [
            "Product",
            "SKU",
            "Category",
            "OpeningStock",
            "IncomingPurchases",
            "IncomingRestocks",
            "IncomingReturns",
            "IncomingOther",
            "TotalIncoming",
            "OutgoingSales",
            "OutgoingAdjustments",
            "TotalOutgoing",
            "ClosingStock",
            "ClosingValuation",
        ]
        rows = [
            [
                p["name"],
                p["sku"],
                p["category"],
                p["opening_stock"],
                p["incoming_purchases"],
                p["incoming_restocks"],
                p["incoming_returns"],
                p["incoming_other"],
                p["incoming_total"],
                p["outgoing_sales"],
                p["outgoing_adjustments"],
                p["outgoing_total"],
                p["closing_stock"],
                p["closing_valuation"],
            ]
            for p in core["products"]
        ]
        return _build_csv_bytes(headers, rows), filename

    if clean_type == "payment_methods":
        headers = ["Method", "AmountCollected"]
        rows = [[m, core["payment_methods"][m]] for m in ("Cash", "UPI", "Card", "Credit")]
        return _build_csv_bytes(headers, rows), filename

    if clean_type == "gross_profit":
        t = core["totals"]
        headers = [
            "Period",
            "NetSales",
            "Returns",
            "Purchases",
            "KnownGrossProfit",
            "UnknownCostItemsCount",
        ]
        rows = [
            [
                core["period"]["label"],
                t["net_sales"],
                t["returns_total"],
                t["purchase_total"],
                t["known_gross_profit"],
                t["unknown_cost_items_count"],
            ]
        ]
        return _build_csv_bytes(headers, rows), filename

    # active_sales
    headers = [
        "InvoiceNumber",
        "Customer",
        "Date",
        "PaymentMethod",
        "ReturnStatus",
        "Subtotal",
        "Discount",
        "Tax",
        "Total",
        "Paid",
    ]
    rows = [
        [
            inv.invoice_number,
            inv.customer_name,
            inv.issued_at.isoformat() if inv.issued_at else "",
            inv.payment_method,
            inv.return_status,
            f"{Decimal(inv.subtotal):.2f}",
            f"{Decimal(inv.discount_amount):.2f}",
            f"{Decimal(inv.tax_amount):.2f}",
            f"{Decimal(inv.total_amount):.2f}",
            f"{Decimal(inv.paid_amount):.2f}",
        ]
        for inv in core["active_invoices"]
    ]
    return _build_csv_bytes(headers, rows), filename
