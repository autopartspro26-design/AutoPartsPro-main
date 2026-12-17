from datetime import datetime, timedelta
from decimal import Decimal
import uuid

import pytest
from flask_migrate import downgrade as alembic_downgrade
from flask_migrate import upgrade as alembic_upgrade
from sqlalchemy import delete, event, inspect, select, text

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    AuthActionToken,
    Customer,
    Invoice,
    InvoiceItem,
    Product,
    Shop,
    ShopStaff,
    User,
)
from app.services import create_access_token, get_test_outbox, register_shop_owner, verify_email_otp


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


def test_invoices_list_detail_filters_ordering_permissions_and_snapshots(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="ia@shop.local", shop_name="Shop A")
    shop_b = _create_shop_with_roles(api_app, email="ib@shop.local", shop_name="Shop B")

    assert client.get("/api/invoices").status_code == 401
    assert client.get("/api/invoices/1").status_code == 401

    with api_app.app_context():
        c1 = Customer(shop_id=shop_a["shop"].id, name="100% Fleet Care", phone="9000111222", is_active=True)
        c2 = Customer(shop_id=shop_a["shop"].id, name="City Garage", phone="9000333444", is_active=True)
        p1 = Product(
            shop_id=shop_a["shop"].id,
            name="Old Brake Name",
            sku="OB-1",
            barcode="BC-1",
            cost_price=Decimal("80.00"),
            selling_price=Decimal("150.00"),
            stock=10,
            is_active=True,
        )
        c_b = Customer(shop_id=shop_b["shop"].id, name="Shop B Cust", phone="9888877777", is_active=True)
        p_b = Product(
            shop_id=shop_b["shop"].id,
            name="Shop B Part",
            sku="SB-1",
            barcode="BC-B",
            cost_price=Decimal("10.00"),
            selling_price=Decimal("20.00"),
            stock=5,
            is_active=True,
        )
        db.session.add_all([c1, c2, p1, c_b, p_b])
        db.session.flush()

        t_old = datetime(2026, 12, 1, 10, 0, 0)
        t_same = datetime(2026, 12, 5, 14, 0, 0)

        # Historical invoice with NULL cost_price_snapshot & custom stored total (must not recalculate)
        inv1 = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-20260001",
            customer_id=c1.id,
            customer_name="100% Fleet Care",
            customer_phone="9000111222",
            issued_at=t_old,
            subtotal=Decimal("300.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("54.00"),
            total_amount=Decimal("354.00"),
            paid_amount=Decimal("354.00"),
            payment_method="Cash",
            return_status="none",
        )
        inv2 = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-20260002",
            customer_id=c2.id,
            customer_name="City Garage",
            customer_phone="9000333444",
            issued_at=t_same,
            subtotal=Decimal("150.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("27.00"),
            total_amount=Decimal("177.00"),
            paid_amount=Decimal("100.00"),
            payment_method="UPI",
            return_status="partial",
        )
        inv3 = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-20260003",
            customer_id=None,
            customer_name="Walk-in Customer",
            customer_phone="",
            issued_at=t_same,
            subtotal=Decimal("150.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("27.00"),
            total_amount=Decimal("177.00"),
            paid_amount=Decimal("0.00"),
            payment_method="Credit",
            return_status="full",
        )
        inv_b = Invoice(
            shop_id=shop_b["shop"].id,
            invoice_number="INV-B-001",
            customer_id=c_b.id,
            customer_name="Shop B Cust",
            customer_phone="9888877777",
            issued_at=t_same,
            subtotal=Decimal("20.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("4.00"),
            total_amount=Decimal("24.00"),
            paid_amount=Decimal("24.00"),
            payment_method="Cash",
            return_status="none",
        )
        db.session.add_all([inv1, inv2, inv3, inv_b])
        db.session.flush()

        db.session.add_all(
            [
                InvoiceItem(
                    shop_id=shop_a["shop"].id,
                    invoice_id=inv1.id,
                    product_id=p1.id,
                    product_name_snapshot="Old Brake Name",
                    sku_snapshot="OB-1",
                    unit_price=Decimal("150.00"),
                    cost_price_snapshot=None,
                    quantity=2,
                    line_total=Decimal("300.00"),
                ),
                InvoiceItem(
                    shop_id=shop_a["shop"].id,
                    invoice_id=inv2.id,
                    product_id=p1.id,
                    product_name_snapshot="Old Brake Name",
                    sku_snapshot="OB-1",
                    unit_price=Decimal("150.00"),
                    cost_price_snapshot=Decimal("80.00"),
                    quantity=1,
                    line_total=Decimal("150.00"),
                ),
                InvoiceItem(
                    shop_id=shop_a["shop"].id,
                    invoice_id=inv3.id,
                    product_id=p1.id,
                    product_name_snapshot="Old Brake Name",
                    sku_snapshot="OB-1",
                    unit_price=Decimal("150.00"),
                    cost_price_snapshot=Decimal("80.00"),
                    quantity=1,
                    line_total=Decimal("150.00"),
                ),
            ]
        )
        db.session.commit()
        inv1_id, inv2_id, inv3_id, inv_b_id = inv1.id, inv2.id, inv3.id, inv_b.id
        c1_id, p1_id = c1.id, p1.id

        # Mutate live Product & Customer to prove snapshots & NULL cost_price_snapshot are preserved
        p1.name = "Renamed Brake Name"
        p1.cost_price = Decimal("999.00")
        p1.selling_price = Decimal("1500.00")
        c1.name = "Renamed Fleet Care"
        db.session.commit()

    # Ordering: newest issued_at first, ties broken by id DESC -> [inv3, inv2, inv1]
    res_all = client.get("/api/invoices", headers=shop_a["owner_h"])
    assert res_all.status_code == 200
    assert [i["id"] for i in res_all.get_json()["items"]] == [inv3_id, inv2_id, inv1_id]

    # Pagination & invalid params
    p_res = client.get("/api/invoices?page=1&per_page=2", headers=shop_a["admin_h"])
    assert p_res.status_code == 200
    assert p_res.get_json()["pagination"] == {"page": 1, "per_page": 2, "total": 3, "pages": 2}
    assert client.get("/api/invoices?page=0", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/invoices?per_page=101", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/invoices?payment_status=bad", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/invoices?return_status=bad", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/invoices?date_from=2026-12-06&date_to=2026-12-01", headers=shop_a["owner_h"]).status_code == 400

    # Filters & escaped LIKE search (inv3 has return_status='full' -> collectible 0.00 -> payment_status='paid')
    assert [i["id"] for i in client.get(f"/api/invoices?customer_id={c1_id}", headers=shop_a["owner_h"]).get_json()["items"]] == [inv1_id]
    assert [i["id"] for i in client.get("/api/invoices?payment_status=paid", headers=shop_a["owner_h"]).get_json()["items"]] == [inv3_id, inv1_id]
    assert [i["id"] for i in client.get("/api/invoices?payment_status=partial", headers=shop_a["owner_h"]).get_json()["items"]] == [inv2_id]
    assert [i["id"] for i in client.get("/api/invoices?payment_status=unpaid", headers=shop_a["owner_h"]).get_json()["items"]] == []
    assert [i["id"] for i in client.get("/api/invoices?return_status=partial", headers=shop_a["owner_h"]).get_json()["items"]] == [inv2_id]
    assert [i["id"] for i in client.get("/api/invoices?return_status=full", headers=shop_a["owner_h"]).get_json()["items"]] == [inv3_id]
    assert [i["id"] for i in client.get("/api/invoices?date_from=2026-12-01&date_to=2026-12-02", headers=shop_a["owner_h"]).get_json()["items"]] == [inv1_id]
    assert [i["id"] for i in client.get("/api/invoices?q=100%25", headers=shop_a["owner_h"]).get_json()["items"]] == [inv1_id]

    # Detail + historical snapshot preservation (NULL cost_price_snapshot & old names)
    d1 = client.get(f"/api/invoices/{inv1_id}", headers=shop_a["owner_h"])
    assert d1.status_code == 200
    inv1_data = d1.get_json()["invoice"]
    assert inv1_data["customer_name"] == "100% Fleet Care"
    assert inv1_data["total_amount"] == "354.00"
    assert inv1_data["items"][0]["product_name"] == "Old Brake Name"
    assert inv1_data["items"][0]["unit_price"] == "150.00"
    assert inv1_data["items"][0]["cost_price_snapshot"] is None

    # Role permissions & Billing Staff cost masking
    b_det = client.get(f"/api/invoices/{inv2_id}", headers=shop_a["billing_h"])
    assert b_det.status_code == 200
    assert "cost_price_snapshot" not in b_det.get_json()["invoice"]["items"][0]
    assert client.get("/api/invoices", headers=shop_a["viewer_h"]).status_code == 403
    assert client.get(f"/api/invoices/{inv1_id}", headers=shop_a["viewer_h"]).status_code == 403

    # Cross-shop isolation
    assert client.get(f"/api/invoices/{inv_b_id}", headers=shop_a["owner_h"]).status_code == 404
    assert client.get(f"/api/invoices/{inv1_id}", headers=shop_b["owner_h"]).status_code == 404
    assert client.get("/api/invoices/999999", headers=shop_a["owner_h"]).status_code == 404


def test_list_invoices_return_aware_payment_status_filters(api_app):
    from app.models import InvoiceReturn

    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="payfilt@shop.local", shop_name="PayFilt Shop")

    with api_app.app_context():
        cust = Customer(shop_id=shop_a["shop"].id, name="Filter Cust", phone="9777777777", balance=Decimal("1800.00"))
        db.session.add(cust)
        db.session.flush()

        # 1. Fully paid without returns -> paid
        inv_paid = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-PF-PAID",
            customer_id=cust.id,
            customer_name=cust.name,
            customer_phone=cust.phone,
            subtotal=Decimal("500.00"),
            total_amount=Decimal("500.00"),
            paid_amount=Decimal("500.00"),
            payment_method="Cash",
            return_status="none",
        )
        # 2. Unpaid without returns -> unpaid
        inv_unpaid = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-PF-UNPAID",
            customer_id=cust.id,
            customer_name=cust.name,
            customer_phone=cust.phone,
            subtotal=Decimal("500.00"),
            total_amount=Decimal("500.00"),
            paid_amount=Decimal("0.00"),
            payment_method="Credit",
            return_status="none",
        )
        # 3. Partially returned that remains partially unpaid (1000 total, 600 paid, 300 returned -> 100 due) -> partial
        inv_part_ret_due = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-PF-PARTRET",
            customer_id=cust.id,
            customer_name=cust.name,
            customer_phone=cust.phone,
            subtotal=Decimal("1000.00"),
            total_amount=Decimal("1000.00"),
            paid_amount=Decimal("600.00"),
            payment_method="UPI",
            return_status="partial",
        )
        # 4. Partially returned subsequently settled in full (1000 total, 300 returned, 700 paid -> 0 due) -> paid
        inv_part_ret_settled = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-PF-SETTLED",
            customer_id=cust.id,
            customer_name=cust.name,
            customer_phone=cust.phone,
            subtotal=Decimal("1000.00"),
            total_amount=Decimal("1000.00"),
            paid_amount=Decimal("700.00"),
            payment_method="UPI",
            return_status="partial",
        )
        # 5. Fully returned invoice (1000 total, 0 paid, full return) -> paid (0 collectible)
        inv_full_ret = Invoice(
            shop_id=shop_a["shop"].id,
            invoice_number="INV-PF-FULLRET",
            customer_id=cust.id,
            customer_name=cust.name,
            customer_phone=cust.phone,
            subtotal=Decimal("1000.00"),
            total_amount=Decimal("1000.00"),
            paid_amount=Decimal("0.00"),
            payment_method="Credit",
            return_status="full",
        )
        db.session.add_all([inv_paid, inv_unpaid, inv_part_ret_due, inv_part_ret_settled, inv_full_ret])
        db.session.flush()

        db.session.add_all([
            InvoiceReturn(
                shop_id=shop_a["shop"].id,
                invoice_id=inv_part_ret_due.id,
                return_type="partial",
                refund_amount=Decimal("300.00"),
                balance_adjusted=Decimal("300.00"),
            ),
            InvoiceReturn(
                shop_id=shop_a["shop"].id,
                invoice_id=inv_part_ret_settled.id,
                return_type="partial",
                refund_amount=Decimal("300.00"),
                balance_adjusted=Decimal("300.00"),
            ),
            InvoiceReturn(
                shop_id=shop_a["shop"].id,
                invoice_id=inv_full_ret.id,
                return_type="full",
                refund_amount=Decimal("1000.00"),
                balance_adjusted=Decimal("1000.00"),
            ),
        ])
        db.session.commit()

        expected_paid = {inv_paid.id, inv_part_ret_settled.id, inv_full_ret.id}
        expected_partial = {inv_part_ret_due.id}
        expected_unpaid = {inv_unpaid.id}

    for status_filter, expected_ids in (
        ("paid", expected_paid),
        ("partial", expected_partial),
        ("unpaid", expected_unpaid),
    ):
        res = client.get(f"/api/invoices?payment_status={status_filter}", headers=shop_a["owner_h"])
        assert res.status_code == 200
        items = res.get_json()["items"]
        assert {item["id"] for item in items} == expected_ids
        assert all(item["payment_status"] == status_filter for item in items)


def test_invoice_items_cost_price_snapshot_migration_upgrade_and_downgrade(tmp_path):
    db_file = tmp_path / "inv_cost_mig.db"
    app = create_app(
        "testing",
        config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}"},
    )
    with app.app_context():
        alembic_upgrade(revision="a1b2c3d4e5f6")
        db.session.execute(
            text(
                "INSERT INTO shops (name, is_active, created_at, updated_at) "
                "VALUES ('Mig Shop', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        shop_id = db.session.execute(text("SELECT id FROM shops LIMIT 1")).scalar_one()
        db.session.execute(
            text(
                "INSERT INTO products (shop_id, name, sku, barcode, brand, category, vehicle_make, vehicle_model, vehicle_year, vehicle_variant, part_number, cost_price, selling_price, stock, min_stock, rack_location, is_active, created_at, updated_at) "
                "VALUES (:sid, 'Part', 'P-1', 'B-1', '', '', '', '', '', '', '', 55.00, 100.00, 5, 1, '', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"sid": shop_id},
        )
        prod_id = db.session.execute(text("SELECT id FROM products LIMIT 1")).scalar_one()
        db.session.execute(
            text(
                "INSERT INTO invoices (shop_id, invoice_number, customer_name, customer_phone, issued_at, subtotal, discount_amount, tax_amount, total_amount, paid_amount, payment_method, return_status, created_at) "
                "VALUES (:sid, 'INV-PRE-1', 'Walk-in', '', CURRENT_TIMESTAMP, 100.00, 0.00, 18.00, 118.00, 118.00, 'Cash', 'none', CURRENT_TIMESTAMP)"
            ),
            {"sid": shop_id},
        )
        inv_id = db.session.execute(text("SELECT id FROM invoices LIMIT 1")).scalar_one()
        db.session.execute(
            text(
                "INSERT INTO invoice_items (shop_id, invoice_id, product_id, product_name_snapshot, sku_snapshot, unit_price, quantity, line_total) "
                "VALUES (:sid, :iid, :pid, 'Part', 'P-1', 100.00, 1, 100.00)"
            ),
            {"sid": shop_id, "iid": inv_id, "pid": prod_id},
        )
        db.session.commit()

        alembic_upgrade(revision="b2c3d4e5f6a7")
        insp = inspect(db.engine)
        cols = {c["name"]: c for c in insp.get_columns("invoice_items")}
        assert "cost_price_snapshot" in cols
        assert cols["cost_price_snapshot"]["nullable"] is True
        # Historical row must remain NULL (never invented)
        assert db.session.execute(text("SELECT cost_price_snapshot FROM invoice_items")).scalar_one() is None

        # Downgrade aborts if any row has non-null cost_price_snapshot
        db.session.execute(text("UPDATE invoice_items SET cost_price_snapshot = 55.00"))
        db.session.commit()
        with pytest.raises(SystemExit):
            alembic_downgrade(revision="a1b2c3d4e5f6")

        # When NULL, downgrade succeeds cleanly
        db.session.execute(text("UPDATE invoice_items SET cost_price_snapshot = NULL"))
        db.session.commit()
        alembic_downgrade(revision="a1b2c3d4e5f6")
        assert "cost_price_snapshot" not in {c["name"] for c in inspect(db.engine).get_columns("invoice_items")}


def test_mysql_invoice_read_and_cost_snapshot_column():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    tag = uuid.uuid4().hex[:8]
    email = f"invmysql_{tag}@autoparts.local"
    try:
        with app.app_context():
            # Verify live MySQL column definition
            col = db.session.execute(
                text("SHOW COLUMNS FROM invoice_items WHERE Field = :f"),
                {"f": "cost_price_snapshot"},
            ).one()
            assert col[1].lower() == "decimal(12,2)"
            assert col[2] == "YES"

            get_test_outbox(app).clear()
            register_shop_owner(
                shop_name=f"__INVREAD_{tag}__",
                full_name="Inv Reader",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(app)[-1]["otp"])
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == user.id)).scalar_one()
            prod = Product(
                shop_id=shop.id,
                name="MySQL Part",
                sku=f"MP-{tag}",
                barcode=f"MPB-{tag}",
                cost_price=Decimal("40.00"),
                selling_price=Decimal("75.00"),
                stock=5,
                is_active=True,
            )
            db.session.add(prod)
            db.session.flush()
            inv = Invoice(
                shop_id=shop.id,
                invoice_number=f"INV-{tag}",
                customer_name="Walk-in Customer",
                customer_phone="",
                subtotal=Decimal("75.00"),
                discount_amount=Decimal("0.00"),
                tax_amount=Decimal("14.00"),
                total_amount=Decimal("89.00"),
                paid_amount=Decimal("89.00"),
                payment_method="Cash",
                return_status="none",
            )
            db.session.add(inv)
            db.session.flush()
            db.session.add(
                InvoiceItem(
                    shop_id=shop.id,
                    invoice_id=inv.id,
                    product_id=prod.id,
                    product_name_snapshot="MySQL Part",
                    sku_snapshot=f"MP-{tag}",
                    unit_price=Decimal("75.00"),
                    cost_price_snapshot=None,
                    quantity=1,
                    line_total=Decimal("75.00"),
                )
            )
            db.session.commit()
            tok = create_access_token(user_id=user.id, shop_id=shop.id, token_version=user.token_version)
            inv_id = inv.id

        client = app.test_client()
        res = client.get(f"/api/invoices/{inv_id}", headers={"Authorization": f"Bearer {tok}"})
        assert res.status_code == 200
        assert res.get_json()["invoice"]["items"][0]["cost_price_snapshot"] is None
    finally:
        with app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
            if user is not None:
                shop_ids = db.session.execute(select(Shop.id).where(Shop.owner_user_id == user.id)).scalars().all()
                if shop_ids:
                    db.session.execute(delete(InvoiceItem).where(InvoiceItem.shop_id.in_(shop_ids)))
                    db.session.execute(delete(Invoice).where(Invoice.shop_id.in_(shop_ids)))
                    db.session.execute(delete(Product).where(Product.shop_id.in_(shop_ids)))
                    db.session.execute(delete(AuditLog).where(AuditLog.shop_id.in_(shop_ids)))
                db.session.execute(delete(AuthActionToken).where(AuthActionToken.user_id == user.id))
                if shop_ids:
                    db.session.execute(delete(ShopStaff).where(ShopStaff.shop_id.in_(shop_ids)))
                    db.session.execute(delete(Shop).where(Shop.id.in_(shop_ids)))
                db.session.execute(delete(User).where(User.id == user.id))
                db.session.commit()
