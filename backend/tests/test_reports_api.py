from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import event

from app import create_app
from app.extensions import db
from app.models import Customer, Invoice, InvoiceItem, Product, Shop, ShopStaff, Supplier, User
from app.services import create_access_token, get_test_outbox
from app.services.reports_service import get_period_report


@pytest.fixture()
def api_app():
    app = create_app(
        "testing",
        config_overrides={
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
            "SECRET_KEY": "test-app-secret-key-at-least-32-bytes-long",
            "APP_TIMEZONE": "Asia/Kolkata",
        },
    )
    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _fk(conn, _rec):
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def _create_shop_with_roles(app, *, email="rep@shop.local", shop_name="Report Spares"):
    client = app.test_client()
    assert (
        client.post(
            "/api/auth/register",
            json={
                "shop_name": shop_name,
                "full_name": "Shop Owner",
                "email": email,
                "password": "StrongPassword!123",
            },
        ).status_code
        == 202
    )
    token = get_test_outbox()[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": token}).status_code == 200

    with app.app_context():
        owner = db.session.query(User).filter_by(email=email).one()
        shop = db.session.query(Shop).filter_by(owner_user_id=owner.id).one()

        def _mk_user(suffix, role_name):
            u = User(
                full_name=role_name,
                email=f"{suffix}_{email}",
                password_hash=owner.password_hash,
                is_active=True,
                is_verified=True,
                token_version=1,
            )
            db.session.add(u)
            db.session.flush()
            db.session.add(ShopStaff(shop_id=shop.id, user_id=u.id, display_name=role_name, role=role_name, is_active=True))
            return u

        admin_u = _mk_user("adm", "Admin")
        billing_u = _mk_user("bill", "Billing Staff")
        viewer_u = _mk_user("view", "Viewer")
        db.session.commit()

        def _hdr(u):
            return {"Authorization": f"Bearer {create_access_token(user_id=u.id, shop_id=shop.id, token_version=u.token_version)}"}

        return {
            "shop": shop,
            "owner_h": _hdr(owner),
            "admin_h": _hdr(admin_u),
            "billing_h": _hdr(billing_u),
            "viewer_h": _hdr(viewer_u),
        }


def test_period_reports_reconciliation_partial_returns_null_cost_and_timezone(api_app, monkeypatch):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="ra@shop.local", shop_name="Alpha Reports")
    shop_b = _create_shop_with_roles(api_app, email="rb@shop.local", shop_name="Beta Reports")

    # Products including CSV-injection-style names for later export test
    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={
            "name": "=SUM(A1:A2)",
            "sku": "SKU-1",
            "barcode": "BC-1",
            "category": "Brakes",
            "cost_price": "50.00",
            "selling_price": "100.00",
            "stock": 10,
            "min_stock": 2,
        },
    ).get_json()["product"]
    p2 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={
            "name": "+Filter",
            "sku": "SKU-2",
            "barcode": "BC-2",
            "category": "Engine",
            "cost_price": "20.00",
            "selling_price": "40.00",
            "stock": 2,
            "min_stock": 5,
        },
    ).get_json()["product"]

    # Shop B product & invoice (must never leak into Shop A)
    pb = client.post(
        "/api/products",
        headers=shop_b["owner_h"],
        json={"name": "Shop B Part", "sku": "SB-1", "barcode": "SBC-1", "cost_price": "10.00", "selling_price": "90.00", "stock": 50},
    ).get_json()["product"]
    client.post(
        "/api/invoices",
        headers=shop_b["owner_h"],
        json={"payment_method": "Cash", "items": [{"product_id": pb["id"], "quantity": 5}]},
    )

    sup = client.post("/api/suppliers", headers=shop_a["owner_h"], json={"name": "-BadSupplier", "phone": "9000011111"}).get_json()["supplier"]
    cust = client.post("/api/customers", headers=shop_a["owner_h"], json={"name": "@Customer", "phone": "9000022222"}).get_json()["customer"]

    # Purchase +5 of p1 -> cost 250.00, p1 stock becomes 15
    assert (
        client.post(
            "/api/purchases",
            headers=shop_a["owner_h"],
            json={"supplier_id": sup["id"], "items": [{"product_id": p1["id"], "quantity": 5}]},
        ).status_code
        == 201
    )

    # Stock adjustment +2 on p2 -> p2 stock becomes 4 (no longer low) -> -3 on p2 -> stock becomes 1 (low)
    assert (
        client.post(
            "/api/inventory/adjustments",
            headers=shop_a["owner_h"],
            json={"product_id": p2["id"], "quantity": 2, "reason": "Manual count"},
        ).status_code
        == 201
    )

    # Invoice 1 (10% discount, Cash): p1 qty 4 (400.00) -> discount 40.00, tax round(360*0.18)=65, total 425.00
    inv1 = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={
            "customer_id": cust["id"],
            "discount_percent": 10,
            "payment_method": "Cash",
            "items": [{"product_id": p1["id"], "quantity": 4}],
        },
    ).get_json()["invoice"]

    # Partial return 1 unit of p1 on inv1 -> refund = round(425 * 1/4) = 106.25
    assert (
        client.post(
            f"/api/invoices/{inv1['id']}/returns",
            headers=shop_a["owner_h"],
            json={"items": [{"invoice_item_id": inv1["items"][0]["id"], "quantity": 1}], "restock": True},
        ).status_code
        == 201
    )

    # Invoice 2 (Credit, full return): p2 qty 1
    inv2 = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"customer_id": cust["id"], "payment_method": "Credit", "paid_amount": "0.00", "items": [{"product_id": p2["id"], "quantity": 1}]},
    ).get_json()["invoice"]
    assert (
        client.post(
            f"/api/invoices/{inv2['id']}/returns",
            headers=shop_a["owner_h"],
            json={"restock": True},
        ).status_code
        == 201
    )

    # Invoice 3 (UPI) with NULL historical cost_price_snapshot on p2 qty 1 (40.00 + 7.00 = 47.00)
    inv3 = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"payment_method": "UPI", "items": [{"product_id": p2["id"], "quantity": 1}]},
    ).get_json()["invoice"]
    with api_app.app_context():
        it3 = db.session.get(InvoiceItem, inv3["items"][0]["id"])
        it3.cost_price_snapshot = None
        db.session.commit()

    # Check today's daily report via API with pagination
    res = client.get("/api/reports/period?scope=daily&page=1&per_page=1", headers=shop_a["owner_h"])
    assert res.status_code == 200
    data = res.get_json()
    assert data["period"]["scope"] == "daily"
    assert data["counts"] == {"active_invoices": 2, "returned_invoices": 1}
    assert data["totals"]["gross_sales"] == "519.00"  # 425 + 47 + 47
    assert data["totals"]["returns_total"] == "153.25"  # 106.25 + 47.00
    assert data["totals"]["net_sales"] == "365.75"  # 318.75 + 47.00
    assert data["totals"]["purchase_total"] == "250.00"
    assert data["totals"]["unknown_cost_items_count"] == 1
    assert data["totals"]["is_complete"] is False
    # Known COGS = 3 * 50.00 = 150.00; known net rev = 270.00 -> known gross profit = 120.00
    assert data["totals"]["known_cogs"] == "150.00"
    assert data["totals"]["known_gross_profit"] == "120.00"
    assert data["payment_methods"] == {"Cash": "425.00", "UPI": "47.00", "Card": "0.00", "Credit": "0.00"}
    assert len(data["reconciliation"]["items"]) == 1
    assert data["reconciliation"]["pagination"]["total"] == 2
    assert data["reconciliation"]["pagination"]["pages"] == 2

    # Check reconciliation equation on all rows (page=1, per_page=10)
    rec_all = client.get("/api/reports/period?scope=monthly&page=1&per_page=10", headers=shop_a["viewer_h"]).get_json()
    for row in rec_all["reconciliation"]["items"]:
        assert row["opening_stock"] + row["incoming_total"] - row["outgoing_total"] == row["closing_stock"]

    # Check H1 / H2 / custom range / APP_TIMEZONE (+05:30 IST) boundary
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    monkeypatch.setattr("app.services.reports_service._resolve_timezone", lambda: ist_tz)
    with api_app.app_context():
        # 2026-12-08 19:00 UTC is 2026-12-09 00:30 IST -> belongs to 2026-12-09 daily, 2026-12 monthly, 2026-H2
        inv_tz = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="TZ-1",
            customer_name="TZ",
            customer_phone="",
            issued_at=datetime(2026, 12, 8, 19, 0, 0),
            subtotal=Decimal("100.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("18.00"),
            total_amount=Decimal("118.00"),
            paid_amount=Decimal("118.00"),
            payment_method="Cash",
            return_status="none",
        )
        db.session.add(inv_tz)
        db.session.commit()

        rep_dec9 = get_period_report(shop_id=shop_a["shop"].id, scope="daily", key="2026-12-09")
        assert rep_dec9["totals"]["net_sales"] == "118.00"
        rep_dec8 = get_period_report(shop_id=shop_a["shop"].id, scope="daily", key="2026-12-08")
        assert rep_dec8["totals"]["net_sales"] == "0.00"
        rep_h2 = get_period_report(shop_id=shop_a["shop"].id, scope="six_month", key="2026-H2")
        assert Decimal(rep_h2["totals"]["net_sales"]) >= Decimal("118.00")
        rep_h1 = get_period_report(shop_id=shop_a["shop"].id, scope="six_month", key="2026-H1")
        assert rep_h1["period"]["is_completed"] is True


def test_csv_exports_formula_injection_bom_and_permissions(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="csv@shop.local", shop_name="CSV Spares")

    client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "=CMD()", "sku": "+SKU", "barcode": "C-1", "cost_price": "10.00", "selling_price": "20.00", "stock": 1, "min_stock": 5},
    )
    client.post("/api/customers", headers=shop_a["owner_h"], json={"name": "@Cust", "phone": "-999+CMD"})
    client.post("/api/suppliers", headers=shop_a["owner_h"], json={"name": "+Sup", "phone": "=123"})
    client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": " =LEAD()", "sku": "\tTAB", "barcode": "C-2", "category": "\rCR", "cost_price": "10.00", "selling_price": "20.00", "stock": 5, "min_stock": 1},
    )

    from app.services.reports_service import _build_csv_bytes, _sanitize_csv_cell
    assert _sanitize_csv_cell(-50) == "-50"
    assert _sanitize_csv_cell(Decimal("-12.34")) == "-12.34"
    assert _sanitize_csv_cell("-50.00") == "-50.00"
    assert _sanitize_csv_cell(" =SUM(1)") == "' =SUM(1)"
    assert _sanitize_csv_cell("  -CMD()") == "'  -CMD()"
    assert _sanitize_csv_cell("\t=1") == "'\t=1"
    assert _sanitize_csv_cell("\r+1") == "'\r+1"
    raw_csv = _build_csv_bytes(["Col"], [[" =SUM(1)"], ["\t+1"], ["\r-CMD()"], [-50]]).decode("utf-8-sig")
    assert "' =SUM(1)" in raw_csv
    assert "'\t+1" in raw_csv
    assert "'\r-CMD()" in raw_csv
    assert "\n-50\n" in raw_csv

    # Billing Staff denied all report & export endpoints
    assert client.get("/api/reports/period", headers=shop_a["billing_h"]).status_code == 403
    assert client.get("/api/reports/export?type=stock_valuation", headers=shop_a["billing_h"]).status_code == 403

    # Viewer denied customer_outstanding, supplier_outstanding, active_sales
    for denied_type in ("customer_outstanding", "supplier_outstanding", "active_sales"):
        assert client.get(f"/api/reports/export?type={denied_type}", headers=shop_a["viewer_h"]).status_code == 403

    # Viewer allowed the other 8 export types
    viewer_allowed = (
        "stock_valuation",
        "low_stock",
        "purchases",
        "product_sales",
        "reconciliation",
        "payment_methods",
        "gross_profit",
        "archived_periods",
    )
    for t in viewer_allowed:
        res = client.get(f"/api/reports/export?type={t}", headers=shop_a["viewer_h"])
        assert res.status_code == 200
        assert res.data.startswith(b"\xef\xbb\xbf")
        assert "attachment; filename=" in res.headers.get("Content-Disposition", "")

    # Owner allowed all 11 export types, and CSV formula injection is neutralized
    for t in (*viewer_allowed, "customer_outstanding", "supplier_outstanding", "active_sales"):
        res = client.get(f"/api/reports/export?type={t}", headers=shop_a["owner_h"])
        assert res.status_code == 200
        text = res.data.decode("utf-8-sig")
        if t == "stock_valuation":
            assert "'=CMD()" in text
            assert "'+SKU" in text
            assert "'=LEAD()" in text
        if t == "customer_outstanding":
            assert "'@Cust" in text
            assert "'-999+CMD" in text
        if t == "supplier_outstanding":
            assert "'+Sup" in text
            assert "'=123" in text


def test_custom_dates_post_period_movements_and_timezone_reliability(api_app):
    from zoneinfo import ZoneInfoNotFoundError
    from app.services.dashboard_service import TimezoneConfigurationError, _resolve_timezone

    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="tz@shop.local", shop_name="TZ Spares")

    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Bolt", "sku": "BLT-1", "barcode": "BLT-BC", "cost_price": "10.00", "selling_price": "20.00", "stock": 10},
    ).get_json()["product"]

    # Adjust +5 today (post-period relative to yesterday) -> live stock 15, yesterday closing stock must be 10
    assert (
        client.post(
            "/api/inventory/adjustments",
            headers=shop_a["owner_h"],
            json={"product_id": p1["id"], "quantity": 5, "reason": "Post-period restock"},
        ).status_code
        == 201
    )

    with api_app.app_context():
        from app.models import StockMovement
        init_mov = db.session.execute(
            db.select(StockMovement).where(StockMovement.product_id == p1["id"], StockMovement.movement_kind == "initial")
        ).scalar_one()
        init_mov.occurred_at = datetime(2026, 12, 4, 10, 0, 0)
        inv_old = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="CUST-1",
            customer_name="Custom",
            customer_phone="",
            issued_at=datetime(2026, 12, 5, 10, 0, 0),
            subtotal=Decimal("100.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("18.00"),
            total_amount=Decimal("118.00"),
            paid_amount=Decimal("118.00"),
            payment_method="Cash",
            return_status="none",
        )
        db.session.add(inv_old)
        db.session.commit()

    # Custom date_from/date_to
    cust_res = client.get("/api/reports/period?date_from=2026-12-05&date_to=2026-12-06", headers=shop_a["owner_h"])
    assert cust_res.status_code == 200
    cdata = cust_res.get_json()
    assert cdata["period"]["scope"] == "custom"
    assert cdata["totals"]["net_sales"] == "118.00"
    # Post-period +5 adjustment is rolled back so closing_stock as of 2026-12-06 is 10
    assert cdata["reconciliation"]["items"][0]["closing_stock"] == 10

    # Invalid custom dates
    assert client.get("/api/reports/period?date_from=2026-12-06", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/reports/period?date_from=2026-12-06&date_to=2026-12-05", headers=shop_a["owner_h"]).status_code == 400

    # Valid timezone resolves cleanly with tzdata installed
    with api_app.app_context():
        assert str(_resolve_timezone()) == "Asia/Kolkata"

    # Invalid or unavailable timezone fails clearly instead of falling back to UTC
    api_app.config["APP_TIMEZONE"] = "Invalid/NoSuchZone"
    with api_app.app_context():
        with pytest.raises(TimezoneConfigurationError):
            _resolve_timezone()
    assert client.get("/api/reports/period", headers=shop_a["owner_h"]).status_code == 500

    api_app.config["APP_TIMEZONE"] = ""
    with api_app.app_context():
        with pytest.raises(TimezoneConfigurationError):
            _resolve_timezone()

    # Unavailable tzdata simulation
    api_app.config["APP_TIMEZONE"] = "Asia/Kolkata"
    import app.services.dashboard_service as ds
    orig_zi = ds.ZoneInfo
    try:
        def _missing_zi(_name):
            raise ZoneInfoNotFoundError("tzdata unavailable")
        ds.ZoneInfo = _missing_zi
        with api_app.app_context():
            with pytest.raises(TimezoneConfigurationError):
                _resolve_timezone()
    finally:
        ds.ZoneInfo = orig_zi


def test_payment_collection_reporting_alignment_with_customer_payments(api_app):
    from datetime import datetime, timezone
    from app.models import Customer, CustomerPayment, CustomerPaymentAllocation, Invoice

    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="p3a@shop.local", shop_name="P3 Shop A")
    shop_b = _create_shop_with_roles(api_app, email="p3b@shop.local", shop_name="P3 Shop B")

    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "P3 Part", "sku": "P3-1", "barcode": "BC-P3", "cost_price": "400.00", "selling_price": "1000.00", "stock": 50},
    ).get_json()["product"]
    pb = client.post(
        "/api/products",
        headers=shop_b["owner_h"],
        json={"name": "P3 B Part", "sku": "P3B-1", "barcode": "BC-P3B", "cost_price": "100.00", "selling_price": "500.00", "stock": 50},
    ).get_json()["product"]

    c_a = client.post("/api/customers", headers=shop_a["owner_h"], json={"name": "Cust A", "phone": "9000000011"}).get_json()["customer"]

    # Shop B creates an invoice with Cash payment (must never appear in Shop A reports)
    assert client.post(
        "/api/invoices",
        headers=shop_b["owner_h"],
        json={"payment_method": "Cash", "items": [{"product_id": pb["id"], "quantity": 1}]},
    ).status_code == 201

    # Seed Day 1 (2026-12-01 IST) and Day 2 (2026-12-05 IST) invoices & payments:
    # Note IST is UTC+5:30 -> 2026-12-01 00:00:00 IST = 2026-11-30 18:30:00 UTC
    day1_utc = datetime(2026, 12, 1, 5, 0, 0)       # 10:30 IST on 2026-12-01
    day2_utc = datetime(2026, 12, 5, 6, 0, 0)       # 11:30 IST on 2026-12-05
    before_day1_utc = datetime(2026, 11, 30, 18, 29, 59)  # 23:59:59 IST on 2026-11-30
    end_day2_utc = datetime(2026, 12, 5, 18, 30, 0)       # 00:00:00 IST on 2026-12-06 (exclusive)

    with api_app.app_context():
        cust_obj = db.session.get(Customer, c_a["id"])
        # Invoice 1: 1000 total, 600 initial Cash on Day 1 (400 due)
        inv1 = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-P3-1",
            customer_id=cust_obj.id,
            customer_name=cust_obj.name,
            customer_phone=cust_obj.phone,
            issued_at=day1_utc,
            subtotal=Decimal("1000.00"),
            total_amount=Decimal("1000.00"),
            paid_amount=Decimal("600.00"),
            payment_method="Cash",
            return_status="none",
        )
        # Invoice 2: 500 total, Credit on Day 1 (500 due)
        inv2 = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-P3-2",
            customer_id=cust_obj.id,
            customer_name=cust_obj.name,
            customer_phone=cust_obj.phone,
            issued_at=day1_utc,
            subtotal=Decimal("500.00"),
            total_amount=Decimal("500.00"),
            paid_amount=Decimal("0.00"),
            payment_method="Credit",
            return_status="none",
        )
        # Historical backfilled walk-in invoice on Day 1: 250 Card
        inv_hist_walkin = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-P3-HIST",
            customer_id=None,
            customer_name="Walk-in Customer",
            customer_phone="",
            issued_at=day1_utc,
            subtotal=Decimal("250.00"),
            total_amount=Decimal("250.00"),
            paid_amount=Decimal("250.00"),
            payment_method="Card",
            return_status="none",
        )
        db.session.add_all([inv1, inv2, inv_hist_walkin])
        db.session.flush()

        # Historical / initial payment rows on Day 1 (600 Cash + 250 Card)
        pay1 = CustomerPayment(
            shop_id=shop_a["shop"].id,
            payment_number="PAY-HIST-P3-1",
            customer_id=cust_obj.id,
            amount=Decimal("600.00"),
            payment_method="Cash",
            paid_at=day1_utc,
        )
        pay_walkin = CustomerPayment(
            shop_id=shop_a["shop"].id,
            payment_number="PAY-HIST-P3-WALK",
            customer_id=None,
            amount=Decimal("250.00"),
            payment_method="Card",
            paid_at=day1_utc,
        )
        # Boundary payment just BEFORE Day 1 (must not appear in Day 1)
        pay_before = CustomerPayment(
            shop_id=shop_a["shop"].id,
            payment_number="PAY-BEFORE",
            customer_id=cust_obj.id,
            amount=Decimal("99.00"),
            payment_method="Cash",
            paid_at=before_day1_utc,
        )
        # Boundary payment at exact end of Day 2 (exclusive, must not appear in Day 2)
        pay_after = CustomerPayment(
            shop_id=shop_a["shop"].id,
            payment_number="PAY-AFTER",
            customer_id=cust_obj.id,
            amount=Decimal("77.00"),
            payment_method="UPI",
            paid_at=end_day2_utc,
        )
        db.session.add_all([pay1, pay_walkin, pay_before, pay_after])
        db.session.flush()
        db.session.add_all([
            CustomerPaymentAllocation(shop_id=shop_a["shop"].id, payment_id=pay1.id, invoice_id=inv1.id, allocated_amount=Decimal("600.00")),
            CustomerPaymentAllocation(shop_id=shop_a["shop"].id, payment_id=pay_walkin.id, invoice_id=inv_hist_walkin.id, allocated_amount=Decimal("250.00")),
        ])
        cust_obj.balance = Decimal("900.00")  # 400 + 500
        db.session.commit()

        inv1_id = inv1.id
        inv2_id = inv2.id

    # Record a later UPI payment of 600.00 on Day 2 allocated across BOTH inv1 (400) and inv2 (200)
    # Using API, then adjusting its paid_at to day2_utc to test multi-date + multi-allocation
    r_pay2 = client.post(
        f"/api/customers/{c_a['id']}/payments",
        headers=shop_a["owner_h"],
        json={
            "amount": "600.00",
            "payment_method": "UPI",
            "allocations": [
                {"invoice_id": inv1_id, "allocated_amount": "400.00"},
                {"invoice_id": inv2_id, "allocated_amount": "200.00"},
            ],
        },
    )
    assert r_pay2.status_code == 201
    pay2_id = r_pay2.get_json()["payment"]["id"]
    with api_app.app_context():
        p2_row = db.session.get(CustomerPayment, pay2_id)
        p2_row.paid_at = day2_utc
        db.session.commit()

    # Day 1 report (2026-12-01): 600.00 Cash + 250.00 Card (walk-in) = 850.00; 0.00 UPI; sales = 1750.00
    r_d1 = client.get("/api/reports/period?scope=daily&key=2026-12-01", headers=shop_a["owner_h"]).get_json()
    assert r_d1["payment_methods"] == {"Cash": "600.00", "UPI": "0.00", "Card": "250.00", "Credit": "0.00"}
    assert r_d1["totals"]["net_sales"] == "1750.00"

    # Day 2 report (2026-12-05): 600.00 UPI (counted ONCE despite 2 allocations); 0.00 sales on Day 2
    r_d2 = client.get("/api/reports/period?scope=daily&key=2026-12-05", headers=shop_a["owner_h"]).get_json()
    assert r_d2["payment_methods"] == {"Cash": "0.00", "UPI": "600.00", "Card": "0.00", "Credit": "0.00"}
    assert r_d2["totals"]["net_sales"] == "0.00"

    # Combined range (2026-12-01 to 2026-12-05): 600 Cash + 600 UPI + 250 Card = 1450.00
    r_range = client.get(
        "/api/reports/period?scope=custom&date_from=2026-12-01&date_to=2026-12-05",
        headers=shop_a["owner_h"],
    ).get_json()
    assert r_range["payment_methods"] == {"Cash": "600.00", "UPI": "600.00", "Card": "250.00", "Credit": "0.00"}

    # CSV payment_methods export matches period report
    csv_pm = client.get(
        "/api/reports/export?type=payment_methods&scope=custom&date_from=2026-12-01&date_to=2026-12-05",
        headers=shop_a["owner_h"],
    )
    assert csv_pm.status_code == 200
    csv_text = csv_pm.get_data(as_text=True)
    assert "Cash,600.00" in csv_text
    assert "UPI,600.00" in csv_text
    assert "Card,250.00" in csv_text

    # Customer outstanding balance is 900 - 600 = 300.00, and walk-in payment is NOT in c_a history
    assert client.get(f"/api/customers/{c_a['id']}", headers=shop_a["owner_h"]).get_json()["customer"]["balance"] == "300.00"
    hist_a = client.get(f"/api/customers/{c_a['id']}/payments", headers=shop_a["owner_h"]).get_json()
    assert hist_a["pagination"]["total"] == 4  # pay1, pay_before, pay_after, pay2 (no walk-in)
    assert "PAY-HIST-P3-WALK" not in {item["payment_number"] for item in hist_a["items"]}
    assert all(item["customer_id"] == c_a["id"] for item in hist_a["items"])
