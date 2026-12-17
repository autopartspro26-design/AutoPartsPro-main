from datetime import timedelta

import jwt
import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, RefreshToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services import (
    decode_access_token,
    get_test_outbox,
    hash_opaque_token,
    verify_csrf_token,
)

ALLOWED_ORIGIN = "http://localhost:8443"


@pytest.fixture()
def refresh_app():
    app = create_app(
        "testing",
        config_overrides={
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
            "SECRET_KEY": "test-app-secret-key-at-least-32-bytes-long",
            "FRONTEND_ORIGINS": [ALLOWED_ORIGIN],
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


def _extract_set_cookies(res):
    raw_headers = {}
    values = {}
    for header in res.headers.getlist("Set-Cookie"):
        name_val = header.split(";", 1)[0]
        name, val = name_val.split("=", 1)
        raw_headers[name] = header
        values[name] = val
    return raw_headers, values


def _create_initial_session(app, email="refresh@shop.local", shop_name="Refresh Spares"):
    client = app.test_client()
    assert client.post(
        "/api/auth/register",
        json={
            "shop_name": shop_name,
            "full_name": "Vikram Refresh",
            "email": email,
            "password": "StrongPassword#2026",
        },
    ).status_code == 202
    raw_verify = get_test_outbox(app)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": raw_verify}).status_code == 200
    login_res = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword#2026"},
    ).get_json()
    shop_id = login_res["shops"][0]["id"]
    handoff = client.post(
        "/api/auth/select-shop",
        json={"pre_auth_token": login_res["pre_auth_token"], "shop_id": shop_id},
    ).get_json()["handoff_token"]
    sess_res = client.post("/api/auth/session", json={"handoff_token": handoff})
    assert sess_res.status_code == 200
    _, cookies = _extract_set_cookies(sess_res)
    user = db.session.execute(select(User).where(User.email == email)).scalar_one()
    return user, shop_id, cookies["refresh_token"], cookies["csrf_token"], sess_res.get_json()


def _post_refresh(app, *, refresh_cookie=None, csrf_cookie=None, csrf_header=None, origin=ALLOWED_ORIGIN, referer=None, json_body=None):
    client = app.test_client()
    if refresh_cookie is not None:
        client.set_cookie("refresh_token", refresh_cookie, path="/api/auth")
    if csrf_cookie is not None:
        client.set_cookie("csrf_token", csrf_cookie, path="/api/auth")
    headers = {}
    if csrf_header is not None:
        headers["X-CSRF-Token"] = csrf_header
    if origin is not None:
        headers["Origin"] = origin
    if referer is not None:
        headers["Referer"] = referer
    kwargs = {"headers": headers}
    if json_body is not None:
        kwargs["json"] = json_body
    return client.post("/api/auth/refresh", **kwargs)


def test_refresh_rotation_success_csrf_binding_and_cookies(refresh_app):
    user, shop_id, rt1_raw, csrf1, _ = _create_initial_session(refresh_app)
    rt1_row = db.session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt1_raw))
    ).scalar_one()

    res = _post_refresh(
        refresh_app,
        refresh_cookie=rt1_raw,
        csrf_cookie=csrf1,
        csrf_header=csrf1,
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["expires_in_seconds"] == 900
    assert body["user"]["id"] == user.id
    assert body["shop"] == {"id": shop_id, "name": "Refresh Spares"}
    assert body["role"] == "Shop Owner"
    assert "refresh_token" not in body
    assert "token_hash" not in body

    # Access JWT claims & 15-minute expiry
    decoded = decode_access_token(body["access_token"])
    assert decoded["user_id"] == user.id
    assert decoded["shop_id"] == shop_id
    assert decoded["token_version"] == user.token_version
    assert decoded["exp"] - decoded["iat"] == 900
    raw_claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert set(raw_claims.keys()) == {"sub", "sid", "tv", "jti", "iat", "exp"}

    # Cookies replaced with expected attributes
    raw_headers, cookies = _extract_set_cookies(res)
    rt2_raw = cookies["refresh_token"]
    csrf2 = cookies["csrf_token"]
    assert rt2_raw != rt1_raw
    assert csrf2 == body["csrf_token"]
    assert csrf2 != csrf1
    assert "HttpOnly" in raw_headers["refresh_token"]
    assert "Path=/api/auth" in raw_headers["refresh_token"]
    assert "Max-Age=1209600" in raw_headers["refresh_token"]
    assert "SameSite=Lax" in raw_headers["refresh_token"]
    assert "HttpOnly" not in raw_headers["csrf_token"]
    assert "Path=/" in raw_headers["csrf_token"]
    assert "Path=/api/auth" not in raw_headers["csrf_token"]
    assert "SameSite=Lax" in raw_headers["csrf_token"]

    # Old token revoked & linked to replacement; replacement shares family_id
    db.session.expire_all()
    rt1_refreshed = db.session.get(RefreshToken, rt1_row.id)
    rt2_row = db.session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt2_raw))
    ).scalar_one()
    assert rt1_refreshed.revoked_at is not None
    assert rt1_refreshed.replaced_by_id == rt2_row.id
    assert rt2_row.family_id == rt1_refreshed.family_id
    assert rt2_row.revoked_at is None

    # New CSRF validates ONLY for replacement token ID; old CSRF fails for replacement
    secret = refresh_app.config["SECRET_KEY"]
    assert verify_csrf_token(token=csrf2, family_id=rt2_row.family_id, refresh_token_id=rt2_row.id, secret_key=secret) is True
    assert verify_csrf_token(token=csrf2, family_id=rt2_row.family_id, refresh_token_id=rt1_row.id, secret_key=secret) is False
    assert verify_csrf_token(token=csrf1, family_id=rt2_row.family_id, refresh_token_id=rt2_row.id, secret_key=secret) is False

    # Sending new refresh token with old CSRF token is rejected
    bad_csrf = _post_refresh(refresh_app, refresh_cookie=rt2_raw, csrf_cookie=csrf1, csrf_header=csrf1)
    assert bad_csrf.status_code == 401


def test_refresh_reuse_detection_revokes_entire_family_and_clears_cookies(refresh_app):
    user, shop_id, rt1_raw, csrf1, _ = _create_initial_session(refresh_app, email="reuse@shop.local")

    # Rotate once legitimately -> rt2
    res1 = _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1)
    assert res1.status_code == 200
    _, cookies1 = _extract_set_cookies(res1)
    rt2_raw = cookies1["refresh_token"]
    csrf2 = cookies1["csrf_token"]

    # Attacker replays rt1 with csrf1 -> triggers reuse detection
    reuse_res = _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1)
    assert reuse_res.status_code == 401
    raw_headers, cookies_cleared = _extract_set_cookies(reuse_res)
    assert cookies_cleared["refresh_token"] == ""
    assert cookies_cleared["csrf_token"] == ""
    assert "Max-Age=0" in raw_headers["refresh_token"]
    assert "Path=/api/auth" in raw_headers["refresh_token"]
    assert "Max-Age=0" in raw_headers["csrf_token"]

    # Entire family (including rt2) is now revoked
    db.session.expire_all()
    family_rows = db.session.execute(
        select(RefreshToken).where(RefreshToken.user_id == user.id)
    ).scalars().all()
    assert len(family_rows) == 2
    assert all(row.revoked_at is not None for row in family_rows)

    # AuditLog recorded atomically
    audit = db.session.execute(
        select(AuditLog).where(
            AuditLog.shop_id == shop_id,
            AuditLog.event_type == "refresh_token_reuse_detected",
        )
    ).scalar_one()
    assert audit.user_id == user.id
    assert audit.actor_role == "Shop Owner"

    # Legitimate user presenting rt2 is now rejected too
    res2 = _post_refresh(refresh_app, refresh_cookie=rt2_raw, csrf_cookie=csrf2, csrf_header=csrf2)
    assert res2.status_code == 401
    assert res2.get_json() == reuse_res.get_json()


def test_refresh_revoked_token_reuse_and_unknown_expired_distinction(refresh_app):
    user, shop_id, rt1_raw, csrf1, _ = _create_initial_session(refresh_app, email="revoked@shop.local")

    # Unknown token -> 401, no reuse audit
    r_unknown = _post_refresh(refresh_app, refresh_cookie="unknown-token", csrf_cookie=csrf1, csrf_header=csrf1)
    assert r_unknown.status_code == 401

    # Expired token -> 401, token NOT revoked, no reuse audit
    rt_row = db.session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt1_raw))
    ).scalar_one()
    rt_row.expires_at = utc_now() - timedelta(seconds=5)
    db.session.commit()
    r_expired = _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1)
    assert r_expired.status_code == 401
    assert r_expired.get_json() == r_unknown.get_json()
    db.session.expire_all()
    assert db.session.get(RefreshToken, rt_row.id).revoked_at is None
    assert db.session.execute(select(AuditLog).where(AuditLog.event_type == "refresh_token_reuse_detected")).first() is None

    # Explicitly revoked token -> triggers reuse detection & clears cookies
    rt_row.expires_at = utc_now() + timedelta(days=14)
    rt_row.revoked_at = utc_now() - timedelta(seconds=1)
    db.session.commit()
    r_rev = _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1)
    assert r_rev.status_code == 401
    assert r_rev.get_json() == r_unknown.get_json()
    assert "Max-Age=0" in _extract_set_cookies(r_rev)[0]["refresh_token"]
    assert db.session.execute(select(AuditLog).where(AuditLog.event_type == "refresh_token_reuse_detected")).scalar_one() is not None


def test_refresh_origin_referer_and_csrf_validation(refresh_app):
    _, _, rt1_raw, csrf1, _ = _create_initial_session(refresh_app, email="origin@shop.local")

    # Missing both Origin & Referer -> 403
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1, origin=None, referer=None).status_code == 403
    # Invalid Origin -> 403
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1, origin="http://evil.local:8443").status_code == 403
    # Invalid Origin with valid Referer -> still 403 (Referer cannot bypass invalid Origin)
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1, origin="http://evil.local", referer=f"{ALLOWED_ORIGIN}/app").status_code == 403
    # Malformed Origin / unexpected port -> 403
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1, origin="http://localhost:9999").status_code == 403
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1, origin="not a url").status_code == 403

    # Missing refresh cookie / missing CSRF / mismatched CSRF / tampered CSRF -> 401
    assert _post_refresh(refresh_app, refresh_cookie=None, csrf_cookie=csrf1, csrf_header=csrf1).status_code == 401
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=None, csrf_header=csrf1).status_code == 401
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=None).status_code == 401
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1 + "x").status_code == 401
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie="tampered.sig", csrf_header="tampered.sig").status_code == 401

    # Privileged client fields rejected -> 400
    assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1, json_body={"shop_id": 999}).status_code == 400

    # Valid Referer fallback when Origin is absent -> 200
    ok = _post_refresh(
        refresh_app,
        refresh_cookie=rt1_raw,
        csrf_cookie=csrf1,
        csrf_header=csrf1,
        origin=None,
        referer=f"{ALLOWED_ORIGIN}/pos?tab=1",
    )
    assert ok.status_code == 200


def test_refresh_rejects_inactive_accounts_and_rolls_back_on_failure(refresh_app, monkeypatch):
    user, shop_id, rt1_raw, csrf1, _ = _create_initial_session(refresh_app, email="inactive@shop.local")
    rt_row = db.session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt1_raw))
    ).scalar_one()

    # Inactive / unverified user, inactive ShopStaff, inactive Shop -> 401
    for mutator in (
        lambda u, s, m: setattr(u, "is_active", False),
        lambda u, s, m: setattr(u, "is_verified", False),
        lambda u, s, m: setattr(m, "is_active", False),
        lambda u, s, m: setattr(s, "is_active", False),
    ):
        u = db.session.get(User, user.id)
        s = db.session.get(Shop, shop_id)
        m = db.session.execute(select(ShopStaff).where(ShopStaff.user_id == u.id, ShopStaff.shop_id == s.id)).scalar_one()
        u.is_active = True
        u.is_verified = True
        s.is_active = True
        m.is_active = True
        db.session.commit()

        mutator(u, s, m)
        db.session.commit()
        assert _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1).status_code == 401

    # Restore active state
    u = db.session.get(User, user.id)
    s = db.session.get(Shop, shop_id)
    m = db.session.execute(select(ShopStaff).where(ShopStaff.user_id == u.id, ShopStaff.shop_id == s.id)).scalar_one()
    u.is_active = True
    u.is_verified = True
    s.is_active = True
    m.is_active = True
    db.session.commit()

    # Simulated failure during replacement insertion/JWT creation rolls back original token
    from app.services import auth_session_service

    def _boom(**_kwargs):
        raise RuntimeError("simulated jwt failure")

    monkeypatch.setattr(auth_session_service, "create_access_token", _boom)
    with pytest.raises(RuntimeError, match="simulated jwt failure"):
        auth_session_service.rotate_refresh_session(
            raw_refresh_token=rt1_raw,
            csrf_cookie=csrf1,
            csrf_header=csrf1,
        )

    db.session.expire_all()
    rows = db.session.execute(select(RefreshToken).where(RefreshToken.user_id == user.id)).scalars().all()
    assert len(rows) == 1
    assert rows[0].id == rt_row.id
    assert rows[0].revoked_at is None
    assert rows[0].replaced_by_id is None


def test_refresh_cross_shop_isolation(refresh_app):
    user1, shop1_id, rt1_raw, csrf1, _ = _create_initial_session(refresh_app, email="shop1@shop.local", shop_name="Shop One")
    _, shop2_id, _, _, _ = _create_initial_session(refresh_app, email="shop2@shop.local", shop_name="Shop Two")

    res = _post_refresh(refresh_app, refresh_cookie=rt1_raw, csrf_cookie=csrf1, csrf_header=csrf1)
    assert res.status_code == 200
    decoded = decode_access_token(res.get_json()["access_token"])
    assert decoded["user_id"] == user1.id
    assert decoded["shop_id"] == shop1_id
    assert decoded["shop_id"] != shop2_id
