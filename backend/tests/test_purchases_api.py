from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, Product, Purchase, PurchaseItem, Shop, ShopStaff, StockMovement, Supplier, User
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


def test_purchases_list_detail_creation_filters_permissions_and_immutability(api_app, monkeypatch):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="pur_a@shop.local", shop_name="Purchases Shop A")
    shop_b = _create_shop_with_roles(api_app, email="pur_b@shop.local", shop_name="Purchases Shop B")

    # Create products in shop A
    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Brake Pad Set", "sku": "BP-01", "barcode": "111AAA111", "cost_price": "50.00", "selling_price": "80.00", "stock": 10, "min_stock": 2},
    ).get_json()["product"]
    p2 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Oil Filter", "sku": "OF-02", "barcode": "222BBB222", "cost_price": "30.00", "selling_price": "50.00", "stock": 5},
    ).get_json()["product"]

    # Create supplier
    sup_res = client.post(
        "/api/suppliers",
        headers=shop_a["owner_h"],
        json={"name": "Acme Distributors", "phone": "555-1234"},
    )
    assert sup_res.status_code == 201
    sup = sup_res.get_json()["supplier"]

    today_str = datetime.now(timezone.utc).date().isoformat()
    tomorrow_str = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()

    # Purchases list and date filters
    purchase_a_res = client.post(
        "/api/purchases",
        headers=shop_a["owner_h"],
        json={"supplier_id": sup["id"], "items": [{"product_id": p1["id"], "quantity": 3}]},
    )
    assert purchase_a_res.status_code == 201
    purchase_a = purchase_a_res.get_json()["purchase"]

    # Second purchase same day with different items
    purchase_b_res = client.post(
        "/api/purchases",
        headers=shop_a["owner_h"],
        json={"supplier_id": sup["id"], "items": [{"product_id": p2["id"], "quantity": 2}]},
    )
    assert purchase_b_res.status_code == 201
    purchase_b = purchase_b_res.get_json()["purchase"]

    # List purchases with date filter
    pl = client.get(f"/api/purchases?date_from={today_str}&date_to={tomorrow_str}", headers=shop_a["owner_h"])
    assert pl.status_code == 200
    assert len(pl.get_json()["items"]) == 2

    # Filter to only purchase A by purchase_number + date
    pl_a = client.get(
        f"/api/purchases?date_from={today_str}&date_to={today_str}&q={purchase_a['purchase_number']}",
        headers=shop_a["owner_h"],
    )
    assert pl_a.status_code == 200
    assert len(pl_a.get_json()["items"]) == 1
    assert pl_a.get_json()["items"][0]["id"] == purchase_a["id"]

    # Reversed range must fail
    assert client.get(f"/api/purchases?date_from={tomorrow_str}&date_to={today_str}", headers=shop_a["owner_h"]).status_code == 400

    # Purchase detail & cross-shop isolation
    pd = client.get(f"/api/purchases/{purchase_a['id']}", headers=shop_a["owner_h"])
    assert pd.status_code == 200
    assert len(pd.get_json()["purchase"]["items"]) == 1
    assert client.get(f"/api/purchases/{purchase_a['id']}", headers=shop_b["owner_h"]).status_code == 404

    # Creation permissions
    assert client.post("/api/purchases", headers=shop_a["billing_h"], json={"supplier_id": sup["id"], "items": []}).status_code == 403
    assert client.post("/api/purchases", headers=shop_a["viewer_h"], json={"supplier_id": sup["id"], "items": []}).status_code == 403

    # Immutability: purchases have no PATCH or DELETE endpoints
    assert client.patch(f"/api/purchases/{purchase_a['id']}", headers=shop_a["owner_h"], json={"notes": "Edited"}).status_code == 405
    assert client.delete(f"/api/purchases/{purchase_a['id']}", headers=shop_a["owner_h"]).status_code == 405
    assert purchase_b["id"] != purchase_a["id"]


def test_purchases_stock_balance_audit_validation_and_rollback(api_app, monkeypatch):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="pur2_a@shop.local", shop_name="Purchases2 Shop A")
    shop_b = _create_shop_with_roles(api_app, email="pur2_b@shop.local", shop_name="Purchases2 Shop B")

    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Clutch Plate", "sku": "CP-10", "barcode": "333CCC333", "cost_price": "120.50", "selling_price": "180.00", "stock": 4},
    ).get_json()["product"]
    p2 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Chain Kit", "sku": "CK-20", "barcode": "444DDD444", "cost_price": "250.00", "selling_price": "340.00", "stock": 1},
    ).get_json()["product"]
    p_inact = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Dead Part", "sku": "DP-99", "barcode": "555EEE555", "cost_price": "10.00", "selling_price": "20.00", "stock": 2},
    ).get_json()["product"]
    assert client.delete(f"/api/products/{p_inact['id']}", headers=shop_a["owner_h"]).status_code == 200

    p_other_shop = client.post(
        "/api/products",
        headers=shop_b["owner_h"],
        json={"name": "Shop B Part", "sku": "SBP-1", "barcode": "666FFF666", "cost_price": "50.00", "selling_price": "90.00", "stock": 5},
    ).get_json()["product"]

    sup1 = client.post(
        "/api/suppliers",
        headers=shop_a["owner_h"],
        json={"name": "Prime Spares", "phone": "9000011111"},
    ).get_json()["supplier"]
    sup_inact = client.post(
        "/api/suppliers",
        headers=shop_a["owner_h"],
        json={"name": "Old Vendor", "phone": "9000022222"},
    ).get_json()["supplier"]
    assert client.delete(f"/api/suppliers/{sup_inact['id']}", headers=shop_a["owner_h"]).status_code == 200
    sup_other_shop = client.post(
        "/api/suppliers",
        headers=shop_b["owner_h"],
        json={"name": "Shop B Vendor", "phone": "9000033333"},
    ).get_json()["supplier"]

    # Multi-item purchase uses backend Product.cost_price: 2*120.50 + 3*250.00 = 241.00 + 750.00 = 991.00
    res_multi = client.post(
        "/api/purchases",
        headers=shop_a["admin_h"],
        json={
            "supplier_id": sup1["id"],
            "items": [
                {"product_id": p1["id"], "quantity": 2},
                {"product_id": p2["id"], "quantity": 3},
            ],
        },
    )
    assert res_multi.status_code == 201
    pur = res_multi.get_json()["purchase"]
    assert pur["total_amount"] == "991.00"
    assert len(pur["items"]) == 2

    # Verify DB stock, supplier balance, StockMovement, and AuditLog
    with api_app.app_context():
        p1_db = db.session.get(Product, p1["id"])
        p2_db = db.session.get(Product, p2["id"])
        sup_db = db.session.get(Supplier, sup1["id"])
        assert p1_db.stock == 6
        assert p2_db.stock == 4
        assert Decimal(sup_db.balance) == Decimal("991.00")

        movs = db.session.execute(
            select(StockMovement).where(
                StockMovement.shop_id == shop_a["shop"].id,
                StockMovement.reference_type == "purchase",
                StockMovement.reference_id == pur["id"],
            )
        ).scalars().all()
        assert len(movs) == 2
        assert all(m.movement_kind == "purchase" and m.quantity > 0 for m in movs)

        audits = db.session.execute(
            select(AuditLog).where(
                AuditLog.shop_id == shop_a["shop"].id,
                AuditLog.event_type == "purchase_created",
                AuditLog.entity_id == pur["id"],
            )
        ).scalars().all()
        assert len(audits) == 1

    # Listing pagination & supplier_id filter
    assert client.get(f"/api/purchases?supplier_id={sup1['id']}&page=1&per_page=1", headers=shop_a["owner_h"]).get_json()["pagination"]["total"] == 1
    assert client.get("/api/purchases", headers=shop_a["billing_h"]).status_code == 403
    assert client.get("/api/purchases", headers=shop_a["viewer_h"]).status_code == 403

    # Reject client unit_price override, duplicate product_id, invalid quantities, protected fields
    for bad_payload in [
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": 1, "unit_price": 1.0}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": 1, "unit_cost": "1.00"}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": 1}, {"product_id": p1["id"], "quantity": 2}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": 0}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": -2}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": True}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": 1.5}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": "2"}]},
        {"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": 1}], "total_amount": "1.00"},
    ]:
        assert client.post("/api/purchases", headers=shop_a["owner_h"], json=bad_payload).status_code == 400

    # Reject inactive supplier/product (409) and cross-shop supplier/product (404)
    assert client.post("/api/purchases", headers=shop_a["owner_h"], json={"supplier_id": sup_inact["id"], "items": [{"product_id": p1["id"], "quantity": 1}]}).status_code == 409
    assert client.post("/api/purchases", headers=shop_a["owner_h"], json={"supplier_id": sup1["id"], "items": [{"product_id": p_inact["id"], "quantity": 1}]}).status_code == 409
    assert client.post("/api/purchases", headers=shop_a["owner_h"], json={"supplier_id": sup_other_shop["id"], "items": [{"product_id": p1["id"], "quantity": 1}]}).status_code == 404
    assert client.post("/api/purchases", headers=shop_a["owner_h"], json={"supplier_id": sup1["id"], "items": [{"product_id": p_other_shop["id"], "quantity": 1}]}).status_code == 404

    # Atomic rollback when commit fails
    orig_commit = db.session.commit

    def _boom():
        raise RuntimeError("Simulated commit failure")

    monkeypatch.setattr(db.session, "commit", _boom)
    rb_res = client.post(
        "/api/purchases",
        headers=shop_a["owner_h"],
        json={"supplier_id": sup1["id"], "items": [{"product_id": p1["id"], "quantity": 5}]},
    )
    assert rb_res.status_code == 500
    monkeypatch.setattr(db.session, "commit", orig_commit)

    with api_app.app_context():
        db.session.expire_all()
        assert db.session.get(Product, p1["id"]).stock == 6
        assert Decimal(db.session.get(Supplier, sup1["id"]).balance) == Decimal("991.00")
        assert len(db.session.execute(select(Purchase).where(Purchase.shop_id == shop_a["shop"].id)).scalars().all()) == 1
        assert len(db.session.execute(select(PurchaseItem).where(PurchaseItem.shop_id == shop_a["shop"].id)).scalars().all()) == 2
        assert len(db.session.execute(select(AuditLog).where(AuditLog.shop_id == shop_a["shop"].id, AuditLog.event_type == "purchase_created")).scalars().all()) == 1
