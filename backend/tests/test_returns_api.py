from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Customer,
    Invoice,
    InvoiceReturn,
    InvoiceReturnItem,
    Product,
    Shop,
    ShopStaff,
    StockMovement,
    User,
)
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


def test_returns_full_sequential_partial_reconciliation_restock_and_balances(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="ra@shop.local", shop_name="Shop A")
    shop_b = _create_shop_with_roles(api_app, email="rb@shop.local", shop_name="Shop B")

    cust = client.post(
        "/api/customers",
        headers=shop_a["owner_h"],
        json={"name": "Fleet Account", "phone": "9000111222"},
    ).get_json()["customer"]

    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Part A", "sku": "PA-1", "barcode": "11101", "cost_price": "50.00", "selling_price": "101.00", "stock": 10},
    ).get_json()["product"]
    p2 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Part B", "sku": "PB-2", "barcode": "11102", "cost_price": "30.00", "selling_price": "55.00", "stock": 10},
    ).get_json()["product"]

    # 1. Walk-in invoice: full return with omitted items
    inv_walkin = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 2}]},
    ).get_json()["invoice"]
    r_full_omit = client.post(
        f"/api/invoices/{inv_walkin['id']}/returns",
        headers=shop_a["owner_h"],
        json={"notes": "Unopened box"},
    )
    assert r_full_omit.status_code == 201
    d_omit = r_full_omit.get_json()
    assert d_omit["return"]["return_type"] == "full"
    assert d_omit["return"]["refund_amount"] == inv_walkin["total_amount"]
    assert d_omit["return"]["balance_adjusted"] == "0.00"
    assert d_omit["invoice"]["return_status"] == "full"
    # Already fully returned -> 409
    assert client.post(f"/api/invoices/{inv_walkin['id']}/returns", headers=shop_a["owner_h"], json={}).status_code == 409

    # 2. Multi-item Credit invoice with discount & GST, sequential partial returns -> final exact reconciliation
    inv_credit = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={
            "customer_id": cust["id"],
            "discount_percent": 7,
            "payment_method": "Credit",
            "items": [
                {"product_id": p1["id"], "quantity": 3},
                {"product_id": p2["id"], "quantity": 2},
            ],
        },
    ).get_json()["invoice"]
    item1_id = inv_credit["items"][0]["id"]
    item2_id = inv_credit["items"][1]["id"]
    orig_total = Decimal(inv_credit["total_amount"])

    # Deactivate p1 before return to verify restock=True still restores stock without reactivating
    assert client.delete(f"/api/products/{p1['id']}", headers=shop_a["owner_h"]).status_code == 200

    # Partial 1: 1 unit of item1 (restock=True)
    pr1 = client.post(
        f"/api/invoices/{inv_credit['id']}/returns",
        headers=shop_a["admin_h"],
        json={"items": [{"invoice_item_id": item1_id, "quantity": 1}], "restock": True},
    )
    assert pr1.status_code == 201
    assert pr1.get_json()["return"]["return_type"] == "partial"
    assert pr1.get_json()["invoice"]["return_status"] == "partial"

    # Partial 2: 1 unit of item2 (restock=False -> no stock increase, no StockMovement)
    with api_app.app_context():
        p2_stock_before = db.session.get(Product, p2["id"]).stock
        movs_before = len(db.session.execute(select(StockMovement)).scalars().all())
    pr2 = client.post(
        f"/api/invoices/{inv_credit['id']}/returns",
        headers=shop_a["owner_h"],
        json={"items": [{"invoice_item_id": item2_id, "quantity": 1}], "restock": False, "notes": "Damaged in transit"},
    )
    assert pr2.status_code == 201
    with api_app.app_context():
        assert db.session.get(Product, p2["id"]).stock == p2_stock_before
        assert len(db.session.execute(select(StockMovement)).scalars().all()) == movs_before

    # Over-return rejected (item1 has 2 remaining, ask for 3)
    assert (
        client.post(
            f"/api/invoices/{inv_credit['id']}/returns",
            headers=shop_a["owner_h"],
            json={"items": [{"invoice_item_id": item1_id, "quantity": 3}]},
        ).status_code
        == 409
    )

    # Partial 3 (final remaining): 2 units of item1 + 1 unit of item2
    pr3 = client.post(
        f"/api/invoices/{inv_credit['id']}/returns",
        headers=shop_a["owner_h"],
        json={
            "items": [
                {"invoice_item_id": item1_id, "quantity": 2},
                {"invoice_item_id": item2_id, "quantity": 1},
            ],
            "restock": True,
        },
    )
    assert pr3.status_code == 201
    assert pr3.get_json()["invoice"]["return_status"] == "full"

    cum_refund = (
        Decimal(pr1.get_json()["return"]["refund_amount"])
        + Decimal(pr2.get_json()["return"]["refund_amount"])
        + Decimal(pr3.get_json()["return"]["refund_amount"])
    )
    assert cum_refund == orig_total

    with api_app.app_context():
        p1_db = db.session.get(Product, p1["id"])
        assert p1_db.is_active is False  # Never reactivated
        assert p1_db.stock == 10  # 10 - 2 + 2 - 3 + 3
        assert db.session.get(Product, p2["id"]).stock == 9  # 10 - 2 + 1 (pr2 restock=False, pr3 restock=True)
        assert db.session.get(Customer, cust["id"]).balance == Decimal("0.00")

        ret_audits = (
            db.session.execute(
                select(AuditLog).where(
                    AuditLog.shop_id == shop_a["shop"].id,
                    AuditLog.event_type == "invoice_returned",
                )
            )
            .scalars()
            .all()
        )
        assert len(ret_audits) == 4
        assert any(a.details_json.get("restock") is False for a in ret_audits)

    # 3. Zero-subtotal invoice (100% discount)
    inv_zero = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"payment_method": "Cash", "discount_percent": 100, "items": [{"product_id": p2["id"], "quantity": 1}]},
    ).get_json()["invoice"]
    r_zero = client.post(f"/api/invoices/{inv_zero['id']}/returns", headers=shop_a["owner_h"], json={})
    assert r_zero.status_code == 201
    assert r_zero.get_json()["return"]["refund_amount"] == "0.00"

    # 4. List & detail GET endpoints + Role permissions + Cross-shop isolation
    assert client.get("/api/returns", headers=shop_a["billing_h"]).status_code == 200
    assert client.get(f"/api/invoices/{inv_credit['id']}/returns", headers=shop_a["billing_h"]).status_code == 200
    assert client.post(f"/api/invoices/{inv_zero['id']}/returns", headers=shop_a["billing_h"], json={}).status_code == 403
    assert client.get("/api/returns", headers=shop_a["viewer_h"]).status_code == 403
    assert client.get(f"/api/invoices/{inv_credit['id']}/returns", headers=shop_a["viewer_h"]).status_code == 403
    assert client.post(f"/api/invoices/{inv_zero['id']}/returns", headers=shop_a["viewer_h"], json={}).status_code == 403

    assert client.get(f"/api/invoices/{inv_credit['id']}/returns", headers=shop_b["owner_h"]).status_code == 404
    assert client.post(f"/api/invoices/{inv_credit['id']}/returns", headers=shop_b["owner_h"], json={}).status_code == 404


def test_returns_validation_explicit_items_and_atomic_rollback(api_app, monkeypatch):
    client = api_app.test_client()
    ctx = _create_shop_with_roles(api_app, email="rv@shop.local", shop_name="Return Val Shop")
    h = ctx["owner_h"]

    p1 = client.post(
        "/api/products",
        headers=h,
        json={"name": "Filter", "sku": "F-1", "barcode": "33301", "selling_price": "100.00", "stock": 10},
    ).get_json()["product"]
    inv = client.post(
        "/api/invoices",
        headers=h,
        json={"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 2}]},
    ).get_json()["invoice"]
    ii_id = inv["items"][0]["id"]

    # Validation failures
    for bad in (
        [],
        {"items": []},
        {"items": [{"invoice_item_id": ii_id, "quantity": 1}, {"invoice_item_id": ii_id, "quantity": 1}]},
        {"items": [{"invoice_item_id": ii_id, "quantity": 0}]},
        {"items": [{"invoice_item_id": ii_id, "quantity": -1}]},
        {"items": [{"invoice_item_id": ii_id, "quantity": True}]},
        {"items": [{"invoice_item_id": ii_id, "quantity": 1.5}]},
        {"items": [{"invoice_item_id": ii_id, "quantity": "1"}]},
        {"items": [{"invoice_item_id": ii_id, "quantity": 2_147_483_648}]},
        {"restock": "true"},
        {"notes": "x" * 256},
        {"unknown": 1},
        {"refund_amount": "10.00"},
    ):
        assert client.post(f"/api/invoices/{inv['id']}/returns", headers=h, json=bad).status_code == 400

    # Rollback on commit failure
    with api_app.app_context():
        before_ret = len(db.session.execute(select(InvoiceReturn)).scalars().all())
        before_ri = len(db.session.execute(select(InvoiceReturnItem)).scalars().all())
        before_mov = len(db.session.execute(select(StockMovement)).scalars().all())
        before_aud = len(db.session.execute(select(AuditLog)).scalars().all())

    def _boom():
        raise RuntimeError("Simulated commit failure")

    monkeypatch.setattr(db.session, "commit", _boom)
    fail_res = client.post(
        f"/api/invoices/{inv['id']}/returns",
        headers=h,
        json={"items": [{"invoice_item_id": ii_id, "quantity": 2}]},
    )
    assert fail_res.status_code == 500
    assert "Simulated commit failure" not in str(fail_res.get_json())
    monkeypatch.undo()

    with api_app.app_context():
        assert db.session.get(Invoice, inv["id"]).return_status == "none"
        assert db.session.get(Product, p1["id"]).stock == 8
        assert len(db.session.execute(select(InvoiceReturn)).scalars().all()) == before_ret
        assert len(db.session.execute(select(InvoiceReturnItem)).scalars().all()) == before_ri
        assert len(db.session.execute(select(StockMovement)).scalars().all()) == before_mov
        assert len(db.session.execute(select(AuditLog)).scalars().all()) == before_aud

    # Explicit full return succeeds after rollback
    ok_res = client.post(
        f"/api/invoices/{inv['id']}/returns",
        headers=h,
        json={"items": [{"invoice_item_id": ii_id, "quantity": 2}]},
    )
    assert ok_res.status_code == 201
    assert ok_res.get_json()["invoice"]["return_status"] == "full"
