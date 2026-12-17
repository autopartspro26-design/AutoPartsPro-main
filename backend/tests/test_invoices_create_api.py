from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, Customer, Invoice, InvoiceItem, Product, Shop, ShopStaff, StockMovement, User
from app.services import create_access_token, get_test_outbox


@pytest.fixture()
def api_app():
    app = create_app(
        "testing",
        config_overrides={
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
            "SECRET_KEY": "test-app-secret-key-at-least-32-bytes-long",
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


def test_create_invoice_calculations_payments_snapshots_and_roles(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="ca@shop.local", shop_name="Shop A")
    shop_b = _create_shop_with_roles(api_app, email="cb@shop.local", shop_name="Shop B")

    c_reg = client.post(
        "/api/customers",
        headers=shop_a["owner_h"],
        json={"name": "DB Customer", "phone": "9000111222"},
    ).get_json()["customer"]
    c_inact = client.post(
        "/api/customers",
        headers=shop_a["owner_h"],
        json={"name": "Inactive Cust", "phone": "9000999888"},
    ).get_json()["customer"]
    assert client.delete(f"/api/customers/{c_inact['id']}", headers=shop_a["owner_h"]).status_code == 200
    c_b = client.post(
        "/api/customers",
        headers=shop_b["owner_h"],
        json={"name": "Shop B Cust", "phone": "9888877777"},
    ).get_json()["customer"]

    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Spark Plug", "sku": "SP-1", "barcode": "11101", "cost_price": "45.00", "selling_price": "100.00", "stock": 10},
    ).get_json()["product"]
    p2 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Brake Shoe", "sku": "BS-2", "barcode": "11102", "cost_price": "120.00", "selling_price": "203.00", "stock": 6},
    ).get_json()["product"]
    p_inact = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Old Part", "sku": "OP-3", "barcode": "11103", "cost_price": "10.00", "selling_price": "20.00", "stock": 5},
    ).get_json()["product"]
    assert client.delete(f"/api/products/{p_inact['id']}", headers=shop_a["owner_h"]).status_code == 200
    p_b = client.post(
        "/api/products",
        headers=shop_b["owner_h"],
        json={"name": "Shop B Part", "sku": "SB-1", "barcode": "22201", "cost_price": "10.00", "selling_price": "20.00", "stock": 5},
    ).get_json()["product"]

    # 1. Single-product Walk-in Cash full payment (Owner)
    r1 = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 2}]},
    )
    assert r1.status_code == 201
    inv1 = r1.get_json()["invoice"]
    assert inv1["customer_id"] is None
    assert inv1["customer_name"] == "Walk-in Customer"
    assert inv1["subtotal"] == "200.00"
    assert inv1["tax_amount"] == "36.00"
    assert inv1["total_amount"] == "236.00"
    assert inv1["paid_amount"] == "236.00"
    assert inv1["balance_due"] == "0.00"
    assert inv1["payment_status"] == "paid"
    assert inv1["items"][0]["cost_price_snapshot"] == "45.00"

    # 2. Multi-product UPI partial payment + GST ROUND_HALF_UP + registered snapshot protection (Admin)
    # subtotal = 1*100 + 1*203 = 303.00; 10% discount = 30.30; net = 272.70; 18% = 49.086 -> 49.00; total = 321.70
    r2 = client.post(
        "/api/invoices",
        headers=shop_a["admin_h"],
        json={
            "customer_id": c_reg["id"],
            "customer_name": "Spoofed Name",
            "customer_phone": "0000000000",
            "discount_percent": 10,
            "payment_method": "UPI",
            "paid_amount": "121.70",
            "items": [
                {"product_id": p1["id"], "quantity": 1},
                {"product_id": p2["id"], "quantity": 1},
            ],
        },
    )
    assert r2.status_code == 201
    inv2 = r2.get_json()["invoice"]
    assert inv2["customer_name"] == "DB Customer"
    assert inv2["customer_phone"] == "9000111222"
    assert inv2["subtotal"] == "303.00"
    assert inv2["discount_amount"] == "30.30"
    assert inv2["tax_amount"] == "49.00"
    assert inv2["total_amount"] == "321.70"
    assert inv2["paid_amount"] == "121.70"
    assert inv2["balance_due"] == "200.00"
    assert inv2["payment_status"] == "partial"

    # 3. Billing Staff: 15% discount allowed, >15% rejected (403), cost_price_snapshot masked, Card & Credit work
    r3 = client.post(
        "/api/invoices",
        headers=shop_a["billing_h"],
        json={
            "customer_id": c_reg["id"],
            "discount_percent": 15,
            "payment_method": "Credit",
            "items": [{"product_id": p1["id"], "quantity": 1}],
        },
    )
    assert r3.status_code == 201
    inv3 = r3.get_json()["invoice"]
    # 100 - 15 = 85; 85 * 0.18 = 15.3 -> 15.00; total = 100.00
    assert inv3["total_amount"] == "100.00"
    assert inv3["paid_amount"] == "0.00"
    assert inv3["balance_due"] == "100.00"
    assert inv3["payment_status"] == "unpaid"
    assert "cost_price_snapshot" not in inv3["items"][0]

    # Card full payment by Billing Staff
    r_card = client.post(
        "/api/invoices",
        headers=shop_a["billing_h"],
        json={"payment_method": "Card", "items": [{"product_id": p1["id"], "quantity": 1}]},
    )
    assert r_card.status_code == 201
    assert r_card.get_json()["invoice"]["payment_method"] == "Card"

    # Billing Staff >15% discount denied 403; Viewer denied 403
    assert (
        client.post(
            "/api/invoices",
            headers=shop_a["billing_h"],
            json={"payment_method": "Cash", "discount_percent": 16, "items": [{"product_id": p1["id"], "quantity": 1}]},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/invoices",
            headers=shop_a["viewer_h"],
            json={"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1}]},
        ).status_code
        == 403
    )

    # Admin 100% discount allowed
    r_100 = client.post(
        "/api/invoices",
        headers=shop_a["admin_h"],
        json={"payment_method": "Cash", "discount_percent": 100, "items": [{"product_id": p1["id"], "quantity": 1}]},
    )
    assert r_100.status_code == 201
    assert r_100.get_json()["invoice"]["total_amount"] == "0.00"

    # Verify DB stock, customer balance (200 + 100 = 300), and cost_price_snapshot immutability after product edit
    assert (
        client.patch(f"/api/products/{p1['id']}", headers=shop_a["owner_h"], json={"cost_price": "999.00"}).status_code
        == 200
    )
    inv1_refetched = client.get(f"/api/invoices/{inv1['id']}", headers=shop_a["owner_h"]).get_json()["invoice"]
    assert inv1_refetched["items"][0]["cost_price_snapshot"] == "45.00"

    with api_app.app_context():
        assert db.session.get(Product, p1["id"]).stock == 4  # 10 - (2+1+1+1+1)
        assert db.session.get(Product, p2["id"]).stock == 5  # 6 - 1
        assert db.session.get(Customer, c_reg["id"]).balance == Decimal("300.00")

    # Rejections: Credit with non-zero paid_amount, invalid payloads, insufficient stock, inactive, cross-shop
    h = shop_a["owner_h"]
    for bad in (
        [],
        {},
        {"payment_method": "Credit", "paid_amount": "10.00", "items": [{"product_id": p1["id"], "quantity": 1}]},
        {"payment_method": "Bitcoin", "items": [{"product_id": p1["id"], "quantity": 1}]},
        {"payment_method": "Cash", "paid_amount": "9999.00", "items": [{"product_id": p1["id"], "quantity": 1}]},
        {"payment_method": "Cash", "discount_percent": -1, "items": [{"product_id": p1["id"], "quantity": 1}]},
        {"payment_method": "Cash", "discount_percent": 101, "items": [{"product_id": p1["id"], "quantity": 1}]},
        {"payment_method": "Cash", "items": []},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1}, {"product_id": p1["id"], "quantity": 1}]},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 0}]},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": True}]},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1.5}]},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": "1"}]},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1}], "total_amount": "1.00"},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1}], "shop_id": shop_b["shop"].id},
        {"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1}], "unknown": 1},
    ):
        assert client.post("/api/invoices", headers=h, json=bad).status_code == 400

    assert client.post("/api/invoices", headers=h, json={"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 99}]}).status_code == 409
    assert client.post("/api/invoices", headers=h, json={"payment_method": "Cash", "items": [{"product_id": p_inact["id"], "quantity": 1}]}).status_code == 409
    assert client.post("/api/invoices", headers=h, json={"customer_id": c_inact["id"], "payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1}]}).status_code == 409
    assert client.post("/api/invoices", headers=h, json={"payment_method": "Cash", "items": [{"product_id": p_b["id"], "quantity": 1}]}).status_code == 404
    assert client.post("/api/invoices", headers=h, json={"customer_id": c_b["id"], "payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 1}]}).status_code == 404


def test_create_invoice_overflow_and_atomic_rollback(api_app, monkeypatch):
    client = api_app.test_client()
    ctx = _create_shop_with_roles(api_app, email="irb@shop.local", shop_name="Rollback Inv Shop")
    h = ctx["owner_h"]

    cust = client.post("/api/customers", headers=h, json={"name": "RB Cust", "phone": "9111222333"}).get_json()["customer"]
    p_exp = client.post(
        "/api/products",
        headers=h,
        json={"name": "Mega Unit", "sku": "MU-1", "barcode": "88801", "selling_price": "9999999999.99", "stock": 5},
    ).get_json()["product"]
    p_ok = client.post(
        "/api/products",
        headers=h,
        json={"name": "Bolt", "sku": "B-1", "barcode": "88802", "cost_price": "10.00", "selling_price": "20.00", "stock": 10},
    ).get_json()["product"]

    # Overflow MAX_MONEY
    assert client.post("/api/invoices", headers=h, json={"payment_method": "Cash", "items": [{"product_id": p_exp["id"], "quantity": 2}]}).status_code == 400

    with api_app.app_context():
        before_inv = len(db.session.execute(select(Invoice)).scalars().all())
        before_ii = len(db.session.execute(select(InvoiceItem)).scalars().all())
        before_mov = len(db.session.execute(select(StockMovement)).scalars().all())
        before_aud = len(db.session.execute(select(AuditLog)).scalars().all())

    def _boom():
        raise RuntimeError("Simulated commit failure")

    monkeypatch.setattr(db.session, "commit", _boom)
    fail_res = client.post(
        "/api/invoices",
        headers=h,
        json={"customer_id": cust["id"], "payment_method": "Credit", "items": [{"product_id": p_ok["id"], "quantity": 3}]},
    )
    assert fail_res.status_code == 500
    assert "Simulated commit failure" not in str(fail_res.get_json())
    monkeypatch.undo()

    with api_app.app_context():
        assert db.session.get(Product, p_ok["id"]).stock == 10
        assert db.session.get(Customer, cust["id"]).balance == Decimal("0.00")
        assert len(db.session.execute(select(Invoice)).scalars().all()) == before_inv
        assert len(db.session.execute(select(InvoiceItem)).scalars().all()) == before_ii
        assert len(db.session.execute(select(StockMovement)).scalars().all()) == before_mov
        assert len(db.session.execute(select(AuditLog)).scalars().all()) == before_aud


def test_dynamic_billing_staff_discount_limit_enforcement_and_shop_isolation(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="dyn_a@shop.local", shop_name="Dyn Shop A")
    shop_b = _create_shop_with_roles(api_app, email="dyn_b@shop.local", shop_name="Dyn Shop B")

    pa = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Dyn Part A", "sku": "DYN-A1", "barcode": "8909990001", "cost_price": "50.00", "selling_price": "100.00", "stock": 20},
    ).get_json()["product"]
    pb = client.post(
        "/api/products",
        headers=shop_b["owner_h"],
        json={"name": "Dyn Part B", "sku": "DYN-B1", "barcode": "8909990002", "cost_price": "50.00", "selling_price": "100.00", "stock": 20},
    ).get_json()["product"]

    # Admin raises shop_a Billing Staff discount limit from default 15% to 25%
    assert (
        client.patch(
            "/api/shop",
            headers=shop_a["admin_h"],
            json={"max_billing_staff_discount_percent": 25},
        ).status_code
        == 200
    )

    # Immediately takes effect: Billing Staff in shop_a can apply 25%, rejected at 26%
    r_25 = client.post(
        "/api/invoices",
        headers=shop_a["billing_h"],
        json={"payment_method": "Cash", "discount_percent": 25, "items": [{"product_id": pa["id"], "quantity": 1}]},
    )
    assert r_25.status_code == 201
    assert r_25.get_json()["invoice"]["discount_amount"] == "25.00"
    assert r_25.get_json()["invoice"]["total_amount"] == "89.00"  # 75 + round(13.5)=14

    r_26 = client.post(
        "/api/invoices",
        headers=shop_a["billing_h"],
        json={"payment_method": "Cash", "discount_percent": 26, "items": [{"product_id": pa["id"], "quantity": 1}]},
    )
    assert r_26.status_code == 403

    # Shop B remains at default 15%: Billing Staff in shop_b is still rejected at 20%
    r_b20 = client.post(
        "/api/invoices",
        headers=shop_b["billing_h"],
        json={"payment_method": "Cash", "discount_percent": 20, "items": [{"product_id": pb["id"], "quantity": 1}]},
    )
    assert r_b20.status_code == 403

    # Admin lowers shop_a limit to 5%: Billing Staff 10% is now rejected, 5% succeeds
    assert (
        client.patch(
            "/api/shop",
            headers=shop_a["admin_h"],
            json={"max_billing_staff_discount_percent": 5},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/invoices",
            headers=shop_a["billing_h"],
            json={"payment_method": "Cash", "discount_percent": 10, "items": [{"product_id": pa["id"], "quantity": 1}]},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/invoices",
            headers=shop_a["billing_h"],
            json={"payment_method": "Cash", "discount_percent": 5, "items": [{"product_id": pa["id"], "quantity": 1}]},
        ).status_code
        == 201
    )
