import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, Product, Shop, ShopStaff, StockMovement, User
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


def _create_shop_and_tokens(app, *, email="owner@shop.local", shop_name="Alpha Spares"):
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

    staff_user = User(
        full_name="Billing User",
        email=f"bill_{email}",
        password_hash="x",
        is_active=True,
        is_verified=True,
    )
    viewer_user = User(
        full_name="Viewer User",
        email=f"view_{email}",
        password_hash="x",
        is_active=True,
        is_verified=True,
    )
    db.session.add_all([staff_user, viewer_user])
    db.session.flush()
    db.session.add_all([
        ShopStaff(shop_id=shop.id, user_id=staff_user.id, display_name="Billing", role="Billing Staff", is_active=True),
        ShopStaff(shop_id=shop.id, user_id=viewer_user.id, display_name="Viewer", role="Viewer", is_active=True),
    ])
    db.session.commit()

    return {
        "shop": shop,
        "owner": owner,
        "owner_tok": create_access_token(user_id=owner.id, shop_id=shop.id, token_version=owner.token_version),
        "billing_tok": create_access_token(user_id=staff_user.id, shop_id=shop.id, token_version=staff_user.token_version),
        "viewer_tok": create_access_token(user_id=viewer_user.id, shop_id=shop.id, token_version=viewer_user.token_version),
    }


def test_shop_profile_get_patch_permissions_and_rollback(api_app, monkeypatch):
    s1 = _create_shop_and_tokens(api_app, email="s1@shop.local", shop_name="Shop One")
    s2 = _create_shop_and_tokens(api_app, email="s2@shop.local", shop_name="Shop Two")
    client = api_app.test_client()

    # Unauthenticated rejected
    assert client.get("/api/shop").status_code == 401
    assert client.patch("/api/shop", json={"name": "Hack"}).status_code == 401

    # Different shops receive their own profiles
    r1 = client.get("/api/shop", headers={"Authorization": f"Bearer {s1['owner_tok']}"})
    r2 = client.get("/api/shop", headers={"Authorization": f"Bearer {s2['owner_tok']}"})
    assert r1.status_code == 200 and r1.get_json()["shop"]["name"] == "Shop One"
    assert r2.status_code == 200 and r2.get_json()["shop"]["name"] == "Shop Two"

    # Billing Staff & Viewer can read but cannot update
    assert client.get("/api/shop", headers={"Authorization": f"Bearer {s1['billing_tok']}"}).status_code == 200
    assert client.get("/api/shop", headers={"Authorization": f"Bearer {s1['viewer_tok']}"}).status_code == 200
    assert client.patch("/api/shop", json={"name": "Nope"}, headers={"Authorization": f"Bearer {s1['billing_tok']}"}).status_code == 403
    assert client.patch("/api/shop", json={"name": "Nope"}, headers={"Authorization": f"Bearer {s1['viewer_tok']}"}).status_code == 403

    # Protected fields rejected
    for bad in ({"id": 99}, {"shop_id": s2["shop"].id}, {"owner_user_id": 1}, {"is_active": False}):
        assert client.patch("/api/shop", json=bad, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 400

    # Valid update creates AuditLog atomically
    upd = client.patch(
        "/api/shop",
        json={"name": "Shop One Updated", "gstin": "29ABCDE1234F1Z5", "phone": "+91-9999999999", "address": "MG Road"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert upd.status_code == 200
    assert upd.get_json()["shop"]["name"] == "Shop One Updated"
    audit = db.session.execute(
        select(AuditLog).where(AuditLog.shop_id == s1["shop"].id, AuditLog.event_type == "shop_updated")
    ).scalar_one()
    assert audit.actor_role == "Shop Owner"

    # Rollback on commit failure
    def _fail_commit():
        raise RuntimeError("db commit fail")

    monkeypatch.setattr(db.session, "commit", _fail_commit)
    r_fail = client.patch(
        "/api/shop",
        json={"name": "Should Rollback"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert r_fail.status_code == 500
    db.session.expire_all()
    assert db.session.get(Shop, s1["shop"].id).name == "Shop One Updated"


def test_products_crud_validation_stock_movement_and_isolation(api_app, monkeypatch):
    s1 = _create_shop_and_tokens(api_app, email="p1@shop.local", shop_name="Parts One")
    s2 = _create_shop_and_tokens(api_app, email="p2@shop.local", shop_name="Parts Two")
    client = api_app.test_client()

    # Billing Staff & Viewer cannot write
    payload = {
        "name": "Bosch Front Brake Pad",
        "sku": "BP-101",
        "barcode": "8901234567890",
        "brand": "Bosch",
        "category": "Brakes",
        "vehicle_make": "Maruti Suzuki",
        "vehicle_model": "Swift",
        "vehicle_year": "2018-2023",
        "vehicle_variant": "ZXi",
        "part_number": "F002H23828",
        "cost_price": "450.00",
        "selling_price": "799.00",
        "stock": 12,
        "min_stock": 5,
        "rack_location": "A-12",
    }
    assert client.post("/api/products", json=payload, headers={"Authorization": f"Bearer {s1['billing_tok']}"}).status_code == 403
    assert client.post("/api/products", json=payload, headers={"Authorization": f"Bearer {s1['viewer_tok']}"}).status_code == 403

    # Validation errors
    for bad in (
        {"sku": "X", "barcode": "B"},  # missing name
        {**payload, "cost_price": "-1.00"},
        {**payload, "selling_price": "NaN"},
        {**payload, "stock": -2},
        {**payload, "stock": True},
        {**payload, "shop_id": s2["shop"].id},
    ):
        assert client.post("/api/products", json=bad, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 400

    # Create product with stock > 0 -> creates 1 initial StockMovement + 1 AuditLog
    c1 = client.post("/api/products", json=payload, headers={"Authorization": f"Bearer {s1['owner_tok']}"})
    assert c1.status_code == 201
    prod1 = c1.get_json()["product"]
    assert prod1["cost_price"] == "450.00"
    assert prod1["selling_price"] == "799.00"
    assert prod1["stock"] == 12
    movs = db.session.execute(select(StockMovement).where(StockMovement.product_id == prod1["id"])).scalars().all()
    assert len(movs) == 1
    assert movs[0].quantity == 12 and movs[0].movement_kind == "initial"
    assert db.session.execute(
        select(AuditLog).where(AuditLog.shop_id == s1["shop"].id, AuditLog.event_type == "product_created", AuditLog.entity_id == prod1["id"])
    ).scalar_one() is not None

    # Create product with stock == 0 -> creates NO StockMovement
    p_zero = {**payload, "name": "Zero Stock Filter", "sku": "BP-101", "barcode": "8901234567891", "stock": 0}
    c_zero = client.post("/api/products", json=p_zero, headers={"Authorization": f"Bearer {s1['owner_tok']}"})
    assert c_zero.status_code == 201
    prod_zero = c_zero.get_json()["product"]
    assert db.session.execute(select(StockMovement).where(StockMovement.product_id == prod_zero["id"])).scalars().all() == []

    # Duplicate barcode in same shop rejected (409), same barcode in Shop 2 allowed (201)
    dup_same = client.post("/api/products", json={**payload, "name": "Dup"}, headers={"Authorization": f"Bearer {s1['owner_tok']}"})
    assert dup_same.status_code == 409
    ok_other = client.post("/api/products", json=payload, headers={"Authorization": f"Bearer {s2['owner_tok']}"})
    assert ok_other.status_code == 201
    prod_s2 = ok_other.get_json()["product"]

    # Cross-shop isolation: Shop 1 cannot view, update, or deactivate Shop 2's product (404)
    assert client.get(f"/api/products/{prod_s2['id']}", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 404
    assert client.patch(f"/api/products/{prod_s2['id']}", json={"name": "Hack"}, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 404
    assert client.delete(f"/api/products/{prod_s2['id']}", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 404

    # Normal product editing cannot change stock
    assert client.patch(f"/api/products/{prod1['id']}", json={"stock": 99}, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 400

    # Valid update + AuditLog
    u1 = client.patch(
        f"/api/products/{prod1['id']}",
        json={"selling_price": "849.50", "rack_location": "B-02"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert u1.status_code == 200
    assert u1.get_json()["product"]["selling_price"] == "849.50"
    assert u1.get_json()["product"]["stock"] == 12

    # Rollback on commit failure during create leaves no Product, StockMovement, or AuditLog
    monkeypatch.setattr(db.session, "commit", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    r_rb = client.post(
        "/api/products",
        json={**payload, "barcode": "8909999999999", "stock": 5},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert r_rb.status_code == 500
    db.session.expire_all()
    assert db.session.execute(select(Product).where(Product.barcode == "8909999999999")).scalar_one_or_none() is None


def test_products_listing_filters_lookup_and_safe_deactivation(api_app):
    s1 = _create_shop_and_tokens(api_app, email="f1@shop.local", shop_name="Filter Shop")
    s2 = _create_shop_and_tokens(api_app, email="f2@shop.local", shop_name="Other Shop")
    client = api_app.test_client()

    items = [
        {"name": "Air Filter", "sku": "AF-100", "barcode": "111001", "brand": "Mann", "category": "Filters", "vehicle_make": "Hyundai", "vehicle_model": "i20", "vehicle_year": "2020", "vehicle_variant": "Sportz", "part_number": "PN-1", "cost_price": "100", "selling_price": "200", "stock": 20, "min_stock": 5},
        {"name": "Oil Filter", "sku": "OF-200", "barcode": "111002", "brand": "Bosch", "category": "Filters", "vehicle_make": "Maruti Suzuki", "vehicle_model": "Baleno", "vehicle_year": "2021", "vehicle_variant": "Delta", "part_number": "PN-2", "cost_price": "150", "selling_price": "300", "stock": 3, "min_stock": 5},
        {"name": "Clutch Plate", "sku": "CP-300", "barcode": "111003", "brand": "Valeo", "category": "Transmission", "vehicle_make": "Hyundai", "vehicle_model": "Creta", "vehicle_year": "2022", "vehicle_variant": "SX", "part_number": "PN-3", "cost_price": "1200", "selling_price": "2000", "stock": 0, "min_stock": 2},
    ]
    created_ids = []
    for item in items:
        r = client.post("/api/products", json=item, headers={"Authorization": f"Bearer {s1['owner_tok']}"})
        assert r.status_code == 201
        created_ids.append(r.get_json()["product"]["id"])

    # Shop 2 product shouldn't appear in Shop 1 listing or lookup
    client.post("/api/products", json={**items[0], "barcode": "999999", "sku": "S2-ONLY"}, headers={"Authorization": f"Bearer {s2['owner_tok']}"})

    # Pagination & Viewer read
    p_page = client.get("/api/products?page=1&per_page=2", headers={"Authorization": f"Bearer {s1['viewer_tok']}"})
    assert p_page.status_code == 200
    assert len(p_page.get_json()["items"]) == 2
    assert p_page.get_json()["pagination"] == {"page": 1, "per_page": 2, "total": 3, "pages": 2}

    # Vehicle compatibility, category, stock_status, search
    assert len(client.get("/api/products?vehicle_make=Hyundai&vehicle_model=Creta", headers={"Authorization": f"Bearer {s1['viewer_tok']}"}).get_json()["items"]) == 1
    assert len(client.get("/api/products?category=Filters&stock_status=low", headers={"Authorization": f"Bearer {s1['viewer_tok']}"}).get_json()["items"]) == 1
    assert len(client.get("/api/products?stock_status=out", headers={"Authorization": f"Bearer {s1['viewer_tok']}"}).get_json()["items"]) == 1
    assert len(client.get("/api/products?q=PN-2", headers={"Authorization": f"Bearer {s1['viewer_tok']}"}).get_json()["items"]) == 1

    # Lookup: exact barcode first, then case-insensitive SKU, cross-shop 404
    l_bc = client.get("/api/products/lookup?code=111001", headers={"Authorization": f"Bearer {s1['billing_tok']}"})
    assert l_bc.status_code == 200 and l_bc.get_json()["product"]["id"] == created_ids[0]
    l_sku = client.get("/api/products/lookup?code=of-200", headers={"Authorization": f"Bearer {s1['billing_tok']}"})
    assert l_sku.status_code == 200 and l_sku.get_json()["product"]["id"] == created_ids[1]
    assert client.get("/api/products/lookup?code=S2-ONLY", headers={"Authorization": f"Bearer {s1['billing_tok']}"}).status_code == 404

    # Deactivation: Billing Staff forbidden (403), Owner succeeds, repeated deactivation safe, lookup hides inactive
    assert client.delete(f"/api/products/{created_ids[0]}", headers={"Authorization": f"Bearer {s1['billing_tok']}"}).status_code == 403
    d1 = client.delete(f"/api/products/{created_ids[0]}", headers={"Authorization": f"Bearer {s1['owner_tok']}"})
    assert d1.status_code == 200 and d1.get_json()["product"]["is_active"] is False
    d2 = client.delete(f"/api/products/{created_ids[0]}", headers={"Authorization": f"Bearer {s1['owner_tok']}"})
    assert d2.status_code == 200 and d2.get_json()["product"]["is_active"] is False
    assert client.get("/api/products/lookup?code=111001", headers={"Authorization": f"Bearer {s1['billing_tok']}"}).status_code == 404
    # Historical StockMovement preserved
    assert len(db.session.execute(select(StockMovement).where(StockMovement.product_id == created_ids[0])).scalars().all()) == 1


def test_product_cost_price_role_visibility_and_numeric_upper_bounds(api_app):
    s1 = _create_shop_and_tokens(api_app, email="bounds@shop.local", shop_name="Bounds Shop")
    shop = s1["shop"]
    admin_user = User(
        full_name="Admin User",
        email="admin_bounds@shop.local",
        password_hash="x",
        is_active=True,
        is_verified=True,
    )
    db.session.add(admin_user)
    db.session.flush()
    db.session.add(ShopStaff(shop_id=shop.id, user_id=admin_user.id, display_name="Admin", role="Admin", is_active=True))
    db.session.commit()
    admin_tok = create_access_token(user_id=admin_user.id, shop_id=shop.id, token_version=admin_user.token_version)

    client = api_app.test_client()
    base = {
        "name": "Boundary Part",
        "sku": "BND-1",
        "barcode": "9000001",
        "cost_price": "123.45",
        "selling_price": "250.00",
        "stock": 5,
        "min_stock": 1,
    }
    res = client.post("/api/products", json=base, headers={"Authorization": f"Bearer {s1['owner_tok']}"})
    assert res.status_code == 201
    prod_id = res.get_json()["product"]["id"]

    # Billing Staff: cost_price omitted on list, detail, and lookup; all other fields preserved
    for path in ("/api/products", f"/api/products/{prod_id}", "/api/products/lookup?code=9000001"):
        r_bill = client.get(path, headers={"Authorization": f"Bearer {s1['billing_tok']}"})
        assert r_bill.status_code == 200
        item = r_bill.get_json()["items"][0] if path == "/api/products" else r_bill.get_json()["product"]
        assert "cost_price" not in item
        assert item["selling_price"] == "250.00"
        assert item["name"] == "Boundary Part"

    # Shop Owner, Admin, and Viewer: cost_price included on all 3 paths
    for tok in (s1["owner_tok"], admin_tok, s1["viewer_tok"]):
        for path in ("/api/products", f"/api/products/{prod_id}", "/api/products/lookup?code=9000001"):
            r_ok = client.get(path, headers={"Authorization": f"Bearer {tok}"})
            assert r_ok.status_code == 200
            item = r_ok.get_json()["items"][0] if path == "/api/products" else r_ok.get_json()["product"]
            assert item["cost_price"] == "123.45"

    # Maximum valid money & int32 boundaries accepted
    max_res = client.post(
        "/api/products",
        json={
            "name": "Max Boundary Part",
            "sku": "BND-MAX",
            "barcode": "9000002",
            "cost_price": "9999999999.99",
            "selling_price": "0.00",
            "stock": 2_147_483_647,
            "min_stock": 0,
        },
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert max_res.status_code == 201
    assert max_res.get_json()["product"]["cost_price"] == "9999999999.99"
    assert max_res.get_json()["product"]["stock"] == 2_147_483_647

    # Invalid numeric boundaries rejected with 400 and leave DB unchanged
    before_count = len(db.session.execute(select(Product).where(Product.shop_id == shop.id)).scalars().all())
    for bad in (
        {**base, "barcode": "9000003", "cost_price": "10000000000.00"},
        {**base, "barcode": "9000004", "selling_price": "10000000000.00"},
        {**base, "barcode": "9000005", "cost_price": "12.345"},
        {**base, "barcode": "9000006", "selling_price": "Infinity"},
        {**base, "barcode": "9000007", "cost_price": "NaN"},
        {**base, "barcode": "9000008", "stock": 2_147_483_648},
        {**base, "barcode": "9000009", "min_stock": 2_147_483_648},
        {**base, "barcode": "9000010", "stock": False},
        {**base, "barcode": "9000011", "min_stock": 1.5},
    ):
        r_bad = client.post("/api/products", json=bad, headers={"Authorization": f"Bearer {admin_tok}"})
        assert r_bad.status_code == 400

    assert client.patch(f"/api/products/{prod_id}", json={"selling_price": "10000000000.00"}, headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 400
    assert client.patch(f"/api/products/{prod_id}", json={"min_stock": 2_147_483_648}, headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 400

    after_count = len(db.session.execute(select(Product).where(Product.shop_id == shop.id)).scalars().all())
    assert after_count == before_count


def test_shop_max_billing_staff_discount_setting_permissions_validation_and_migration(api_app, tmp_path):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect, text

    s1 = _create_shop_and_tokens(api_app, email="disc1@shop.local", shop_name="Discount Shop 1")
    s2 = _create_shop_and_tokens(api_app, email="disc2@shop.local", shop_name="Discount Shop 2")
    client = api_app.test_client()

    # Add an Admin user to s1 to verify Admin role directly
    with api_app.app_context():
        admin_u = User(full_name="Shop1 Admin", email="disc_admin@shop.local", password_hash="h", is_active=True, is_verified=True)
        db.session.add(admin_u)
        db.session.flush()
        db.session.add(ShopStaff(shop_id=s1["shop"].id, user_id=admin_u.id, display_name="Shop1 Admin", role="Admin", is_active=True))
        db.session.commit()
        admin_tok = create_access_token(user_id=admin_u.id, shop_id=s1["shop"].id, token_version=1)

    # Default is 15.0%
    g1 = client.get("/api/shop", headers={"Authorization": f"Bearer {s1['billing_tok']}"})
    assert g1.status_code == 200
    assert g1.get_json()["shop"]["max_billing_staff_discount_percent"] == 15.0

    # Billing Staff and Viewer cannot update max_billing_staff_discount_percent
    for tok in (s1["billing_tok"], s1["viewer_tok"]):
        r_deny = client.patch(
            "/api/shop",
            json={"max_billing_staff_discount_percent": 25},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_deny.status_code == 403

    # Shop Owner can update max_billing_staff_discount_percent and Business Profile fields
    r_owner_ok = client.patch(
        "/api/shop",
        json={"name": "Discount Shop 1 Renamed", "phone": "9876543210", "max_billing_staff_discount_percent": 20},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert r_owner_ok.status_code == 200
    assert r_owner_ok.get_json()["shop"]["name"] == "Discount Shop 1 Renamed"
    assert r_owner_ok.get_json()["shop"]["max_billing_staff_discount_percent"] == 20.0

    # Admin can update to 25.5% and Shop 2 remains unaffected at 15.0%
    r_ok = client.patch(
        "/api/shop",
        json={"max_billing_staff_discount_percent": 25.5},
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r_ok.status_code == 200
    assert r_ok.get_json()["shop"]["max_billing_staff_discount_percent"] == 25.5

    g2 = client.get("/api/shop", headers={"Authorization": f"Bearer {s2['owner_tok']}"})
    assert g2.status_code == 200
    assert g2.get_json()["shop"]["max_billing_staff_discount_percent"] == 15.0

    # Invalid values rejected with 400
    for bad_val in (-0.01, 100.01, "abc", True, None, 12.345, float("nan"), float("inf")):
        r_bad = client.patch(
            "/api/shop",
            json={"max_billing_staff_discount_percent": bad_val},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_bad.status_code == 400

    # Isolated Alembic upgrade/downgrade test for e4f5a6b7c8d9
    db_file = tmp_path / "test_shop_discount_mig.db"
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "migrations" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    mig_app = create_app(
        "testing",
        config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"},
    )
    with mig_app.app_context():
        command.upgrade(alembic_cfg, "e4f5a6b7c8d9")
        eng = create_engine(f"sqlite:///{db_file}")
        cols = {c["name"] for c in inspect(eng).get_columns("shops")}
        assert "max_billing_staff_discount_percent" in cols

        # Downgrade succeeds when all rows are at default 15.00
        command.downgrade(alembic_cfg, "d3e4f5a6b7c8")
        cols_down = {c["name"] for c in inspect(eng).get_columns("shops")}
        assert "max_billing_staff_discount_percent" not in cols_down

        # Re-upgrade, insert customized row, verify downgrade aborts safely
        command.upgrade(alembic_cfg, "e4f5a6b7c8d9")
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO shops (name, is_active, max_billing_staff_discount_percent) "
                    "VALUES ('Custom Shop', 1, 20.00)"
                )
            )
        with pytest.raises(RuntimeError, match="Unsafe downgrade aborted"):
            command.downgrade(alembic_cfg, "d3e4f5a6b7c8")
        eng.dispose()
