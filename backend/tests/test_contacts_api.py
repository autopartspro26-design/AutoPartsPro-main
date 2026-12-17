from decimal import Decimal
import pytest
from flask_migrate import downgrade as alembic_downgrade
from flask_migrate import upgrade as alembic_upgrade
from sqlalchemy import event, inspect, select, text

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Customer,
    Invoice,
    Purchase,
    Shop,
    ShopStaff,
    StockMovement,
    Supplier,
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

    admin_user = User(
        full_name="Admin User",
        email=f"admin_{email}",
        password_hash="x",
        is_active=True,
        is_verified=True,
    )
    billing_user = User(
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
    db.session.add_all([admin_user, billing_user, viewer_user])
    db.session.flush()
    db.session.add_all(
        [
            ShopStaff(shop_id=shop.id, user_id=admin_user.id, display_name="Admin User", role="Admin", is_active=True),
            ShopStaff(
                shop_id=shop.id,
                user_id=billing_user.id,
                display_name="Billing User",
                role="Billing Staff",
                is_active=True,
            ),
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


def test_customer_and_supplier_crud_shared_phones_search_and_pagination(api_app):
    client = api_app.test_client()
    ctx = _create_shop_with_roles(api_app)
    h = ctx["owner_h"]

    # Create customers including shared phone numbers and same name
    c1 = client.post(
        "/api/customers",
        headers=h,
        json={
            "name": "Rahul Sharma",
            "phone": "9876543210",
            "email": "Rahul.Sharma@Example.com",
            "address": "12 MG Road",
            "gstin": "29abcde1234f1z5",
        },
    )
    assert c1.status_code == 201
    c1_data = c1.get_json()["customer"]
    assert c1_data["email"] == "rahul.sharma@example.com"
    assert c1_data["gstin"] == "29ABCDE1234F1Z5"
    assert c1_data["balance"] == "0.00"
    assert c1_data["is_active"] is True

    # Shared phone number must be accepted
    c2 = client.post(
        "/api/customers",
        headers=h,
        json={"name": "Priya Verma", "phone": "9876543210", "gstin": ""},
    )
    assert c2.status_code == 201
    c2_id = c2.get_json()["customer"]["id"]
    assert c2_id != c1_data["id"]

    c3 = client.post(
        "/api/customers",
        headers=h,
        json={"name": "100% Auto Garage", "phone": "9988776655"},
    )
    assert c3.status_code == 201

    # Search by name, phone, email, GSTIN, and escaped LIKE %
    assert len(client.get("/api/customers?q=9876543210", headers=h).get_json()["items"]) == 2
    assert len(client.get("/api/customers?q=rahul.sharma", headers=h).get_json()["items"]) == 1
    assert len(client.get("/api/customers?q=29ABCDE", headers=h).get_json()["items"]) == 1
    assert len(client.get("/api/customers?q=100%25", headers=h).get_json()["items"]) == 1

    # Pagination
    p1 = client.get("/api/customers?page=1&per_page=2", headers=h)
    assert p1.status_code == 200
    assert len(p1.get_json()["items"]) == 2
    assert p1.get_json()["pagination"] == {"page": 1, "per_page": 2, "total": 3, "pages": 2}
    p2 = client.get("/api/customers?page=2&per_page=2", headers=h)
    assert len(p2.get_json()["items"]) == 1

    # Invalid pagination
    assert client.get("/api/customers?page=0", headers=h).status_code == 400
    assert client.get("/api/customers?per_page=0", headers=h).status_code == 400
    assert client.get("/api/customers?per_page=101", headers=h).status_code == 400
    assert client.get("/api/customers?page=abc", headers=h).status_code == 400
    assert client.get("/api/customers?include_inactive=maybe", headers=h).status_code == 400

    # Retrieve and patch customer
    assert client.get(f"/api/customers/{c2_id}", headers=h).status_code == 200
    upd = client.patch(
        f"/api/customers/{c2_id}",
        headers=h,
        json={"name": "Priya Motors", "address": "44 Ring Road"},
    )
    assert upd.status_code == 200
    assert upd.get_json()["customer"]["name"] == "Priya Motors"

    # Supplier CRUD + shared phone
    s1 = client.post(
        "/api/suppliers",
        headers=h,
        json={
            "name": "Southern Auto Distributors",
            "phone": "08022445566",
            "email": "Sales@Vendor.example",
            "gstin": "29zzzaa1111b1z2",
        },
    )
    assert s1.status_code == 201
    s1_id = s1.get_json()["supplier"]["id"]

    s2 = client.post(
        "/api/suppliers",
        headers=h,
        json={"name": "Southern Branch 2", "phone": "08022445566"},
    )
    assert s2.status_code == 201
    assert len(client.get("/api/suppliers?q=08022445566", headers=h).get_json()["items"]) == 2
    assert client.get(f"/api/suppliers/{s1_id}", headers=h).status_code == 200
    assert (
        client.patch(f"/api/suppliers/{s1_id}", headers=h, json={"address": "Industrial Estate"}).status_code
        == 200
    )


def test_soft_deactivation_audit_logs_and_historical_preservation(api_app):
    client = api_app.test_client()
    ctx = _create_shop_with_roles(api_app)
    h = ctx["owner_h"]
    shop = ctx["shop"]

    c_res = client.post(
        "/api/customers",
        headers=h,
        json={"name": "Legacy Buyer", "phone": "9000011111"},
    )
    c_id = c_res.get_json()["customer"]["id"]

    s_res = client.post(
        "/api/suppliers",
        headers=h,
        json={"name": "Legacy Vendor", "phone": "9000022222"},
    )
    s_id = s_res.get_json()["supplier"]["id"]

    # Seed existing balances, historical invoice, and historical purchase
    with api_app.app_context():
        cust = db.session.get(Customer, c_id)
        sup = db.session.get(Supplier, s_id)
        cust.balance = Decimal("450.00")
        sup.balance = Decimal("1200.00")
        inv = Invoice(
            shop_id=shop.id,
            invoice_number="INV-HIST-1",
            customer_id=cust.id,
            customer_name="Legacy Buyer",
            customer_phone="9000011111",
            subtotal=Decimal("450.00"),
            total_amount=Decimal("450.00"),
            paid_amount=Decimal("0.00"),
        )
        pur = Purchase(
            shop_id=shop.id,
            purchase_number="PUR-HIST-1",
            supplier_id=sup.id,
            supplier_name="Legacy Vendor",
            total_amount=Decimal("1200.00"),
        )
        db.session.add_all([inv, pur])
        db.session.commit()
        inv_id, pur_id = inv.id, pur.id

    # Rename via PATCH: balance and historical snapshots must stay intact
    c_patch = client.patch(f"/api/customers/{c_id}", headers=h, json={"name": "Renamed Buyer"})
    assert c_patch.status_code == 200
    assert c_patch.get_json()["customer"]["balance"] == "450.00"

    s_patch = client.patch(f"/api/suppliers/{s_id}", headers=h, json={"name": "Renamed Vendor"})
    assert s_patch.status_code == 200
    assert s_patch.get_json()["supplier"]["balance"] == "1200.00"

    # Soft deactivation (and idempotent repeat)
    d1 = client.delete(f"/api/customers/{c_id}", headers=h)
    assert d1.status_code == 200
    assert d1.get_json()["customer"]["is_active"] is False
    d2 = client.delete(f"/api/customers/{c_id}", headers=h)
    assert d2.status_code == 200
    assert d2.get_json()["customer"]["is_active"] is False

    sd1 = client.delete(f"/api/suppliers/{s_id}", headers=h)
    assert sd1.status_code == 200
    assert sd1.get_json()["supplier"]["is_active"] is False

    # Inactive filtering
    assert len(client.get("/api/customers", headers=h).get_json()["items"]) == 0
    assert len(client.get("/api/customers?include_inactive=true", headers=h).get_json()["items"]) == 1
    assert len(client.get("/api/suppliers", headers=h).get_json()["items"]) == 0
    assert len(client.get("/api/suppliers?include_inactive=true", headers=h).get_json()["items"]) == 1

    # Verify historical snapshots, balances, AuditLog events, and zero StockMovements
    with api_app.app_context():
        inv_db = db.session.get(Invoice, inv_id)
        pur_db = db.session.get(Purchase, pur_id)
        assert inv_db.customer_id == c_id
        assert inv_db.customer_name == "Legacy Buyer"
        assert pur_db.supplier_id == s_id
        assert pur_db.supplier_name == "Legacy Vendor"
        assert db.session.get(Customer, c_id).balance == Decimal("450.00")
        assert db.session.get(Supplier, s_id).balance == Decimal("1200.00")

        events = (
            db.session.execute(
                select(AuditLog.event_type).where(AuditLog.shop_id == shop.id).order_by(AuditLog.id.asc())
            )
            .scalars()
            .all()
        )
        for expected in (
            "customer_created",
            "supplier_created",
            "customer_updated",
            "supplier_updated",
            "customer_deactivated",
            "supplier_deactivated",
        ):
            assert expected in events

        assert db.session.execute(select(StockMovement)).scalars().all() == []


def test_validation_protected_fields_role_matrix_and_cross_shop_isolation(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="owner_a@shop.local", shop_name="Shop A")
    shop_b = _create_shop_with_roles(api_app, email="owner_b@shop.local", shop_name="Shop B")

    # Unauthenticated
    assert client.get("/api/customers").status_code == 401
    assert client.get("/api/suppliers").status_code == 401

    # Role matrix: Billing Staff can list/get/create/patch customers, NOT delete customers or touch suppliers
    c_bill = client.post(
        "/api/customers",
        headers=shop_a["billing_h"],
        json={"name": "POS Customer", "phone": "9111122222"},
    )
    assert c_bill.status_code == 201
    c_id = c_bill.get_json()["customer"]["id"]
    assert client.get("/api/customers", headers=shop_a["billing_h"]).status_code == 200
    assert client.get(f"/api/customers/{c_id}", headers=shop_a["billing_h"]).status_code == 200
    assert (
        client.patch(f"/api/customers/{c_id}", headers=shop_a["billing_h"], json={"address": "Line 1"}).status_code
        == 200
    )
    assert client.delete(f"/api/customers/{c_id}", headers=shop_a["billing_h"]).status_code == 403

    assert client.get("/api/suppliers", headers=shop_a["billing_h"]).status_code == 403
    assert (
        client.post("/api/suppliers", headers=shop_a["billing_h"], json={"name": "S", "phone": "123"}).status_code
        == 403
    )

    # Viewer denied everywhere
    assert client.get("/api/customers", headers=shop_a["viewer_h"]).status_code == 403
    assert client.get("/api/suppliers", headers=shop_a["viewer_h"]).status_code == 403
    assert (
        client.post("/api/customers", headers=shop_a["viewer_h"], json={"name": "V", "phone": "123"}).status_code
        == 403
    )

    # Admin allowed everywhere
    s_admin = client.post(
        "/api/suppliers",
        headers=shop_a["admin_h"],
        json={"name": "Admin Vendor", "phone": "9222233333"},
    )
    assert s_admin.status_code == 201
    s_id = s_admin.get_json()["supplier"]["id"]
    assert client.delete(f"/api/suppliers/{s_id}", headers=shop_a["admin_h"]).status_code == 200
    assert client.delete(f"/api/customers/{c_id}", headers=shop_a["admin_h"]).status_code == 200

    # Cross-shop isolation
    assert client.get(f"/api/customers/{c_id}", headers=shop_b["owner_h"]).status_code == 404
    assert (
        client.patch(f"/api/customers/{c_id}", headers=shop_b["owner_h"], json={"name": "Hack"}).status_code == 404
    )
    assert client.delete(f"/api/customers/{c_id}", headers=shop_b["owner_h"]).status_code == 404
    assert client.get(f"/api/suppliers/{s_id}", headers=shop_b["owner_h"]).status_code == 404
    assert (
        client.patch(f"/api/suppliers/{s_id}", headers=shop_b["owner_h"], json={"name": "Hack"}).status_code == 404
    )
    assert client.delete(f"/api/suppliers/{s_id}", headers=shop_b["owner_h"]).status_code == 404

    # Validation & protected fields & bad JSON types
    h = shop_a["owner_h"]
    for bad_payload in (
        [],
        {},
        {"name": "Only Name"},
        {"phone": "9999999999"},
        {"name": 123, "phone": "9999999999"},
        {"name": "Valid", "phone": "9999999999", "email": "not-an-email"},
        {"name": "Valid", "phone": "9999999999", "balance": "100.00"},
        {"name": "Valid", "phone": "9999999999", "is_active": False},
        {"name": "Valid", "phone": "9999999999", "shop_id": 999},
        {"name": "Valid", "phone": "9999999999", "id": 999},
        {"name": "Valid", "phone": "9999999999", "unknown_field": "x"},
        {"name": "x" * 151, "phone": "9999999999"},
        {"name": "Valid", "phone": "9" * 31},
        {"name": "Valid", "phone": "9999999999", "gstin": "G" * 21},
    ):
        assert client.post("/api/customers", headers=h, json=bad_payload).status_code == 400
        assert client.post("/api/suppliers", headers=h, json=bad_payload).status_code == 400

    assert client.patch(f"/api/customers/{c_id}", headers=h, json={"balance": 500}).status_code == 400
    assert client.patch(f"/api/suppliers/{s_id}", headers=h, json={"is_active": True}).status_code == 400


def test_contacts_is_active_migration_upgrade_and_downgrade(tmp_path):
    db_file = tmp_path / "contacts_mig.db"
    app = create_app(
        "testing",
        config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}"},
    )
    with app.app_context():
        alembic_upgrade(revision="9c4e1b7a2d3f")
        # Seed pre-migration active customer & supplier
        db.session.execute(
            text(
                "INSERT INTO shops (name, is_active, created_at, updated_at) "
                "VALUES ('Mig Shop', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        shop_id = db.session.execute(text("SELECT id FROM shops LIMIT 1")).scalar_one()
        db.session.execute(
            text(
                "INSERT INTO customers (shop_id, name, phone, email, address, gstin, balance, created_at, updated_at) "
                "VALUES (:sid, 'PreMig Cust', '9111', '', '', '', 10.00, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"sid": shop_id},
        )
        db.session.execute(
            text(
                "INSERT INTO suppliers (shop_id, name, phone, email, address, gstin, balance, created_at, updated_at) "
                "VALUES (:sid, 'PreMig Sup', '9222', '', '', '', 20.00, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"sid": shop_id},
        )
        db.session.commit()

        alembic_upgrade(revision="a1b2c3d4e5f6")
        insp = inspect(db.engine)
        assert "is_active" in {c["name"] for c in insp.get_columns("customers")}
        assert "is_active" in {c["name"] for c in insp.get_columns("suppliers")}
        assert db.session.execute(text("SELECT is_active FROM customers")).scalar_one() in (1, True)
        assert db.session.execute(text("SELECT is_active FROM suppliers")).scalar_one() in (1, True)

        # Downgrade must abort if an inactive record exists
        db.session.execute(text("UPDATE customers SET is_active = 0"))
        db.session.commit()
        with pytest.raises(SystemExit):
            alembic_downgrade(revision="9c4e1b7a2d3f")

        # Restore active state -> downgrade succeeds cleanly
        db.session.execute(text("UPDATE customers SET is_active = 1"))
        db.session.commit()
        alembic_downgrade(revision="9c4e1b7a2d3f")
        insp2 = inspect(db.engine)
        assert "is_active" not in {c["name"] for c in insp2.get_columns("customers")}
        assert "is_active" not in {c["name"] for c in insp2.get_columns("suppliers")}
