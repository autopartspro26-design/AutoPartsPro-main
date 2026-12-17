from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, Product, Shop, ShopStaff, StockMovement, User
from app.services import create_access_token, get_test_outbox
from app.services.inventory_service import serialize_inventory_item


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


def _create_shop_with_roles(app, *, email="owner@shop.local", shop_name="Shop A"):
    client = app.test_client()
    assert client.post(
        "/api/auth/register",
        json={
            "shop_name": shop_name,
            "full_name": "Shop Owner",
            "email": email,
            "password": "StrongPassword#2026",
        },
    ).status_code == 202
    raw_verify = get_test_outbox(app)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": raw_verify}).status_code == 200

    owner = db.session.execute(select(User).where(User.email == email)).scalar_one()
    shop = db.session.execute(select(Shop).where(Shop.owner_user_id == owner.id)).scalar_one()

    admin_u = User(full_name="Shop Admin", email=f"admin_{email}", password_hash="x", is_active=True, is_verified=True)
    bill_u = User(full_name="Shop Billing", email=f"bill_{email}", password_hash="x", is_active=True, is_verified=True)
    view_u = User(full_name="Shop Viewer", email=f"view_{email}", password_hash="x", is_active=True, is_verified=True)
    db.session.add_all([admin_u, bill_u, view_u])
    db.session.flush()

    admin_s = ShopStaff(shop_id=shop.id, user_id=admin_u.id, display_name="Shop Admin", role="Admin", is_active=True)
    bill_s = ShopStaff(shop_id=shop.id, user_id=bill_u.id, display_name="Shop Billing", role="Billing Staff", is_active=True)
    view_s = ShopStaff(shop_id=shop.id, user_id=view_u.id, display_name="Shop Viewer", role="Viewer", is_active=True)
    db.session.add_all([admin_s, bill_s, view_s])
    db.session.commit()

    def _auth_header(user: User):
        tok = create_access_token(user_id=user.id, shop_id=shop.id, token_version=user.token_version)
        return {"Authorization": f"Bearer {tok}"}

    return {
        "shop": shop,
        "owner": owner,
        "owner_h": _auth_header(owner),
        "admin_h": _auth_header(admin_u),
        "admin_s": admin_s,
        "billing_h": _auth_header(bill_u),
        "billing_s": bill_s,
        "viewer_h": _auth_header(view_u),
        "viewer_s": view_s,
    }


def test_stock_adjustments_validation_history_and_atomic_rollback(api_app, monkeypatch):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="adj_a@shop.local", shop_name="Adj Shop A")
    shop_b = _create_shop_with_roles(api_app, email="adj_b@shop.local", shop_name="Adj Shop B")

    p_active = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Clutch Cable", "sku": "CC-10", "barcode": "555111555", "stock": 5, "min_stock": 2},
    ).get_json()["product"]
    p_other = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Air Filter", "sku": "AF-20", "barcode": "666222666", "stock": 3},
    ).get_json()["product"]
    p_inactive = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Discontinued Gasket", "sku": "DG-30", "barcode": "777333777", "stock": 4},
    ).get_json()["product"]
    assert client.delete(f"/api/products/{p_inactive['id']}", headers=shop_a["owner_h"]).status_code == 200

    # Positive adjustment (explicit restock)
    r_pos = client.post(
        "/api/inventory/adjustments",
        headers=shop_a["admin_h"],
        json={"product_id": p_active["id"], "quantity": 4, "reason": "Barcode Inward Restock", "movement_kind": "restock"},
    )
    assert r_pos.status_code == 201
    assert r_pos.get_json()["product"]["stock"] == 9
    assert r_pos.get_json()["movement"]["movement_kind"] == "restock"
    assert r_pos.get_json()["movement"]["quantity"] == 4

    # Negative adjustment
    r_neg = client.post(
        "/api/inventory/adjustments",
        headers=shop_a["owner_h"],
        json={"product_id": p_active["id"], "quantity": -3, "reason": "Damaged unit write-off"},
    )
    assert r_neg.status_code == 201
    assert r_neg.get_json()["product"]["stock"] == 6
    assert r_neg.get_json()["movement"]["movement_kind"] == "adjustment_out"
    assert r_neg.get_json()["movement"]["quantity"] == -3

    # Stock history & movement filters
    hist = client.get(f"/api/products/{p_active['id']}/stock-history?page=1&per_page=2", headers=shop_a["viewer_h"])
    assert hist.status_code == 200
    assert hist.get_json()["pagination"]["total"] == 3
    assert len(hist.get_json()["items"]) == 2
    assert all(item["product_id"] == p_active["id"] for item in hist.get_json()["items"])

    today_str = datetime.now(timezone.utc).date().isoformat()
    tomorrow_str = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
    mov_filtered = client.get(
        f"/api/stock-movements?movement_kind=restock&date_from={today_str}&date_to={tomorrow_str}",
        headers=shop_a["owner_h"],
    )
    assert mov_filtered.status_code == 200
    assert len(mov_filtered.get_json()["items"]) == 1
    assert mov_filtered.get_json()["items"][0]["product_id"] == p_active["id"]
    assert client.get(f"/api/stock-movements?date_from={tomorrow_str}&date_to={today_str}", headers=shop_a["owner_h"]).status_code == 400

    # Validation & authorization rejections
    assert client.post("/api/inventory/adjustments", headers=shop_a["billing_h"], json={"product_id": p_active["id"], "quantity": 1, "reason": "x"}).status_code == 403
    assert client.post("/api/inventory/adjustments", headers=shop_a["viewer_h"], json={"product_id": p_active["id"], "quantity": 1, "reason": "x"}).status_code == 403

    # Invalid adjustment payloads: zero, booleans, floats, strings, missing reason, unknown fields
    for bad_payload in [
        {"product_id": p_active["id"], "quantity": 0, "reason": "zero"},
        {"product_id": p_active["id"], "quantity": True, "reason": "bool"},
        {"product_id": p_active["id"], "quantity": 1.5, "reason": "float"},
        {"product_id": p_active["id"], "quantity": "2", "reason": "str"},
        {"product_id": p_active["id"], "quantity": 1, "reason": "   "},
        {"product_id": True, "quantity": 1, "reason": "bad pid"},
        {"product_id": p_active["id"], "quantity": 1, "reason": "extra", "shop_id": shop_b["shop"].id},
    ]:
        assert client.post("/api/inventory/adjustments", headers=shop_a["owner_h"], json=bad_payload).status_code == 400

    # Prevent stock from becoming negative (current stock is 6)
    r_over = client.post(
        "/api/inventory/adjustments",
        headers=shop_a["owner_h"],
        json={"product_id": p_active["id"], "quantity": -7, "reason": "Over-deduction"},
    )
    assert r_over.status_code == 409

    # Inactive-product rejection & cross-shop isolation
    assert client.post(
        "/api/inventory/adjustments",
        headers=shop_a["owner_h"],
        json={"product_id": p_inactive["id"], "quantity": 2, "reason": "Inactive"},
    ).status_code == 409
    assert client.post(
        "/api/inventory/adjustments",
        headers=shop_b["owner_h"],
        json={"product_id": p_active["id"], "quantity": 2, "reason": "Cross-shop"},
    ).status_code == 404
    assert client.get(f"/api/products/{p_active['id']}/stock-history", headers=shop_b["owner_h"]).status_code == 404

    # Verify AuditLog & StockMovement persistence before rollback test
    with api_app.app_context():
        audit_before = db.session.execute(
            select(AuditLog).where(AuditLog.shop_id == shop_a["shop"].id, AuditLog.event_type == "stock_adjusted")
        ).scalars().all()
        assert len(audit_before) == 2
        mov_before = db.session.execute(
            select(StockMovement).where(StockMovement.shop_id == shop_a["shop"].id, StockMovement.product_id == p_active["id"])
        ).scalars().all()
        assert len(mov_before) == 3

    # Atomic rollback when commit fails
    orig_commit = db.session.commit

    def _boom():
        raise RuntimeError("Simulated commit failure")

    monkeypatch.setattr(db.session, "commit", _boom)
    r_rb = client.post(
        "/api/inventory/adjustments",
        headers=shop_a["owner_h"],
        json={"product_id": p_other["id"], "quantity": 5, "reason": "Rollback test"},
    )
    assert r_rb.status_code == 500
    monkeypatch.setattr(db.session, "commit", orig_commit)

    with api_app.app_context():
        db.session.expire_all()
        p_other_db = db.session.get(Product, p_other["id"])
        assert p_other_db.stock == 3
        mov_other = db.session.execute(
            select(StockMovement).where(StockMovement.shop_id == shop_a["shop"].id, StockMovement.product_id == p_other["id"])
        ).scalars().all()
        assert len(mov_other) == 1  # only initial stock movement
        audit_after = db.session.execute(
            select(AuditLog).where(AuditLog.shop_id == shop_a["shop"].id, AuditLog.event_type == "stock_adjusted")
        ).scalars().all()
        assert len(audit_after) == 2


def test_inventory_listing_filters_valuation_and_permissions(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="inv_a@shop.local", shop_name="Inv Shop A")
    shop_b = _create_shop_with_roles(api_app, email="inv_b@shop.local", shop_name="Inv Shop B")

    p_in = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Front Brake Pad", "sku": "INV-1", "barcode": "890100001", "brand": "Bosch", "category": "Brakes", "cost_price": "100.00", "selling_price": "150.00", "stock": 10, "min_stock": 3},
    ).get_json()["product"]
    p_low = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Spark Plug", "sku": "INV-2", "barcode": "890100002", "brand": "NGK", "category": "Ignition", "cost_price": "50.00", "selling_price": "80.00", "stock": 2, "min_stock": 2},
    ).get_json()["product"]
    p_out = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Oil Seal", "sku": "INV-3", "barcode": "890100003", "brand": "SKF", "category": "Engine", "cost_price": "40.00", "selling_price": "70.00", "stock": 0, "min_stock": 2},
    ).get_json()["product"]
    p_inact = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Old Belt", "sku": "INV-4", "barcode": "890100004", "brand": "Gates", "category": "Engine", "cost_price": "20.00", "selling_price": "35.00", "stock": 5},
    ).get_json()["product"]
    assert client.delete(f"/api/products/{p_inact['id']}", headers=shop_a["owner_h"]).status_code == 200

    # Shop B product must never leak into Shop A
    assert client.post(
        "/api/products",
        headers=shop_b["owner_h"],
        json={"name": "Shop B Filter", "sku": "SB-1", "barcode": "890200001", "cost_price": "999.00", "selling_price": "1200.00", "stock": 50},
    ).status_code == 201

    # Summary & valuation: 10*100 + 2*50 + 0*40 = 1100.00 (inactive excluded)
    inv_res = client.get("/api/inventory?page=1&per_page=2", headers=shop_a["owner_h"])
    assert inv_res.status_code == 200
    inv_json = inv_res.get_json()
    assert inv_json["pagination"]["total"] == 3
    assert inv_json["pagination"]["pages"] == 2
    assert len(inv_json["items"]) == 2
    assert inv_json["summary"] == {
        "total_active_items": 3,
        "low_stock_count": 1,
        "out_of_stock_count": 1,
        "total_valuation": "1100.00",
    }

    # Search, category, stock_status, and include_inactive filters
    assert len(client.get("/api/inventory?q=NGK", headers=shop_a["owner_h"]).get_json()["items"]) == 1
    assert client.get("/api/inventory?category=Brakes", headers=shop_a["owner_h"]).get_json()["items"][0]["id"] == p_in["id"]
    assert client.get("/api/inventory?stock_status=low", headers=shop_a["owner_h"]).get_json()["items"][0]["id"] == p_low["id"]
    assert client.get("/api/inventory?stock_status=out", headers=shop_a["owner_h"]).get_json()["items"][0]["id"] == p_out["id"]
    assert client.get("/api/inventory?stock_status=in", headers=shop_a["owner_h"]).get_json()["items"][0]["id"] == p_in["id"]
    assert client.get("/api/inventory?include_inactive=true", headers=shop_a["owner_h"]).get_json()["pagination"]["total"] == 4

    # Permissions: Viewer allowed on inventory/movements; Billing Staff denied (403)
    assert client.get("/api/inventory", headers=shop_a["viewer_h"]).status_code == 200
    assert client.get("/api/inventory", headers=shop_a["billing_h"]).status_code == 403
    assert client.get("/api/stock-movements", headers=shop_a["billing_h"]).status_code == 403
    assert client.get(f"/api/products/{p_in['id']}/stock-history", headers=shop_a["billing_h"]).status_code == 403

    # Cost-price masking check at serializer boundary for Billing Staff
    with api_app.app_context():
        p_in_db = db.session.get(Product, p_in["id"])
        masked = serialize_inventory_item(p_in_db, include_cost=False)
        assert "cost_price" not in masked
        assert "stock_value" not in masked
        assert Decimal(serialize_inventory_item(p_in_db, include_cost=True)["stock_value"]) == Decimal("1000.00")
