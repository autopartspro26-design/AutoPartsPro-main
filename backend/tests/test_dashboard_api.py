from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import Customer, Invoice, InvoiceItem, Product, Shop, ShopStaff, User
from app.services import create_access_token, get_test_outbox
from app.services.dashboard_service import get_dashboard_summary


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


def _create_shop_with_roles(app, *, email="owner@shop.local", shop_name="Alpha Spares"):
    client = app.test_client()
    assert (
        client.post(
            "/api/auth/register",
            json={
                "shop_name": shop_name,
                "full_name": "Shop Owner",
                "email": email,
                "password": "StrongPassword#2026",
            },
        ).status_code
        == 202
    )
    raw_verify = get_test_outbox(app)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": raw_verify}).status_code == 200

    owner = db.session.execute(select(User).where(User.email == email)).scalar_one()
    shop = db.session.execute(select(Shop).where(Shop.owner_user_id == owner.id)).scalar_one()

    admin_user = User(full_name="Admin User", email=f"admin_{email}", password_hash="x", is_active=True, is_verified=True)
    billing_user = User(full_name="Billing User", email=f"bill_{email}", password_hash="x", is_active=True, is_verified=True)
    viewer_user = User(full_name="Viewer User", email=f"view_{email}", password_hash="x", is_active=True, is_verified=True)
    db.session.add_all([admin_user, billing_user, viewer_user])
    db.session.flush()
    db.session.add_all(
        [
            ShopStaff(shop_id=shop.id, user_id=admin_user.id, display_name="Admin User", role="Admin", is_active=True),
            ShopStaff(shop_id=shop.id, user_id=billing_user.id, display_name="Billing User", role="Billing Staff", is_active=True),
            ShopStaff(shop_id=shop.id, user_id=viewer_user.id, display_name="Viewer User", role="Viewer", is_active=True),
        ]
    )
    db.session.commit()

    def _auth_header(user: User):
        tok = create_access_token(user_id=user.id, shop_id=shop.id, token_version=user.token_version)
        return {"Authorization": f"Bearer {tok}"}

    return {
        "shop": shop,
        "owner": owner,
        "owner_h": _auth_header(owner),
        "admin_h": _auth_header(admin_user),
        "billing_h": _auth_header(billing_user),
        "viewer_h": _auth_header(viewer_user),
    }


def test_dashboard_metrics_periods_null_cost_snapshots_timezone_and_permissions(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="da@shop.local", shop_name="Dash A")
    shop_b = _create_shop_with_roles(api_app, email="db@shop.local", shop_name="Dash B")

    assert client.get("/api/dashboard").status_code == 401

    # Seed products (adequate, low, out of stock, inactive) + customers
    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Brake Pad", "sku": "BP-1", "barcode": "11101", "cost_price": "50.00", "selling_price": "100.00", "stock": 10, "min_stock": 3},
    ).get_json()["product"]
    p2 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Oil Filter", "sku": "OF-2", "barcode": "11102", "cost_price": "20.00", "selling_price": "40.00", "stock": 2, "min_stock": 5},
    ).get_json()["product"]
    p3 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Spark Plug", "sku": "SP-3", "barcode": "11103", "cost_price": "10.00", "selling_price": "25.00", "stock": 0, "min_stock": 2},
    ).get_json()["product"]
    p_inact = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Old Part", "sku": "OP-4", "barcode": "11104", "cost_price": "999.00", "selling_price": "1000.00", "stock": 5},
    ).get_json()["product"]
    assert client.delete(f"/api/products/{p_inact['id']}", headers=shop_a["owner_h"]).status_code == 200

    # Shop B product must never appear in Shop A dashboard
    client.post(
        "/api/products",
        headers=shop_b["owner_h"],
        json={"name": "Shop B Part", "sku": "SB-1", "barcode": "99901", "cost_price": "500.00", "stock": 100},
    )

    cust = client.post(
        "/api/customers",
        headers=shop_a["owner_h"],
        json={"name": "Credit Buyer", "phone": "9000111222"},
    ).get_json()["customer"]

    # Create 2 invoices today (1 Credit, 1 Cash that gets returned)
    client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"customer_id": cust["id"], "payment_method": "Credit", "items": [{"product_id": p1["id"], "quantity": 2}]},
    )
    inv_ret = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"payment_method": "Cash", "items": [{"product_id": p2["id"], "quantity": 1}]},
    ).get_json()["invoice"]
    assert client.post(f"/api/invoices/{inv_ret['id']}/returns", headers=shop_a["owner_h"], json={}).status_code == 201

    # Seed historical yesterday invoice with NULL cost_price_snapshot & test IST boundary
    # 2026-12-08 19:00 UTC == 2026-12-09 00:30 IST (today in IST) vs 2026-12-08 18:00 UTC == 2026-12-08 23:30 IST (yesterday in IST)
    with api_app.app_context():
        inv_yest = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-YEST-NULL",
            customer_name="Walk-in Customer",
            customer_phone="",
            issued_at=datetime(2026, 12, 8, 18, 0, 0),
            subtotal=Decimal("100.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("18.00"),
            total_amount=Decimal("118.00"),
            paid_amount=Decimal("118.00"),
            payment_method="Cash",
            return_status="none",
        )
        db.session.add(inv_yest)
        db.session.flush()
        db.session.add(
            InvoiceItem(
                shop_id=shop_a["shop"].id,
                invoice_id=inv_yest.id,
                product_id=p1["id"],
                product_name_snapshot="Brake Pad",
                sku_snapshot="BP-1",
                unit_price=Decimal("100.00"),
                cost_price_snapshot=None,
                quantity=1,
                line_total=Decimal("100.00"),
            )
        )
        db.session.commit()

        # Verify timezone boundary directly at ref_utc = 2026-12-09 01:00 UTC (06:30 IST on Dec 9)
        yest_summary = get_dashboard_summary(
            shop_id=shop_a["shop"].id,
            period="yesterday",
            now_utc=datetime(2026, 12, 9, 1, 0, 0),
        )
        assert yest_summary["period_metrics"]["revenue"] == "118.00"
        # Unknown cost snapshot must NOT be treated as cost=0
        assert yest_summary["period_metrics"]["gross_profit"]["unknown_cost_items_count"] == 1
        assert yest_summary["period_metrics"]["gross_profit"]["is_complete"] is False
        assert yest_summary["period_metrics"]["gross_profit"]["known_gross_profit"] == "0.00"

    # Permissions: Owner, Admin, Viewer allowed; Billing Staff denied 403
    assert client.get("/api/dashboard", headers=shop_a["admin_h"]).status_code == 200
    assert client.get("/api/dashboard", headers=shop_a["viewer_h"]).status_code == 200
    assert client.get("/api/dashboard", headers=shop_a["billing_h"]).status_code == 403
    assert client.get("/api/dashboard?period=invalid", headers=shop_a["owner_h"]).status_code == 400

    res = client.get("/api/dashboard?period=today", headers=shop_a["owner_h"])
    assert res.status_code == 200
    data = res.get_json()
    # p1 stock: 10 - 2 = 8 (8*50=400); p2 stock: 2 - 1 + 1 = 2 (2*20=40); p3 stock: 0 -> total 10 units, 440.00
    assert data["products"] == {
        "active_count": 3,
        "total_stock_units": 10,
        "stock_valuation": "440.00",
        "low_stock_count": 1,
        "out_of_stock_count": 1,
        "low_and_out_count": 2,
    }
    assert data["daily_sales"] == {"invoice_count": 1, "total": "236.00"}
    assert data["monthly_sales"]["active_invoice_count"] == 2
    assert data["monthly_sales"]["returned_invoice_count"] == 1
    assert data["monthly_sales"]["total"] == "354.00"
    assert data["customer_outstanding"] == {"accounts_due": 1, "total": "236.00"}
    assert data["period_metrics"]["revenue"] == "236.00"
    assert data["period_metrics"]["gross_profit"]["known_cogs"] == "100.00"
    assert data["period_metrics"]["gross_profit"]["known_gross_profit"] == "100.00"
    assert data["period_metrics"]["gross_profit"]["is_complete"] is True
    assert len(data["period_metrics"]["top_products"]) == 1
    assert data["period_metrics"]["top_products"][0]["product_id"] == p1["id"]
    assert len(data["period_metrics"]["seven_day_series"]) == 7
    assert len(data["recent_activity"]["stock_movements"]) >= 1
    assert len(data["recent_activity"]["audit_events"]) >= 1

    # Week period includes today + yesterday
    week_res = client.get("/api/dashboard?period=week", headers=shop_a["owner_h"])
    assert week_res.status_code == 200
    assert Decimal(week_res.get_json()["period_metrics"]["revenue"]) >= Decimal("236.00")


def test_dashboard_partial_returns_tie_breaking_null_cost_and_cross_shop_isolation(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="owner_pr@shop.local", shop_name="Partial Return Spares")
    shop_b = _create_shop_with_roles(api_app, email="owner_pr_b@shop.local", shop_name="Other Spares")

    def _add_product(headers, sku, name, cost_price):
        res = client.post(
            "/api/products",
            headers=headers,
            json={
                "name": name,
                "sku": sku,
                "barcode": sku,
                "cost_price": cost_price,
                "selling_price": "100.00",
                "stock": 20,
                "min_stock": 2,
            },
        )
        assert res.status_code == 201, res.get_json()
        return res.get_json()["product"]

    p1 = _add_product(shop_a["owner_h"], "PR-1", "Part 1", "50.00")
    p2 = _add_product(shop_a["owner_h"], "PR-2", "Part 2", "40.00")
    p3 = _add_product(shop_a["owner_h"], "PR-3", "Part 3", "30.00")
    p4 = _add_product(shop_a["owner_h"], "PR-4", "Part 4", "20.00")
    p5 = _add_product(shop_a["owner_h"], "PR-5", "Part 5", "10.00")
    p6 = _add_product(shop_a["owner_h"], "PR-6", "Part 6", "10.00")

    # Invoice 1 (Today): 6 products, total 14 units -> subtotal 1400.00, tax 252.00, total 1652.00
    inv1_res = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={
            "payment_method": "Cash",
            "items": [
                {"product_id": p1["id"], "quantity": 4},
                {"product_id": p2["id"], "quantity": 2},
                {"product_id": p3["id"], "quantity": 2},
                {"product_id": p4["id"], "quantity": 2},
                {"product_id": p5["id"], "quantity": 2},
                {"product_id": p6["id"], "quantity": 2},
            ],
        },
    )
    assert inv1_res.status_code == 201
    inv1 = inv1_res.get_json()["invoice"]
    inv1_items = {item["product_id"]: item["id"] for item in inv1["items"]}

    # Multiple partial returns on Invoice 1:
    # Return 1: p1 qty 1, p5 qty 1 -> refund 236.00
    ret1 = client.post(
        f"/api/invoices/{inv1['id']}/returns",
        headers=shop_a["owner_h"],
        json={
            "items": [
                {"invoice_item_id": inv1_items[p1["id"]], "quantity": 1},
                {"invoice_item_id": inv1_items[p5["id"]], "quantity": 1},
            ],
            "restock": True,
        },
    )
    assert ret1.status_code == 201

    # Return 2: p1 qty 1, p5 qty 1 -> refund 236.00 (p5 net qty becomes 0, p1..p4 & p6 tied at 2)
    ret2 = client.post(
        f"/api/invoices/{inv1['id']}/returns",
        headers=shop_a["owner_h"],
        json={
            "items": [
                {"invoice_item_id": inv1_items[p1["id"]], "quantity": 1},
                {"invoice_item_id": inv1_items[p5["id"]], "quantity": 1},
            ],
            "restock": True,
        },
    )
    assert ret2.status_code == 201

    # Invoice 2 (Yesterday): p1 qty 2 (236.00), partially returned 1 unit (118.00) -> net 118.00
    inv2_res = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={
            "payment_method": "Cash",
            "items": [{"product_id": p1["id"], "quantity": 2}],
        },
    )
    assert inv2_res.status_code == 201
    inv2 = inv2_res.get_json()["invoice"]
    with api_app.app_context():
        inv2_row = db.session.get(Invoice, inv2["id"])
        inv2_row.issued_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        db.session.commit()
    ret_yest = client.post(
        f"/api/invoices/{inv2['id']}/returns",
        headers=shop_a["owner_h"],
        json={
            "items": [{"invoice_item_id": inv2["items"][0]["id"], "quantity": 1}],
            "restock": True,
        },
    )
    assert ret_yest.status_code == 201

    # Invoice 3 (Today): p2 qty 3 (354.00) with NULL cost_price_snapshot, partially returned 1 (118.00) -> net 236.00
    inv3_res = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={
            "payment_method": "Cash",
            "items": [{"product_id": p2["id"], "quantity": 3}],
        },
    )
    assert inv3_res.status_code == 201
    inv3 = inv3_res.get_json()["invoice"]
    with api_app.app_context():
        inv3_item = db.session.get(InvoiceItem, inv3["items"][0]["id"])
        inv3_item.cost_price_snapshot = None
        db.session.commit()
    ret3 = client.post(
        f"/api/invoices/{inv3['id']}/returns",
        headers=shop_a["owner_h"],
        json={
            "items": [{"invoice_item_id": inv3["items"][0]["id"], "quantity": 1}],
            "restock": True,
        },
    )
    assert ret3.status_code == 201

    # Cross-shop partial return in Shop B must not affect Shop A
    pb = _add_product(shop_b["owner_h"], "B-1", "Shop B Part", "10.00")
    inv_b_res = client.post(
        "/api/invoices",
        headers=shop_b["owner_h"],
        json={"payment_method": "Cash", "items": [{"product_id": pb["id"], "quantity": 3}]},
    )
    assert inv_b_res.status_code == 201
    inv_b = inv_b_res.get_json()["invoice"]
    ret_b = client.post(
        f"/api/invoices/{inv_b['id']}/returns",
        headers=shop_b["owner_h"],
        json={"items": [{"invoice_item_id": inv_b["items"][0]["id"], "quantity": 1}], "restock": True},
    )
    assert ret_b.status_code == 201

    # Verify Shop A today dashboard
    today_res = client.get("/api/dashboard?period=today", headers=shop_a["owner_h"])
    assert today_res.status_code == 200
    today_data = today_res.get_json()
    assert today_data["daily_sales"] == {"invoice_count": 2, "total": "1416.00"}
    assert today_data["monthly_sales"]["active_invoice_count"] == 3
    assert today_data["monthly_sales"]["returned_invoice_count"] == 0
    assert today_data["monthly_sales"]["total"] == "1534.00"
    assert today_data["period_metrics"]["revenue"] == "1416.00"
    assert today_data["period_metrics"]["gross_profit"] == {
        "net_sales_excl_tax": "1200.00",
        "known_cogs": "300.00",
        "known_gross_profit": "700.00",
        "unknown_cost_items_count": 1,
        "is_complete": False,
    }

    # Top products: p2 has 2 (inv1) + 2 (inv3) = 4 units; p1, p3, p4, p6 tied at 2 units -> deterministic product_id ASC tie-break excludes p6; p5 (0 net) excluded
    top = today_data["period_metrics"]["top_products"]
    assert [(item["product_id"], item["units_sold"]) for item in top] == [
        (p2["id"], 4),
        (p1["id"], 2),
        (p3["id"], 2),
        (p4["id"], 2),
    ]

    # 7-day series reflects net partial-return totals for yesterday and today
    series = today_data["period_metrics"]["seven_day_series"]
    assert len(series) == 7
    assert series[-2]["sales_total"] == "118.00"
    assert series[-1]["sales_total"] == "1416.00"

    # Verify yesterday period
    yest_res = client.get("/api/dashboard?period=yesterday", headers=shop_a["owner_h"])
    assert yest_res.status_code == 200
    assert yest_res.get_json()["period_metrics"]["revenue"] == "118.00"

