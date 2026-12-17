from datetime import timedelta
import logging

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, AuthActionToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services import get_test_outbox, hash_opaque_token, hash_password


@pytest.fixture()
def login_app():
    app = create_app(
        "testing",
        config_overrides={
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
            "LOGIN_MAX_ATTEMPTS_PER_15M": 5,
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


def _create_verified_user_with_shops(client, email="multi@shop.local", shop_count=2):
    res = client.post(
        "/api/auth/register",
        json={
            "shop_name": "Primary Spares",
            "full_name": "Vikram User",
            "email": email,
            "password": "StrongPassword#2026",
        },
    )
    assert res.status_code == 202
    raw_verify = get_test_outbox(client.application)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": raw_verify}).status_code == 200

    user = db.session.execute(select(User).where(User.email == email)).scalar_one()
    if shop_count > 1:
        for idx in range(2, shop_count + 1):
            extra_shop = Shop(name=f"Branch Spares {idx}", is_active=True)
            db.session.add(extra_shop)
            db.session.flush()
            db.session.add(
                ShopStaff(
                    shop_id=extra_shop.id,
                    user_id=user.id,
                    display_name=user.full_name,
                    role="Admin",
                    is_active=True,
                )
            )
        db.session.commit()
    return user


def test_login_generic_errors_and_rate_limit(login_app):
    client = login_app.test_client()

    # Unknown email
    r_unk = client.post("/api/auth/login", json={"email": "missing@shop.local", "password": "StrongPassword#2026"})
    assert r_unk.status_code == 401
    msg = r_unk.get_json()["error"]["message"]

    # Unverified user
    client.post(
        "/api/auth/register",
        json={
            "shop_name": "Unverified Shop",
            "full_name": "Unverified Owner",
            "email": "unverified@shop.local",
            "password": "StrongPassword#2026",
        },
    )
    r_unver = client.post("/api/auth/login", json={"email": "unverified@shop.local", "password": "StrongPassword#2026"})
    assert r_unver.status_code == 401
    assert r_unver.get_json()["error"]["message"] == msg

    # Verified user with wrong password
    user = _create_verified_user_with_shops(client, email="active@shop.local", shop_count=1)
    r_bad_pw = client.post("/api/auth/login", json={"email": "active@shop.local", "password": "WrongPassword#99"})
    assert r_bad_pw.status_code == 401
    assert r_bad_pw.get_json()["error"]["message"] == msg

    # Inactive user -> same generic 401
    user.is_active = False
    db.session.commit()
    r_inact = client.post("/api/auth/login", json={"email": "active@shop.local", "password": "StrongPassword#2026"})
    assert r_inact.status_code == 401
    assert r_inact.get_json()["error"]["message"] == msg

    # Account with no active memberships -> same generic 401
    user.is_active = True
    staff = db.session.execute(select(ShopStaff).where(ShopStaff.user_id == user.id)).scalar_one()
    staff.is_active = False
    db.session.commit()
    r_nomem = client.post("/api/auth/login", json={"email": "active@shop.local", "password": "StrongPassword#2026"})
    assert r_nomem.status_code == 401
    assert r_nomem.get_json()["error"]["message"] == msg

    # Privileged fields rejected
    r_priv = client.post(
        "/api/auth/login",
        json={"email": "active@shop.local", "password": "StrongPassword#2026", "shop_id": 1},
    )
    assert r_priv.status_code == 400

    # Rate limit triggers 429 after LOGIN_MAX_ATTEMPTS_PER_15M (5)
    for _ in range(2):
        client.post("/api/auth/login", json={"email": "active@shop.local", "password": "WrongPassword#99"})
    r_rl = client.post("/api/auth/login", json={"email": "active@shop.local", "password": "WrongPassword#99"})
    assert r_rl.status_code == 429


def test_login_pre_auth_and_select_shop_lifecycle(login_app, caplog):
    caplog.set_level(logging.DEBUG)
    client = login_app.test_client()
    user = _create_verified_user_with_shops(client, email="owner@multi.local", shop_count=2)

    # First login issues pre_auth token + 2 active shops (no JWT/refresh token)
    res1 = client.post("/api/auth/login", json={"email": "  OWNER@MULTI.LOCAL ", "password": "StrongPassword#2026"})
    assert res1.status_code == 200
    body1 = res1.get_json()
    assert body1["status"] == "pre_auth_required"
    assert body1["expires_in_seconds"] == 300
    assert len(body1["shops"]) == 2
    assert "access_token" not in body1 and "refresh_token" not in body1
    tok1 = body1["pre_auth_token"]
    assert tok1 not in caplog.text

    # Second login revokes old pre_auth challenge and issues a new one
    res2 = client.post("/api/auth/login", json={"email": "owner@multi.local", "password": "StrongPassword#2026"})
    assert res2.status_code == 200
    tok2 = res2.get_json()["pre_auth_token"]
    assert tok2 != tok1

    # Old pre_auth token rejected on select-shop
    target_shop_id = res2.get_json()["shops"][1]["id"]
    assert client.post("/api/auth/select-shop", json={"pre_auth_token": tok1, "shop_id": target_shop_id}).status_code == 401

    # Unauthorized shop_id rejected
    other_shop = Shop(name="Unauthorized Shop", is_active=True)
    db.session.add(other_shop)
    db.session.commit()
    assert client.post("/api/auth/select-shop", json={"pre_auth_token": tok2, "shop_id": other_shop.id}).status_code == 401

    # Valid shop selection consumes pre_auth and creates shop-bound session_handoff token
    sel = client.post("/api/auth/select-shop", json={"pre_auth_token": tok2, "shop_id": target_shop_id})
    assert sel.status_code == 200
    sel_body = sel.get_json()
    assert sel_body["status"] == "handoff_ready"
    assert sel_body["expires_in_seconds"] == 300
    assert sel_body["shop"]["id"] == target_shop_id
    assert "access_token" not in sel_body and "refresh_token" not in sel_body

    handoff_row = db.session.execute(
        select(AuthActionToken).where(AuthActionToken.token_hash == hash_opaque_token(sel_body["handoff_token"]))
    ).scalar_one()
    assert handoff_row.purpose == "session_handoff"
    assert handoff_row.user_id == user.id
    assert handoff_row.shop_id == target_shop_id
    assert handoff_row.used_at is None

    # AuditLog recorded
    audit = db.session.execute(
        select(AuditLog).where(AuditLog.shop_id == target_shop_id, AuditLog.event_type == "shop_selected")
    ).scalar_one()
    assert audit.user_id == user.id

    # Replay of tok2 rejected
    assert client.post("/api/auth/select-shop", json={"pre_auth_token": tok2, "shop_id": target_shop_id}).status_code == 401


def test_select_shop_rejects_expired_and_inactive_states(login_app):
    client = login_app.test_client()
    user = _create_verified_user_with_shops(client, email="edge@shop.local", shop_count=1)
    res = client.post("/api/auth/login", json={"email": "edge@shop.local", "password": "StrongPassword#2026"})
    tok = res.get_json()["pre_auth_token"]
    shop_id = res.get_json()["shops"][0]["id"]

    # Expired pre_auth rejected
    row = db.session.execute(
        select(AuthActionToken).where(AuthActionToken.token_hash == hash_opaque_token(tok))
    ).scalar_one()
    row.expires_at = utc_now() - timedelta(seconds=5)
    db.session.commit()
    assert client.post("/api/auth/select-shop", json={"pre_auth_token": tok, "shop_id": shop_id}).status_code == 401

    # Fresh token, then deactivate shop -> rejected
    res2 = client.post("/api/auth/login", json={"email": "edge@shop.local", "password": "StrongPassword#2026"})
    tok2 = res2.get_json()["pre_auth_token"]
    shop = db.session.get(Shop, shop_id)
    shop.is_active = False
    db.session.commit()
    assert client.post("/api/auth/select-shop", json={"pre_auth_token": tok2, "shop_id": shop_id}).status_code == 401


def test_dummy_hash_executes_argon2id_and_malformed_hash_fails_safely(login_app, monkeypatch):
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError

    from app.services import auth_login_service
    from app.services.password_service import needs_rehash

    dummy_hash = auth_login_service._DUMMY_ARGON2ID_HASH
    assert dummy_hash.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert needs_rehash(dummy_hash) is False

    # Verify dummy hash decodes cleanly and raises VerifyMismatchError (not InvalidHashError/VerificationError)
    observed = []
    orig_verify = PasswordHasher.verify

    def _spy_verify(self, stored_hash, password):
        try:
            return orig_verify(self, stored_hash, password)
        except Exception as exc:
            observed.append((stored_hash, type(exc)))
            raise

    monkeypatch.setattr(PasswordHasher, "verify", _spy_verify)

    client = login_app.test_client()
    r_unknown = client.post(
        "/api/auth/login",
        json={"email": "nonexistent@shop.local", "password": "SomePassword#2026"},
    )
    assert r_unknown.status_code == 401
    assert observed == [(dummy_hash, VerifyMismatchError)]

    # Malformed stored hash on a real user fails safely with indistinguishable 401
    user = _create_verified_user_with_shops(client, email="malformed@shop.local", shop_count=1)
    user.password_hash = "$argon2id$v=19$m=65536,t=3,p=4$invalid$broken"
    db.session.commit()

    r_malformed = client.post(
        "/api/auth/login",
        json={"email": "malformed@shop.local", "password": "StrongPassword#2026"},
    )
    assert r_malformed.status_code == 401
    assert r_malformed.get_json() == r_unknown.get_json()
