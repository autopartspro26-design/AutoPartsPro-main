from datetime import datetime, timedelta, timezone

import jwt
import pytest
from flask import jsonify
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app import create_app
from app.extensions import db
from app.models import Shop, ShopStaff, User
from app.services import create_access_token, get_test_outbox
from app.utils import get_current_auth, require_auth, require_roles

ALLOWED_ORIGIN = "http://localhost:8443"


@pytest.fixture()
def auth_mw_app():
    app = create_app(
        "testing",
        config_overrides={
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
            "SECRET_KEY": "test-app-secret-key-at-least-32-bytes-long",
            "FRONTEND_ORIGINS": [ALLOWED_ORIGIN],
        },
    )

    @app.get("/api/test-protected")
    @require_auth
    def _protected():
        auth = get_current_auth()
        return jsonify(
            {
                "user_id": auth.user_id,
                "shop_id": auth.shop_id,
                "role": auth.role,
                "token_version": auth.token_version,
                "jti": auth.jti,
            }
        ), 200

    @app.post("/api/test-admin-only")
    @require_auth
    @require_roles("Shop Owner", "Admin")
    def _admin_only():
        auth = get_current_auth()
        return jsonify({"ok": True, "shop_id": auth.shop_id, "role": auth.role}), 200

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


def _extract_set_cookies(res):
    values = {}
    for header in res.headers.getlist("Set-Cookie"):
        name_val = header.split(";", 1)[0]
        name, val = name_val.split("=", 1)
        values[name] = val
    return values


def _bootstrap_session(app, *, email="mw@shop.local", shop_name="MW Spares", extra_shop=False):
    client = app.test_client()
    assert client.post(
        "/api/auth/register",
        json={
            "shop_name": shop_name,
            "full_name": "Vikram Middleware",
            "email": email,
            "password": "StrongPassword#2026",
        },
    ).status_code == 202
    raw_verify = get_test_outbox(app)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": raw_verify}).status_code == 200
    user = db.session.execute(select(User).where(User.email == email)).scalar_one()

    extra_shop_id = None
    if extra_shop:
        s2 = Shop(name=f"{shop_name} Branch", is_active=True)
        db.session.add(s2)
        db.session.flush()
        db.session.add(
            ShopStaff(
                shop_id=s2.id,
                user_id=user.id,
                display_name=user.full_name,
                role="Billing Staff",
                is_active=True,
            )
        )
        db.session.commit()
        extra_shop_id = s2.id

    def _login_shop(target_shop_id=None):
        login_res = client.post(
            "/api/auth/login",
            json={"email": email, "password": "StrongPassword#2026"},
        ).get_json()
        sid = target_shop_id or login_res["shops"][0]["id"]
        handoff = client.post(
            "/api/auth/select-shop",
            json={"pre_auth_token": login_res["pre_auth_token"], "shop_id": sid},
        ).get_json()["handoff_token"]
        sess_res = client.post("/api/auth/session", json={"handoff_token": handoff})
        assert sess_res.status_code == 200
        cookies = _extract_set_cookies(sess_res)
        body = sess_res.get_json()
        return sid, body["access_token"], cookies["refresh_token"], cookies["csrf_token"]

    return user, extra_shop_id, _login_shop


def test_middleware_jwt_header_and_claim_validation(auth_mw_app):
    user, _, login_shop = _bootstrap_session(auth_mw_app)
    shop_id, access_token, _, _ = login_shop()
    client = auth_mw_app.test_client()
    secret = auth_mw_app.config["JWT_SECRET_KEY"]
    now_ts = int(datetime.now(timezone.utc).timestamp())

    # Valid Bearer (case-insensitive) -> 200 on /api/auth/me and /api/test-protected
    for scheme in ("Bearer", "bearer", "BEARER"):
        res = client.get("/api/auth/me", headers={"Authorization": f"{scheme} {access_token}"})
        assert res.status_code == 200
        assert res.get_json() == {
            "user": {"id": user.id, "full_name": "Vikram Middleware", "email": "mw@shop.local"},
            "shop": {"id": shop_id, "name": "MW Spares"},
            "role": "Shop Owner",
        }

    # Missing, duplicate, malformed headers -> 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers=[("Authorization", f"Bearer {access_token}"), ("Authorization", f"Bearer {access_token}")]).status_code == 401
    for bad_hdr in ("", "Basic abc", "Bearer", "Bearer a b", f"Token {access_token}"):
        r = client.get("/api/auth/me", headers={"Authorization": bad_hdr})
        assert r.status_code == 401
        assert r.get_json() == {"error": {"code": 401, "message": "Authentication required."}}

    # Invalid signature, wrong alg, expired, future iat, missing claim, negative tv, invalid sub/sid, long TTL -> 401
    bad_tokens = [
        jwt.encode({"sub": str(user.id), "sid": shop_id, "tv": 1, "jti": "j1", "iat": now_ts, "exp": now_ts + 300}, "wrong-secret-key-at-least-32-bytes-long", algorithm="HS256"),
        jwt.encode({"sub": str(user.id), "sid": shop_id, "tv": 1, "jti": "j2", "iat": now_ts, "exp": now_ts + 300}, secret + "extra-padding-to-64-bytes-long-padding", algorithm="HS512"),
        jwt.encode({"sub": str(user.id), "sid": shop_id, "tv": 1, "jti": "j3", "iat": now_ts - 600, "exp": now_ts - 10}, secret, algorithm="HS256"),
        jwt.encode({"sub": str(user.id), "sid": shop_id, "tv": 1, "jti": "j4", "iat": now_ts + 60, "exp": now_ts + 360}, secret, algorithm="HS256"),
        jwt.encode({"sub": str(user.id), "sid": shop_id, "jti": "j5", "iat": now_ts, "exp": now_ts + 300}, secret, algorithm="HS256"),
        jwt.encode({"sub": str(user.id), "sid": shop_id, "tv": -1, "jti": "j6", "iat": now_ts, "exp": now_ts + 300}, secret, algorithm="HS256"),
        jwt.encode({"sub": "0", "sid": shop_id, "tv": 1, "jti": "j7", "iat": now_ts, "exp": now_ts + 300}, secret, algorithm="HS256"),
        jwt.encode({"sub": str(user.id), "sid": 0, "tv": 1, "jti": "j8", "iat": now_ts, "exp": now_ts + 300}, secret, algorithm="HS256"),
        jwt.encode({"sub": str(user.id), "sid": shop_id, "tv": 1, "jti": "j9", "iat": now_ts, "exp": now_ts + 3600}, secret, algorithm="HS256"),
    ]
    for tok in bad_tokens:
        r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 401


def test_middleware_db_user_shop_membership_and_cross_shop_checks(auth_mw_app):
    user1, shop2_id, login_shop1 = _bootstrap_session(auth_mw_app, email="u1@shop.local", shop_name="Shop One", extra_shop=True)
    _, _, login_shop2 = _bootstrap_session(auth_mw_app, email="u2@shop.local", shop_name="Shop Two")
    shop1_id, tok1, _, _ = login_shop1()
    other_shop_id, _, _, _ = login_shop2()
    client = auth_mw_app.test_client()

    # Unknown user -> 401
    unk_tok = create_access_token(user_id=999999, shop_id=shop1_id, token_version=1)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {unk_tok}"}).status_code == 401

    # Cross-shop token misuse (user1 has no membership in other_shop_id) -> 401
    cross_tok = create_access_token(user_id=user1.id, shop_id=other_shop_id, token_version=user1.token_version)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {cross_tok}"}).status_code == 401

    # Client cannot override user_id, shop_id, or role via query/body/headers
    r_override = client.post(
        f"/api/test-admin-only?user_id=999&shop_id={other_shop_id}&role=Viewer",
        json={"user_id": 999, "shop_id": other_shop_id, "role": "Viewer"},
        headers={"Authorization": f"Bearer {tok1}", "X-User-Id": "999", "X-Shop-Id": str(other_shop_id), "X-Role": "Viewer"},
    )
    assert r_override.status_code == 200
    assert r_override.get_json() == {"ok": True, "shop_id": shop1_id, "role": "Shop Owner"}

    # Billing Staff in shop2_id -> 200 on /me, 403 on @require_roles("Shop Owner", "Admin")
    _, tok_billing, _, _ = login_shop1(shop2_id)
    r_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok_billing}"})
    assert r_me.status_code == 200
    assert r_me.get_json()["role"] == "Billing Staff"
    r_forbid = client.post("/api/test-admin-only", headers={"Authorization": f"Bearer {tok_billing}"})
    assert r_forbid.status_code == 403
    assert r_forbid.get_json() == {"error": {"code": 403, "message": "Insufficient permissions."}}

    # Inactive user, unverified user, inactive membership, inactive shop -> 401
    for mutator in (
        lambda u, s, m: setattr(u, "is_active", False),
        lambda u, s, m: setattr(u, "is_verified", False),
        lambda u, s, m: setattr(m, "is_active", False),
        lambda u, s, m: setattr(s, "is_active", False),
    ):
        u = db.session.get(User, user1.id)
        s = db.session.get(Shop, shop1_id)
        m = db.session.execute(select(ShopStaff).where(ShopStaff.user_id == u.id, ShopStaff.shop_id == s.id)).scalar_one()
        u.is_active = True
        u.is_verified = True
        s.is_active = True
        m.is_active = True
        db.session.commit()

        mutator(u, s, m)
        db.session.commit()
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401


def test_middleware_immediate_revocation_on_logout_all_and_public_routes(auth_mw_app, monkeypatch):
    user, shop2_id, login_shop = _bootstrap_session(auth_mw_app, email="rev@shop.local", shop_name="Rev Shop", extra_shop=True)
    _, tok1, rt1, csrf1 = login_shop()
    _, tok2, rt2, csrf2 = login_shop(shop2_id)
    client = auth_mw_app.test_client()

    # Public routes remain accessible without Authorization
    assert client.get("/api/health").status_code == 200

    # Single-session logout on shop1 leaves shop2 JWT working
    client.set_cookie("refresh_token", rt1, path="/api/auth")
    client.set_cookie("csrf_token", csrf1, path="/api/auth")
    assert client.post("/api/auth/logout", headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": csrf1}).status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 200

    # logout-all bumps User.token_version -> previously issued JWTs immediately rejected (401)
    client.set_cookie("refresh_token", rt2, path="/api/auth")
    client.set_cookie("csrf_token", csrf2, path="/api/auth")
    assert client.post("/api/auth/logout-all", headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": csrf2}).status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401

    # Fresh login works with new token_version
    _, fresh_tok, _, _ = login_shop()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {fresh_tok}"}).status_code == 200

    # Database failure during auth lookup returns generic 500 without leaking details
    def _db_fail(*_args, **_kwargs):
        raise OperationalError("SELECT 1", {}, Exception("internal db secret"))

    monkeypatch.setattr(db.session, "execute", _db_fail)
    r_err = client.get("/api/auth/me", headers={"Authorization": f"Bearer {fresh_tok}"})
    assert r_err.status_code == 500
    assert "internal db secret" not in r_err.get_data(as_text=True)
    assert r_err.get_json() == {"error": {"code": 500, "message": "An unexpected internal error occurred."}}
