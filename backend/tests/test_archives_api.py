from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import json
import os

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app import create_app
from app.extensions import db
from app.models import AuditLog, Invoice, Product, Shop, ShopStaff, SixMonthArchive, User
from app.services import create_access_token, get_test_outbox
from app.services.archives_service import ArchiveConflictError, create_archive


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


def _create_shop_with_roles(app, *, email="arc@shop.local", shop_name="Archive Spares"):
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

        def _mk(suffix, role_name):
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

        admin_u = _mk("adm", "Admin")
        billing_u = _mk("bill", "Billing Staff")
        viewer_u = _mk("view", "Viewer")
        db.session.commit()

        def _hdr(u):
            return {"Authorization": f"Bearer {create_access_token(user_id=u.id, shop_id=shop.id, token_version=u.token_version)}"}

        return {
            "shop": shop,
            "owner": owner,
            "owner_h": _hdr(owner),
            "admin_h": _hdr(admin_u),
            "billing_h": _hdr(billing_u),
            "viewer_h": _hdr(viewer_u),
        }


def test_archives_lifecycle_permissions_backup_immutability_and_isolation(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="aa@shop.local", shop_name="Archive A")
    shop_b = _create_shop_with_roles(api_app, email="ab@shop.local", shop_name="Archive B")

    p1 = client.post(
        "/api/products",
        headers=shop_a["owner_h"],
        json={"name": "Clutch Plate", "sku": "CP-1", "barcode": "CP-BC", "cost_price": "200.00", "selling_price": "350.00", "stock": 10},
    ).get_json()["product"]
    inv = client.post(
        "/api/invoices",
        headers=shop_a["owner_h"],
        json={"payment_method": "Cash", "items": [{"product_id": p1["id"], "quantity": 2}]},
    ).get_json()["invoice"]

    # Shift invoice to completed period 2025-H1
    with api_app.app_context():
        inv_row = db.session.get(Invoice, inv["id"])
        inv_row.issued_at = datetime(2025, 3, 15, 10, 0, 0)
        db.session.commit()

    # Incomplete period cannot be archived (current half-year 2026-H2 or future)
    inc_res = client.post(
        "/api/archives",
        headers=shop_a["owner_h"],
        json={"period_key": "2099-H1", "confirm_review": True},
    )
    assert inc_res.status_code == 400

    # confirm_review=true is required
    no_conf = client.post(
        "/api/archives",
        headers=shop_a["owner_h"],
        json={"period_key": "2025-H1", "confirm_review": False},
    )
    assert no_conf.status_code == 400

    # Billing Staff denied all archive endpoints; Viewer denied POST
    assert client.get("/api/archives", headers=shop_a["billing_h"]).status_code == 403
    assert client.post("/api/archives", headers=shop_a["billing_h"], json={"period_key": "2025-H1", "confirm_review": True}).status_code == 403
    assert client.post("/api/archives", headers=shop_a["viewer_h"], json={"period_key": "2025-H1", "confirm_review": True}).status_code == 403

    # Pending periods lists 2025-H1
    list_res = client.get("/api/archives", headers=shop_a["owner_h"])
    assert list_res.status_code == 200
    assert any(p["key"] == "2025-H1" for p in list_res.get_json()["pending_periods"])

    # Create archive (Admin)
    create_res = client.post(
        "/api/archives",
        headers=shop_a["admin_h"],
        json={"period_key": "2025-H1", "confirm_review": True, "notes": "Reviewed H1 2025"},
    )
    assert create_res.status_code == 201
    arc = create_res.get_json()["archive"]
    assert arc["period_key"] == "2025-H1"
    assert arc["record_counts"]["invoices"] == 1
    assert inv["id"] in arc["invoice_ids"]

    # Duplicate archive rejected with 409
    dup_res = client.post(
        "/api/archives",
        headers=shop_a["owner_h"],
        json={"period_key": "2025-H1", "confirm_review": True},
    )
    assert dup_res.status_code == 409

    # Original invoice remains untouched (non-destructive)
    assert client.get(f"/api/invoices/{inv['id']}", headers=shop_a["owner_h"]).status_code == 200

    # Viewer can list, view, and download backup; Shop B gets 404
    assert client.get(f"/api/archives/{arc['id']}", headers=shop_a["viewer_h"]).status_code == 200
    assert client.get(f"/api/archives/{arc['id']}", headers=shop_b["owner_h"]).status_code == 404
    assert client.get(f"/api/archives/{arc['id']}/backup", headers=shop_b["owner_h"]).status_code == 404
    assert client.get(f"/api/archives/{arc['id']}/backup", headers=shop_a["billing_h"]).status_code == 403

    bk_res = client.get(f"/api/archives/{arc['id']}/backup", headers=shop_a["viewer_h"])
    assert bk_res.status_code == 200
    assert "attachment; filename=" in bk_res.headers.get("Content-Disposition", "")
    bk = json.loads(bk_res.data.decode("utf-8"))
    assert bk["schema_version"] == "autoparts-pro-backup-v1"
    assert bk["shop"]["id"] == shop_a["shop"].id
    assert bk["archive"]["id"] == arc["id"]
    assert len(bk["records"]["invoices"]) == 1
    assert bk["records"]["invoices"][0]["id"] == inv["id"]

    # Archive endpoints are immutable: PATCH and DELETE return 405
    assert client.patch(f"/api/archives/{arc['id']}", headers=shop_a["owner_h"], json={"notes": "edit"}).status_code == 405
    assert client.delete(f"/api/archives/{arc['id']}", headers=shop_a["owner_h"]).status_code == 405


def test_pending_archive_periods_across_year_boundaries(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="yb@shop.local", shop_name="Year Boundary Spares")

    # 2025-12-31 18:00 UTC == 2025-12-31 23:30 IST (2025-H2)
    # 2025-12-31 19:00 UTC == 2026-01-01 00:30 IST (2026-H1)
    with api_app.app_context():
        db.session.add_all(
            [
                Invoice(
                    shop_id=shop_a["shop"].id,
                    invoice_number="YB-2025",
                    customer_name="C1",
                    customer_phone="",
                    issued_at=datetime(2025, 12, 31, 18, 0, 0),
                    subtotal=Decimal("100.00"),
                    discount_amount=Decimal("0.00"),
                    tax_amount=Decimal("18.00"),
                    total_amount=Decimal("118.00"),
                    paid_amount=Decimal("118.00"),
                    payment_method="Cash",
                    return_status="none",
                ),
                Invoice(
                    shop_id=shop_a["shop"].id,
                    invoice_number="YB-2026",
                    customer_name="C2",
                    customer_phone="",
                    issued_at=datetime(2025, 12, 31, 19, 0, 0),
                    subtotal=Decimal("100.00"),
                    discount_amount=Decimal("0.00"),
                    tax_amount=Decimal("18.00"),
                    total_amount=Decimal("118.00"),
                    paid_amount=Decimal("118.00"),
                    payment_method="Cash",
                    return_status="none",
                ),
            ]
        )
        db.session.commit()

    res = client.get("/api/archives", headers=shop_a["owner_h"])
    assert res.status_code == 200
    pending_keys = [p["key"] for p in res.get_json()["pending_periods"]]
    assert "2025-H2" in pending_keys
    assert "2026-H1" in pending_keys


def test_archive_audit_atomicity_rollback(api_app, monkeypatch):
    shop_a = _create_shop_with_roles(api_app, email="rbk@shop.local", shop_name="Rollback Archive")

    with api_app.app_context():
        orig_add = db.session.add

        def _fail_audit(obj):
            if isinstance(obj, AuditLog):
                raise RuntimeError("Simulated AuditLog failure")
            return orig_add(obj)

        monkeypatch.setattr(db.session, "add", _fail_audit)
        with pytest.raises(RuntimeError, match="Simulated AuditLog failure"):
            create_archive(
                shop_id=shop_a["shop"].id,
                actor_user_id=shop_a["owner"].id,
                actor_role="Shop Owner",
                payload={"period_key": "2024-H1", "confirm_review": True},
            )
        monkeypatch.undo()
        assert db.session.execute(select(SixMonthArchive).where(SixMonthArchive.shop_id == shop_a["shop"].id)).scalar_one_or_none() is None


def test_mysql_concurrent_archive_creation():
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url.startswith("mysql"):
        pytest.skip("Live MySQL DATABASE_URL not configured")

    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    sess = Session()
    try:
        u = User(full_name="Conc Owner", email=f"conc_arc_{os.getpid()}@shop.local", password_hash="x", is_active=True, is_verified=True, token_version=1)
        sess.add(u)
        sess.flush()
        shop = Shop(name="Conc Archive Shop", owner_user_id=u.id, is_active=True)
        sess.add(shop)
        sess.commit()
        shop_id, user_id = shop.id, u.id
    finally:
        sess.close()

    app = create_app("testing", config_overrides={"SQLALCHEMY_DATABASE_URI": db_url, "APP_TIMEZONE": "Asia/Kolkata"})

    def _worker(_idx):
        with app.app_context():
            try:
                create_archive(
                    shop_id=shop_id,
                    actor_user_id=user_id,
                    actor_role="Shop Owner",
                    payload={"period_key": "2024-H2", "confirm_review": True},
                )
                return "created"
            except ArchiveConflictError:
                return "conflict"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_worker, [1, 2]))
        assert sorted(results) == ["conflict", "created"]
    finally:
        cleanup = Session()
        try:
            cleanup.query(AuditLog).filter_by(shop_id=shop_id).delete()
            cleanup.query(SixMonthArchive).filter_by(shop_id=shop_id).delete()
            cleanup.query(Shop).filter_by(id=shop_id).delete()
            cleanup.query(User).filter_by(id=user_id).delete()
            cleanup.commit()
        finally:
            cleanup.close()
            engine.dispose()
