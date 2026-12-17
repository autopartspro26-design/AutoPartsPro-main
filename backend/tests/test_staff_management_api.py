from datetime import timedelta
import logging

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, Shop, ShopStaff, StaffInvitation, User
from app.models.base import utc_now
from app.services import EmailDeliveryError, RateLimitExceededError, create_access_token, get_test_outbox, hash_opaque_token


@pytest.fixture()
def staff_app():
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


def _setup_shop_roles(app, *, email="owner@staff.local", shop_name="Staff Spares"):
    client = app.test_client()
    assert client.post(
        "/api/auth/register",
        json={
            "shop_name": shop_name,
            "full_name": "Vikram Owner",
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

    return {
        "shop": shop,
        "owner": owner,
        "admin_s": admin_s,
        "bill_s": bill_s,
        "view_s": view_s,
        "owner_tok": create_access_token(user_id=owner.id, shop_id=shop.id, token_version=owner.token_version),
        "admin_tok": create_access_token(user_id=admin_u.id, shop_id=shop.id, token_version=admin_u.token_version),
        "billing_tok": create_access_token(user_id=bill_u.id, shop_id=shop.id, token_version=bill_u.token_version),
        "viewer_tok": create_access_token(user_id=view_u.id, shop_id=shop.id, token_version=view_u.token_version),
    }


def test_staff_authorization_matrix_and_cross_shop_isolation(staff_app):
    s1 = _setup_shop_roles(staff_app, email="s1@staff.local", shop_name="Shop One")
    s2 = _setup_shop_roles(staff_app, email="s2@staff.local", shop_name="Shop Two")
    client = staff_app.test_client()

    # Billing Staff & Viewer forbidden (403) on all staff management endpoints
    for tok in (s1["billing_tok"], s1["viewer_tok"]):
        assert client.get("/api/staff", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
        assert client.get(f"/api/staff/{s1['bill_s'].id}", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
        assert client.post("/api/staff/invitations", json={"email": "x@y.com", "name": "X Y", "role": "Viewer"}, headers={"Authorization": f"Bearer {tok}"}).status_code == 403

    # Owner & Admin can list and inspect shop 1 staff
    assert client.get("/api/staff", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 200
    assert client.get("/api/staff", headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 200
    assert client.get(f"/api/staff/{s1['bill_s'].id}", headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 200

    # Cross-shop access returns 404
    assert client.get(f"/api/staff/{s2['bill_s'].id}", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 404
    assert client.patch(f"/api/staff/{s2['bill_s'].id}/role", json={"role": "Viewer"}, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 404
    assert client.patch(f"/api/staff/{s2['bill_s'].id}/status", json={"is_active": False}, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 404

    # Cannot invite Shop Owner; Admin cannot invite Admin
    assert client.post("/api/staff/invitations", json={"email": "o@x.local", "name": "New Owner", "role": "Shop Owner"}, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 403
    assert client.post("/api/staff/invitations", json={"email": "a@x.local", "name": "New Admin", "role": "Admin"}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 403

    # Admin cannot escalate Billing Staff to Admin or modify Admin/Owner
    assert client.patch(f"/api/staff/{s1['bill_s'].id}/role", json={"role": "Admin"}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 403
    assert client.patch(f"/api/staff/{s1['admin_s'].id}/status", json={"is_active": False}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 403

    # Self-deactivation & last active Shop Owner protection
    owner_staff = db.session.execute(select(ShopStaff).where(ShopStaff.shop_id == s1["shop"].id, ShopStaff.role == "Shop Owner")).scalar_one()
    assert client.patch(f"/api/staff/{owner_staff.id}/status", json={"is_active": False}, headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 403
    assert client.patch(f"/api/staff/{s1['admin_s'].id}/status", json={"is_active": False}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 403
    assert client.patch(f"/api/staff/{s1['admin_s'].id}/role", json={"role": "Viewer"}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 403


def test_invitation_lifecycle_new_and_existing_verified_users(staff_app, caplog):
    caplog.set_level(logging.DEBUG)
    s1 = _setup_shop_roles(staff_app, email="inv1@staff.local", shop_name="Invite Shop 1")
    s2 = _setup_shop_roles(staff_app, email="inv2@staff.local", shop_name="Invite Shop 2")
    client = staff_app.test_client()

    # 1. Invite a brand-new user as Billing Staff
    get_test_outbox(staff_app).clear()
    r_inv = client.post(
        "/api/staff/invitations",
        json={"email": "newbie@staff.local", "name": "Newbie Staff", "role": "Billing Staff"},
        headers={"Authorization": f"Bearer {s1['admin_tok']}"},
    )
    assert r_inv.status_code == 201
    inv_body = r_inv.get_json()["invitation"]
    assert "token" not in inv_body and "token_hash" not in inv_body
    raw_tok_1 = get_test_outbox(staff_app)[-1]["token"]
    assert raw_tok_1 not in caplog.text

    # Immediate resend hits 60s cooldown (429) without sending email
    r_cool = client.post(
        f"/api/staff/invitations/{inv_body['id']}/resend",
        headers={"Authorization": f"Bearer {s1['admin_tok']}"},
    )
    assert r_cool.status_code == 429

    # Backdate last_sent_at past 60s cooldown -> resend succeeds, rotates token, invalidates raw_tok_1
    inv_row = db.session.get(StaffInvitation, inv_body["id"])
    inv_row.last_sent_at = utc_now() - timedelta(seconds=65)
    db.session.commit()

    r_resend = client.post(
        f"/api/staff/invitations/{inv_body['id']}/resend",
        headers={"Authorization": f"Bearer {s1['admin_tok']}"},
    )
    assert r_resend.status_code == 200
    raw_tok_2 = get_test_outbox(staff_app)[-1]["token"]
    assert raw_tok_2 != raw_tok_1

    # Old token rejected, wrong email rejected
    assert client.post("/api/staff/invitations/accept", json={"token": raw_tok_1, "email": "newbie@staff.local", "password": "StrongPassword#2026"}).status_code == 400
    assert client.post("/api/staff/invitations/accept", json={"token": raw_tok_2, "email": "wrong@staff.local", "password": "StrongPassword#2026"}).status_code == 400

    # Accept with matching email + strong password -> creates unverified User + ShopStaff + sends verification email
    get_test_outbox(staff_app).clear()
    acc = client.post(
        "/api/staff/invitations/accept",
        json={"token": raw_tok_2, "email": "newbie@staff.local", "full_name": "Newbie Staff", "password": "StrongPassword#2026"},
    )
    assert acc.status_code == 200
    assert acc.get_json()["requires_email_verification"] is True
    assert acc.get_json()["staff"]["role"] == "Billing Staff"

    # Replay rejected
    assert client.post("/api/staff/invitations/accept", json={"token": raw_tok_2, "email": "newbie@staff.local", "password": "StrongPassword#2026"}).status_code == 400

    # Verify email and confirm user can log in to Invite Shop 1
    raw_verify = get_test_outbox(staff_app)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": "newbie@staff.local", "otp": raw_verify}).status_code == 200
    login_res = client.post("/api/auth/login", json={"email": "newbie@staff.local", "password": "StrongPassword#2026"})
    assert login_res.status_code == 200
    assert login_res.get_json()["shops"][0]["id"] == s1["shop"].id

    # 2. Invite an EXISTING verified user (from Shop 2) into Shop 1 as Admin
    get_test_outbox(staff_app).clear()
    r_ex = client.post(
        "/api/staff/invitations",
        json={"email": "inv2@staff.local", "name": "Cross Shop Admin", "role": "Admin"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert r_ex.status_code == 201
    tok_ex = get_test_outbox(staff_app)[-1]["token"]
    acc_ex = client.post(
        "/api/staff/invitations/accept",
        json={"token": tok_ex, "email": "inv2@staff.local"},
    )
    assert acc_ex.status_code == 200
    assert acc_ex.get_json()["requires_email_verification"] is False
    assert acc_ex.get_json()["staff"]["role"] == "Admin"


def test_invitation_revoke_expiry_email_failure_and_membership_changes(staff_app, monkeypatch):
    s1 = _setup_shop_roles(staff_app, email="m1@staff.local", shop_name="Mgmt Shop")
    client = staff_app.test_client()

    # Revoke invitation (and verify revoked cannot be resent -> 409)
    get_test_outbox(staff_app).clear()
    inv_id = client.post(
        "/api/staff/invitations",
        json={"email": "rev@staff.local", "name": "Rev User", "role": "Viewer"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    ).get_json()["invitation"]["id"]
    raw_rev = get_test_outbox(staff_app)[-1]["token"]
    assert client.delete(f"/api/staff/invitations/{inv_id}", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 200
    assert client.post(f"/api/staff/invitations/{inv_id}/resend", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 409
    assert client.post("/api/staff/invitations/accept", json={"token": raw_rev, "email": "rev@staff.local", "password": "StrongPassword#2026"}).status_code == 400

    # Expired invitation cannot be accepted OR resent (409), and token_hash stays unchanged
    get_test_outbox(staff_app).clear()
    inv_exp_id = client.post(
        "/api/staff/invitations",
        json={"email": "exp@staff.local", "name": "Exp User", "role": "Viewer"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    ).get_json()["invitation"]["id"]
    raw_exp = get_test_outbox(staff_app)[-1]["token"]
    inv_row = db.session.get(StaffInvitation, inv_exp_id)
    inv_row.expires_at = utc_now() - timedelta(hours=1)
    inv_row.last_sent_at = utc_now() - timedelta(hours=2)
    db.session.commit()
    exp_hash_before = inv_row.token_hash
    get_test_outbox(staff_app).clear()
    assert client.post(f"/api/staff/invitations/{inv_exp_id}/resend", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 409
    assert db.session.get(StaffInvitation, inv_exp_id).token_hash == exp_hash_before
    assert get_test_outbox(staff_app) == []
    assert client.post("/api/staff/invitations/accept", json={"token": raw_exp, "email": "exp@staff.local", "password": "StrongPassword#2026"}).status_code == 400

    # SMTP failure during create -> 503, invitation safely compensated (revoked), audit logged
    from app.services import staff_service
    orig_send = staff_service.send_staff_invitation_email
    monkeypatch.setattr(staff_service, "send_staff_invitation_email", lambda **_kw: (_ for _ in ()).throw(EmailDeliveryError("smtp down")))
    r_mail_err = client.post(
        "/api/staff/invitations",
        json={"email": "failmail@staff.local", "name": "Fail Mail", "role": "Viewer"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert r_mail_err.status_code == 503
    failed_inv = db.session.execute(select(StaffInvitation).where(StaffInvitation.invited_email == "failmail@staff.local")).scalar_one()
    assert failed_inv.revoked_at is not None and failed_inv.last_sent_at is None

    # Create working invitation, backdate cooldown, fail resend SMTP -> previous token restored!
    monkeypatch.setattr(staff_service, "send_staff_invitation_email", orig_send)
    get_test_outbox(staff_app).clear()
    ok_inv = client.post(
        "/api/staff/invitations",
        json={"email": "keepalive@staff.local", "name": "Keep Alive", "role": "Viewer"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    ).get_json()["invitation"]
    prev_tok = get_test_outbox(staff_app)[-1]["token"]
    ok_row = db.session.get(StaffInvitation, ok_inv["id"])
    ok_row.last_sent_at = utc_now() - timedelta(seconds=65)
    db.session.commit()

    monkeypatch.setattr(staff_service, "send_staff_invitation_email", lambda **_kw: (_ for _ in ()).throw(EmailDeliveryError("smtp down")))
    assert client.post(f"/api/staff/invitations/{ok_inv['id']}/resend", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 503
    db.session.expire_all()
    assert db.session.get(StaffInvitation, ok_inv["id"]).token_hash == hash_opaque_token(prev_tok)

    # Restore email sender & verify no open DB transaction during SMTP call
    tx_states = []

    def _checked_send(**kw):
        tx_states.append(db.session().in_transaction())
        return orig_send(**kw)

    monkeypatch.setattr(staff_service, "send_staff_invitation_email", _checked_send)
    assert client.post(f"/api/staff/invitations/{ok_inv['id']}/resend", headers={"Authorization": f"Bearer {s1['owner_tok']}"}).status_code == 200
    assert tx_states == [False]

    # Stale compensation cannot revoke a newer/rotated invitation
    staff_service._compensate_created_invitation(
        shop_id=s1["shop"].id,
        invitation_id=ok_inv["id"],
        token_hash=hash_opaque_token(prev_tok),
        actor_user_id=s1["owner"].id,
        actor_role="Shop Owner",
    )
    assert db.session.get(StaffInvitation, ok_inv["id"]).revoked_at is None

    # Role change, deactivation, reactivation + AuditLogs
    assert client.patch(f"/api/staff/{s1['bill_s'].id}/role", json={"role": "Viewer"}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 200
    assert client.patch(f"/api/staff/{s1['bill_s'].id}/status", json={"is_active": False}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 200
    assert client.patch(f"/api/staff/{s1['bill_s'].id}/status", json={"is_active": True}, headers={"Authorization": f"Bearer {s1['admin_tok']}"}).status_code == 200

    audits = db.session.execute(select(AuditLog).where(AuditLog.shop_id == s1["shop"].id)).scalars().all()
    event_types = {a.event_type for a in audits}
    assert {"staff_invitation_created", "staff_invitation_resent", "staff_invitation_revoked", "staff_invitation_delivery_failed", "staff_role_changed", "staff_deactivated", "staff_reactivated"}.issubset(event_types)


def test_invitation_per_shop_and_per_actor_rate_limits(staff_app):
    staff_app.config["STAFF_INVITE_CREATE_MAX_PER_ACTOR_HOUR"] = 2
    staff_app.config["STAFF_INVITE_CREATE_MAX_PER_SHOP_HOUR"] = 3
    s1 = _setup_shop_roles(staff_app, email="rl@staff.local", shop_name="RL Shop")
    client = staff_app.test_client()

    # Actor limit (2) hits 429 on 3rd create
    for idx in range(2):
        r = client.post(
            "/api/staff/invitations",
            json={"email": f"rl{idx}@staff.local", "name": f"RL {idx}", "role": "Viewer"},
            headers={"Authorization": f"Bearer {s1['owner_tok']}"},
        )
        assert r.status_code == 201
    r_actor_429 = client.post(
        "/api/staff/invitations",
        json={"email": "rl2@staff.local", "name": "RL 2", "role": "Viewer"},
        headers={"Authorization": f"Bearer {s1['owner_tok']}"},
    )
    assert r_actor_429.status_code == 429

    # Another actor (Admin) can create 1 more (shop count=3), then 4th hits shop limit (429)
    assert client.post(
        "/api/staff/invitations",
        json={"email": "rl3@staff.local", "name": "RL 3", "role": "Viewer"},
        headers={"Authorization": f"Bearer {s1['admin_tok']}"},
    ).status_code == 201
    assert client.post(
        "/api/staff/invitations",
        json={"email": "rl4@staff.local", "name": "RL 4", "role": "Viewer"},
        headers={"Authorization": f"Bearer {s1['admin_tok']}"},
    ).status_code == 429
