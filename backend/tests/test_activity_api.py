from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, Shop, ShopStaff, User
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
        "admin": admin_user,
        "owner_h": _auth_header(owner),
        "admin_h": _auth_header(admin_user),
        "billing_h": _auth_header(billing_user),
        "viewer_h": _auth_header(viewer_user),
    }


def test_activity_logs_permissions_filters_ordering_redaction_and_immutability(api_app):
    client = api_app.test_client()
    shop_a = _create_shop_with_roles(api_app, email="aa@shop.local", shop_name="Shop A")
    shop_b = _create_shop_with_roles(api_app, email="ab@shop.local", shop_name="Shop B")

    assert client.get("/api/activity-logs").status_code == 401

    with api_app.app_context():
        t1 = datetime(2026, 12, 1, 9, 0, 0)
        t2 = datetime(2026, 12, 5, 12, 0, 0)
        l1 = AuditLog(
            shop_id=shop_a["shop"].id,
            event_type="product_created",
            entity_type="product",
            entity_id=1,
            entity_label="100% Synthetic Oil",
            summary="Created 100% Synthetic Oil",
            details_json={"sku": "OIL-1", "access_token": "super-secret-jwt", "nested": {"password": "pw"}},
            user_id=shop_a["owner"].id,
            actor_role="Shop Owner",
            occurred_at=t1,
        )
        l2 = AuditLog(
            shop_id=shop_a["shop"].id,
            event_type="invoice_created",
            entity_type="invoice",
            entity_id=10,
            entity_label="INV-001",
            summary="Created INV-001",
            details_json={"total": "118.00"},
            user_id=shop_a["admin"].id,
            actor_role="Admin",
            occurred_at=t2,
        )
        l3 = AuditLog(
            shop_id=shop_a["shop"].id,
            event_type="invoice_returned",
            entity_type="invoice_return",
            entity_id=11,
            entity_label="INV-001",
            summary="Returned INV-001",
            details_json={"refund": "118.00"},
            user_id=shop_a["owner"].id,
            actor_role="Shop Owner",
            occurred_at=t2,
        )
        lb = AuditLog(
            shop_id=shop_b["shop"].id,
            event_type="product_created",
            entity_type="product",
            entity_id=99,
            entity_label="Shop B Secret",
            summary="Shop B event",
            details_json={},
            user_id=shop_b["owner"].id,
            actor_role="Shop Owner",
            occurred_at=t2,
        )
        db.session.add_all([l1, l2, l3, lb])
        db.session.commit()
        l1_id, l2_id, l3_id, lb_id = l1.id, l2.id, l3.id, lb.id

    # Role permissions
    assert client.get("/api/activity-logs", headers=shop_a["owner_h"]).status_code == 200
    assert client.get("/api/activity-logs", headers=shop_a["admin_h"]).status_code == 200
    assert client.get("/api/activity-logs", headers=shop_a["billing_h"]).status_code == 403
    assert client.get("/api/activity-logs", headers=shop_a["viewer_h"]).status_code == 403
    assert client.get(f"/api/activity-logs/{l1_id}", headers=shop_a["billing_h"]).status_code == 403
    assert client.get(f"/api/activity-logs/{l1_id}", headers=shop_a["viewer_h"]).status_code == 403

    # Ordering: occurred_at DESC, id DESC -> l3, l2, l1 (plus registration audit logs from earlier)
    all_items = client.get("/api/activity-logs?per_page=100", headers=shop_a["owner_h"]).get_json()["items"]
    ids = [it["id"] for it in all_items]
    assert ids.index(l3_id) < ids.index(l2_id) < ids.index(l1_id)
    assert lb_id not in ids

    # Secret/token redaction
    d1 = client.get(f"/api/activity-logs/{l1_id}", headers=shop_a["admin_h"]).get_json()["activity"]
    assert d1["details"]["access_token"] == "[REDACTED]"
    assert d1["details"]["nested"]["password"] == "[REDACTED]"
    assert d1["details"]["sku"] == "OIL-1"

    # Filters & escaped LIKE search
    assert [i["id"] for i in client.get("/api/activity-logs?q=100%25", headers=shop_a["owner_h"]).get_json()["items"]] == [l1_id]
    assert [i["id"] for i in client.get("/api/activity-logs?event_type=invoice_created", headers=shop_a["owner_h"]).get_json()["items"]] == [l2_id]
    assert [i["id"] for i in client.get("/api/activity-logs?entity_type=invoice_return", headers=shop_a["owner_h"]).get_json()["items"]] == [l3_id]
    assert [i["id"] for i in client.get(f"/api/activity-logs?actor_user_id={shop_a['admin'].id}", headers=shop_a["owner_h"]).get_json()["items"]] == [l2_id]
    assert [i["id"] for i in client.get("/api/activity-logs?actor_role=Admin", headers=shop_a["owner_h"]).get_json()["items"]] == [l2_id]
    assert [i["id"] for i in client.get("/api/activity-logs?date_from=2026-12-01&date_to=2026-12-02", headers=shop_a["owner_h"]).get_json()["items"]] == [l1_id]

    # Pagination & validation
    assert client.get("/api/activity-logs?page=0", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/activity-logs?per_page=101", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/activity-logs?actor_user_id=0", headers=shop_a["owner_h"]).status_code == 400
    assert client.get("/api/activity-logs?date_from=2026-12-06&date_to=2026-12-01", headers=shop_a["owner_h"]).status_code == 400

    # Cross-shop 404 & append-only immutability
    assert client.get(f"/api/activity-logs/{lb_id}", headers=shop_a["owner_h"]).status_code == 404
    assert client.get("/api/activity-logs/999999", headers=shop_a["owner_h"]).status_code == 404
    assert client.patch(f"/api/activity-logs/{l1_id}", headers=shop_a["owner_h"], json={}).status_code == 405
    assert client.delete(f"/api/activity-logs/{l1_id}", headers=shop_a["owner_h"]).status_code == 405
