from datetime import timedelta
import uuid

import jwt
import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, AuthActionToken, RefreshToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services import (
    decode_access_token,
    get_test_outbox,
    hash_opaque_token,
    verify_csrf_token,
)


@pytest.fixture()
def session_app():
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


def _issue_handoff(client, email="session@shop.local"):
    reg = client.post(
        "/api/auth/register",
        json={
            "shop_name": "Session Spares",
            "full_name": "Vikram Session",
            "email": email,
            "password": "StrongPassword#2026",
        },
    )
    assert reg.status_code == 202
    raw_verify = get_test_outbox(client.application)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": raw_verify}).status_code == 200

    login_res = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword#2026"},
    )
    assert login_res.status_code == 200
    login_body = login_res.get_json()
    shop_id = login_body["shops"][0]["id"]

    sel_res = client.post(
        "/api/auth/select-shop",
        json={"pre_auth_token": login_body["pre_auth_token"], "shop_id": shop_id},
    )
    assert sel_res.status_code == 200
    handoff_token = sel_res.get_json()["handoff_token"]

    user = db.session.execute(select(User).where(User.email == email)).scalar_one()
    return user, shop_id, handoff_token, login_body["pre_auth_token"]


def _parse_cookies(res):
    cookies = {}
    for header in res.headers.getlist("Set-Cookie"):
        name_val = header.split(";", 1)[0]
        name, val = name_val.split("=", 1)
        cookies[name] = header
    return cookies, {h.split(";", 1)[0].split("=", 1)[0]: h.split(";", 1)[0].split("=", 1)[1] for h in res.headers.getlist("Set-Cookie")}


def test_session_creation_success_cookies_jwt_csrf_and_audit(session_app):
    client = session_app.test_client()
    user, shop_id, handoff_token, _ = _issue_handoff(client)

    long_ua = "Agent/" + ("x" * 300)
    res = client.post(
        "/api/auth/session",
        json={"handoff_token": handoff_token},
        headers={"User-Agent": long_ua},
    )
    assert res.status_code == 200
    body = res.get_json()

    # Response structure & no secret/digest leaks
    assert body["expires_in_seconds"] == 900
    assert body["user"] == {"id": user.id, "full_name": "Vikram Session", "email": "session@shop.local"}
    assert body["shop"] == {"id": shop_id, "name": "Session Spares"}
    assert body["role"] == "Shop Owner"
    assert "refresh_token" not in body
    assert "password_hash" not in body["user"]
    assert "token_hash" not in body

    # JWT claims & lifetime
    decoded = decode_access_token(body["access_token"])
    assert decoded["user_id"] == user.id
    assert decoded["shop_id"] == shop_id
    assert decoded["token_version"] == user.token_version
    assert decoded["exp"] - decoded["iat"] == 900
    raw_claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert set(raw_claims.keys()) == {"sub", "sid", "tv", "jti", "iat", "exp"}
    assert "role" not in raw_claims and "email" not in raw_claims

    # Cookies & flags
    raw_headers, cookie_vals = _parse_cookies(res)
    rt_header = raw_headers["refresh_token"]
    csrf_header = raw_headers["csrf_token"]
    assert "HttpOnly" in rt_header
    assert "Path=/api/auth" in rt_header
    assert "Max-Age=1209600" in rt_header
    assert "SameSite=Lax" in rt_header
    assert "Secure" not in rt_header
    assert "HttpOnly" not in csrf_header
    assert "Path=/" in csrf_header
    assert "Path=/api/auth" not in csrf_header
    assert "SameSite=Lax" in csrf_header
    assert "Secure" not in csrf_header
    assert cookie_vals["csrf_token"] == body["csrf_token"]

    # RefreshToken stored as SHA-256 digest (not raw token), UUID family, truncated UA
    rt_row = db.session.execute(select(RefreshToken).where(RefreshToken.user_id == user.id)).scalar_one()
    raw_refresh = cookie_vals["refresh_token"]
    assert rt_row.token_hash == hash_opaque_token(raw_refresh)
    assert rt_row.token_hash != raw_refresh
    assert rt_row.shop_id == shop_id
    assert len(rt_row.user_agent) == 255
    assert uuid.UUID(rt_row.family_id).version == 4
    delta_secs = (rt_row.expires_at - rt_row.created_at).total_seconds()
    assert 14 * 86400 - 10 <= delta_secs <= 14 * 86400 + 10

    # CSRF bound to family_id + refresh_token.id & SECRET_KEY
    secret = session_app.config["SECRET_KEY"]
    assert verify_csrf_token(token=body["csrf_token"], family_id=rt_row.family_id, refresh_token_id=rt_row.id, secret_key=secret) is True
    assert verify_csrf_token(token=body["csrf_token"], family_id=rt_row.family_id, refresh_token_id=rt_row.id + 1, secret_key=secret) is False
    assert verify_csrf_token(token=body["csrf_token"], family_id=str(uuid.uuid4()), refresh_token_id=rt_row.id, secret_key=secret) is False
    assert verify_csrf_token(token=body["csrf_token"] + "x", family_id=rt_row.family_id, refresh_token_id=rt_row.id, secret_key=secret) is False
    assert verify_csrf_token(token=body["csrf_token"], family_id=rt_row.family_id, refresh_token_id=rt_row.id, secret_key="wrong-secret") is False

    # AuditLog recorded atomically
    audit = db.session.execute(
        select(AuditLog).where(AuditLog.shop_id == shop_id, AuditLog.event_type == "session_created")
    ).scalar_one()
    assert audit.user_id == user.id
    assert audit.actor_role == "Shop Owner"

    # Consumed handoff cannot be replayed
    replay = client.post("/api/auth/session", json={"handoff_token": handoff_token})
    assert replay.status_code == 401


def test_session_creation_rejects_invalid_expired_and_inactive_states(session_app):
    client = session_app.test_client()
    user, shop_id, handoff_token, pre_auth = _issue_handoff(client, email="edge_sess@shop.local")

    # Invalid / wrong-purpose / privileged fields rejected
    assert client.post("/api/auth/session", json={"handoff_token": "bogus"}).status_code == 401
    assert client.post("/api/auth/session", json={"handoff_token": pre_auth}).status_code == 401
    assert client.post("/api/auth/session", json={"handoff_token": handoff_token, "shop_id": 999}).status_code == 400

    # Expired handoff rejected
    row = db.session.execute(
        select(AuthActionToken).where(AuthActionToken.token_hash == hash_opaque_token(handoff_token))
    ).scalar_one()
    row.expires_at = utc_now() - timedelta(seconds=5)
    db.session.commit()
    assert client.post("/api/auth/session", json={"handoff_token": handoff_token}).status_code == 401

    # Fresh handoff, then test inactive user / unverified user / inactive membership / inactive shop
    for attr_fn in (
        lambda u, s, m: setattr(u, "is_active", False),
        lambda u, s, m: setattr(u, "is_verified", False),
        lambda u, s, m: setattr(m, "is_active", False),
        lambda u, s, m: setattr(s, "is_active", False),
    ):
        # Reset states & issue fresh handoff
        u = db.session.get(User, user.id)
        s = db.session.get(Shop, shop_id)
        m = db.session.execute(select(ShopStaff).where(ShopStaff.user_id == u.id, ShopStaff.shop_id == s.id)).scalar_one()
        u.is_active = True
        u.is_verified = True
        s.is_active = True
        m.is_active = True
        db.session.commit()

        login_res = client.post(
            "/api/auth/login",
            json={"email": "edge_sess@shop.local", "password": "StrongPassword#2026"},
        )
        sel_res = client.post(
            "/api/auth/select-shop",
            json={"pre_auth_token": login_res.get_json()["pre_auth_token"], "shop_id": shop_id},
        )
        fresh_ho = sel_res.get_json()["handoff_token"]

        attr_fn(u, s, m)
        db.session.commit()
        assert client.post("/api/auth/session", json={"handoff_token": fresh_ho}).status_code == 401


def test_session_cookie_secure_flag_in_production_mode():
    prod_app = create_app(
        "production",
        config_overrides={
            "SECRET_KEY": "prod-secret-key-at-least-32-bytes-long-1",
            "JWT_SECRET_KEY": "prod-jwt-secret-key-at-least-32-bytes-long-2",
            "DATABASE_URL": "mysql+pymysql://user:pass@127.0.0.1:3306/autoparts_pro",
            "REDIS_URL": "redis://127.0.0.1:6379/0",
            "SMTP_HOST": "smtp.gmail.com",
            "SMTP_PORT": 587,
            "SMTP_USERNAME": "autopartspro26@gmail.com",
            "SMTP_PASSWORD": "app-password-secret",
            "SMTP_USE_TLS": True,
            "EMAIL_FROM": "autopartspro26@gmail.com",
            "FRONTEND_ORIGINS": ["https://app.autopartspro.com"],
            "FRONTEND_APP_URL": "https://app.autopartspro.com",
        },
    )
    assert prod_app.config["AUTH_COOKIE_SECURE"] is True
    assert prod_app.config["AUTH_COOKIE_SAMESITE"] == "Lax"
