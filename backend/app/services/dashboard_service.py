from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app
from sqlalchemy import case, func, select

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
from app.services.activity_service import serialize_activity_log
from app.services.inventory_service import serialize_stock_movement

VALID_DASHBOARD_PERIODS = {"today", "yesterday", "week"}


class DashboardValidationError(ValueError):
    """Raised when dashboard query parameters fail validation."""


class TimezoneConfigurationError(RuntimeError):
    """Raised when configured APP_TIMEZONE is invalid or timezone data is unavailable."""


def _resolve_timezone():
    tz_name = str(current_app.config.get("APP_TIMEZONE", "UTC") or "").strip()
    if not tz_name:
        raise TimezoneConfigurationError("APP_TIMEZONE must be configured with a valid IANA timezone.")
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise TimezoneConfigurationError(
            f"Configured APP_TIMEZONE '{tz_name}' is invalid or timezone data is unavailable."
        ) from exc


def _local_day_utc_bounds(local_date, tz) -> tuple[datetime, datetime]:
    local_start = datetime.combine(local_date, time.min, tzinfo=tz)
    local_end = local_start + timedelta(days=1)
    start_utc = local_start.astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = local_end.astimezone(timezone.utc).replace(tzinfo=None)
    return start_utc, end_utc


def get_dashboard_summary(*, shop_id: int, period: str = "today", now_utc: datetime | None = None) -> dict:
    """Compute shop-scoped dashboard KPIs, period metrics, 7-day series, and recent activity."""
    clean_period = (period or "today").strip().lower()
    if clean_period not in VALID_DASHBOARD_PERIODS:
        raise DashboardValidationError("Query parameter 'period' must be one of: today, yesterday, week.")

    tz = _resolve_timezone()
    ref_utc = now_utc.replace(tzinfo=timezone.utc) if now_utc else datetime.now(timezone.utc)
    local_now = ref_utc.astimezone(tz)
    today_local = local_now.date()

    today_start, today_end = _local_day_utc_bounds(today_local, tz)
    yesterday_start, yesterday_end = _local_day_utc_bounds(today_local - timedelta(days=1), tz)
    week_start, _ = _local_day_utc_bounds(today_local - timedelta(days=6), tz)

    month_start_local = today_local.replace(day=1)
    if month_start_local.month == 12:
        next_month_local = month_start_local.replace(year=month_start_local.year + 1, month=1)
    else:
        next_month_local = month_start_local.replace(month=month_start_local.month + 1)
    month_start_utc, _ = _local_day_utc_bounds(month_start_local, tz)
    month_end_utc, _ = _local_day_utc_bounds(next_month_local, tz)

    # Load bounded active/returned invoices from the earliest needed boundary (min of month_start, week_start, yesterday_start)
    earliest_utc = min(month_start_utc, week_start, yesterday_start)
    latest_utc = max(month_end_utc, today_end)
    bounded_invoices = (
        db.session.execute(
            select(Invoice).where(
                Invoice.shop_id == shop_id,
                Invoice.issued_at >= earliest_utc,
                Invoice.issued_at < latest_utc,
            )
        )
        .scalars()
        .all()
    )

    partial_ids = [inv.id for inv in bounded_invoices if inv.return_status == "partial"]
    refunds_by_invoice: dict[int, Decimal] = {}
    returned_qty_by_item: dict[int, int] = {}
    if partial_ids:
        ret_rows = db.session.execute(
            select(
                InvoiceReturn.invoice_id,
                func.coalesce(func.sum(InvoiceReturn.refund_amount), Decimal("0.00")),
            )
            .where(
                InvoiceReturn.shop_id == shop_id,
                InvoiceReturn.invoice_id.in_(partial_ids),
            )
            .group_by(InvoiceReturn.invoice_id)
        ).all()
        refunds_by_invoice = {r[0]: Decimal(r[1]).quantize(Decimal("0.01")) for r in ret_rows}

        ret_item_rows = db.session.execute(
            select(
                InvoiceReturnItem.invoice_item_id,
                func.coalesce(func.sum(InvoiceReturnItem.quantity), 0),
            )
            .where(
                InvoiceReturnItem.shop_id == shop_id,
                InvoiceReturnItem.invoice_id.in_(partial_ids),
            )
            .group_by(InvoiceReturnItem.invoice_item_id)
        ).all()
        returned_qty_by_item = {r[0]: int(r[1]) for r in ret_item_rows}

    def _net_invoice_total(inv: Invoice) -> Decimal:
        refunded = refunds_by_invoice.get(inv.id, Decimal("0.00"))
        return max(Decimal("0.00"), (Decimal(inv.total_amount) - refunded).quantize(Decimal("0.01")))

    # 1. Daily Sales (non-returned invoices today, net of partial refunds)
    daily_active = [
        inv
        for inv in bounded_invoices
        if inv.return_status != "full" and today_start <= inv.issued_at < today_end
    ]
    daily_count = len(daily_active)
    daily_total = sum((_net_invoice_total(inv) for inv in daily_active), Decimal("0.00")).quantize(Decimal("0.01"))

    # 2. Monthly Sales (active vs returned counts + active sales total net of partial refunds)
    month_invs = [inv for inv in bounded_invoices if month_start_utc <= inv.issued_at < month_end_utc]
    monthly_active = [inv for inv in month_invs if inv.return_status != "full"]
    monthly_returned_count = sum(1 for inv in month_invs if inv.return_status == "full")
    monthly_total = sum((_net_invoice_total(inv) for inv in monthly_active), Decimal("0.00")).quantize(Decimal("0.01"))

    # 3. Products & Stock Valuation (active products)
    prod_row = db.session.execute(
        select(
            func.count(Product.id),
            func.coalesce(func.sum(Product.stock), 0),
            func.coalesce(func.sum(Product.stock * Product.cost_price), Decimal("0.00")),
            func.coalesce(
                func.sum(case(((Product.stock > 0) & (Product.stock <= Product.min_stock), 1), else_=0)),
                0,
            ),
            func.coalesce(func.sum(case((Product.stock == 0, 1), else_=0)), 0),
        ).where(
            Product.shop_id == shop_id,
            Product.is_active.is_(True),
        )
    ).one()

    # 4. Customer Outstanding (active customers with balance > 0)
    cust_row = db.session.execute(
        select(
            func.count(Customer.id),
            func.coalesce(func.sum(Customer.balance), Decimal("0.00")),
        ).where(
            Customer.shop_id == shop_id,
            Customer.is_active.is_(True),
            Customer.balance > Decimal("0.00"),
        )
    ).one()

    # 5. Selected Period Metrics
    if clean_period == "today":
        p_start, p_end = today_start, today_end
    elif clean_period == "yesterday":
        p_start, p_end = yesterday_start, yesterday_end
    else:
        p_start, p_end = week_start, today_end

    period_active = [
        inv
        for inv in bounded_invoices
        if inv.return_status != "full" and p_start <= inv.issued_at < p_end
    ]
    period_active_ids = [inv.id for inv in period_active]
    period_revenue = sum((_net_invoice_total(inv) for inv in period_active), Decimal("0.00")).quantize(Decimal("0.01"))

    period_items: list[tuple[InvoiceItem, Invoice]] = []
    if period_active_ids:
        raw_item_rows = db.session.execute(
            select(InvoiceItem, Invoice)
            .join(Invoice, (Invoice.id == InvoiceItem.invoice_id) & (Invoice.shop_id == InvoiceItem.shop_id))
            .where(
                InvoiceItem.shop_id == shop_id,
                InvoiceItem.invoice_id.in_(period_active_ids),
            )
        ).all()
        period_items = [(row[0], row[1]) for row in raw_item_rows]

    # Net sales excl tax & Historical Gross Profit (never substitute Product.cost_price for NULL snapshots)
    period_net_excl_tax = Decimal("0.00")
    for inv in period_active:
        if inv.return_status == "none":
            period_net_excl_tax = (
                period_net_excl_tax + Decimal(inv.subtotal) - Decimal(inv.discount_amount)
            ).quantize(Decimal("0.01"))

    known_cogs = Decimal("0.00")
    known_net_revenue = Decimal("0.00")
    unknown_cost_items_count = 0
    product_sales_agg: dict[int, dict[str, object]] = {}

    for item, inv in period_items:
        ret_qty = returned_qty_by_item.get(item.id, 0) if inv.return_status == "partial" else 0
        net_qty = max(0, int(item.quantity) - ret_qty)
        if net_qty == 0:
            continue

        inv_sub_dec = Decimal(inv.subtotal)
        if inv_sub_dec > Decimal("0.00"):
            factor = (inv_sub_dec - Decimal(inv.discount_amount)) / inv_sub_dec
            item_net_excl_tax = (
                Decimal(item.line_total) * factor * (Decimal(net_qty) / Decimal(item.quantity))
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

        # Top products aggregation (net of returned quantities)
        net_line_rev = (
            Decimal(item.line_total) * (Decimal(net_qty) / Decimal(item.quantity))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        agg = product_sales_agg.get(item.product_id)
        if agg is None:
            product_sales_agg[item.product_id] = {
                "product_id": item.product_id,
                "product_name": item.product_name_snapshot,
                "sku": item.sku_snapshot,
                "units_sold": net_qty,
                "revenue": net_line_rev,
            }
        else:
            agg["units_sold"] = int(agg["units_sold"]) + net_qty
            agg["revenue"] = (Decimal(agg["revenue"]) + net_line_rev).quantize(Decimal("0.01"))

    if unknown_cost_items_count == 0:
        known_gross_profit = (period_net_excl_tax - known_cogs).quantize(Decimal("0.01"))
    else:
        known_gross_profit = (known_net_revenue - known_cogs).quantize(Decimal("0.01"))

    top_products_sorted = sorted(
        product_sales_agg.values(),
        key=lambda r: (-int(r["units_sold"]), int(r["product_id"])),
    )[:4]

    # 7-day daily sales series (net of partial refunds)
    daily_buckets: dict[str, Decimal] = {}
    for offset in range(7):
        d = today_local - timedelta(days=6 - offset)
        daily_buckets[d.isoformat()] = Decimal("0.00")
    for inv in bounded_invoices:
        if inv.return_status == "full" or inv.issued_at is None:
            continue
        if not (week_start <= inv.issued_at < today_end):
            continue
        local_d = inv.issued_at.replace(tzinfo=timezone.utc).astimezone(tz).date().isoformat()
        if local_d in daily_buckets:
            daily_buckets[local_d] = (daily_buckets[local_d] + _net_invoice_total(inv)).quantize(Decimal("0.01"))

    seven_day_series = [
        {"date": d_iso, "sales_total": f"{val:.2f}"}
        for d_iso, val in daily_buckets.items()
    ]

    # 6. Recent Activity
    recent_movements = (
        db.session.execute(
            select(StockMovement)
            .where(StockMovement.shop_id == shop_id)
            .order_by(StockMovement.occurred_at.desc(), StockMovement.id.desc())
            .limit(6)
        )
        .scalars()
        .all()
    )
    recent_audits = (
        db.session.execute(
            select(AuditLog)
            .where(AuditLog.shop_id == shop_id)
            .order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
            .limit(6)
        )
        .scalars()
        .all()
    )

    low_below_min = int(prod_row[3] or 0)
    out_of_stock = int(prod_row[4] or 0)
    return {
        "daily_sales": {
            "invoice_count": daily_count,
            "total": f"{daily_total:.2f}",
        },
        "monthly_sales": {
            "active_invoice_count": len(monthly_active),
            "returned_invoice_count": monthly_returned_count,
            "total": f"{monthly_total:.2f}",
        },
        "products": {
            "active_count": int(prod_row[0] or 0),
            "total_stock_units": int(prod_row[1] or 0),
            "stock_valuation": f"{Decimal(prod_row[2]).quantize(Decimal('0.01')):.2f}",
            "low_stock_count": low_below_min,
            "out_of_stock_count": out_of_stock,
            "low_and_out_count": low_below_min + out_of_stock,
        },
        "customer_outstanding": {
            "accounts_due": int(cust_row[0] or 0),
            "total": f"{Decimal(cust_row[1]).quantize(Decimal('0.01')):.2f}",
        },
        "period_metrics": {
            "period": clean_period,
            "revenue": f"{period_revenue:.2f}",
            "gross_profit": {
                "net_sales_excl_tax": f"{period_net_excl_tax:.2f}",
                "known_cogs": f"{known_cogs:.2f}",
                "known_gross_profit": f"{known_gross_profit:.2f}",
                "unknown_cost_items_count": unknown_cost_items_count,
                "is_complete": unknown_cost_items_count == 0,
            },
            "top_products": [
                {
                    "product_id": r["product_id"],
                    "product_name": r["product_name"],
                    "sku": r["sku"],
                    "units_sold": int(r["units_sold"]),
                    "revenue": f"{Decimal(r['revenue']):.2f}",
                }
                for r in top_products_sorted
            ],
            "seven_day_series": seven_day_series,
        },
        "recent_activity": {
            "stock_movements": [serialize_stock_movement(m) for m in recent_movements],
            "audit_events": [serialize_activity_log(a) for a in recent_audits],
        },
    }
