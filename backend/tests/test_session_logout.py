from datetime import timedelta

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, RefreshToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services import (
    get_test_outbox,
    hash_opaque_token,
)

ALLOWED_ORIGIN = "http://localhost:8443"


@pytest.fixture()
def logout_app():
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


def _register_and_login_session(app, *, email="logout@shop.local", shop_name="Logout Spares", extra_shop_name=None):
    client = app.test_client()
    assert client.post(
        "/api/auth/register",
        json={
            "shop_name": shop_name,
            "full_name": "Vikram Logout",
            "email": email,
            "password": "StrongPassword#2026",
        },
    ).status_code == 202
    raw_verify = get_test_outbox(app)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": email, "otp": raw_verify}).status_code == 200
    user = db.session.execute(select(User).where(User.email == email)).scalar_one()

    extra_shop_id = None
    if extra_shop_name:
        extra_shop = Shop(name=extra_shop_name, is_active=True)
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
        extra_shop_id = extra_shop.id

    def _new_session(target_shop_id=None):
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
        _, cookies = _extract_set_cookies(sess_res)
        return sid, cookies["refresh_token"], cookies["csrf_token"]

    return user, extra_shop_id, _new_session


def _post_auth(app, path, *, refresh_cookie=None, csrf_cookie=None, csrf_header=None, origin=ALLOWED_ORIGIN, referer=None, json_body=None):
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
    return client.post(path, **kwargs)


def test_logout_current_session_family_only_and_idempotent(logout_app):
    user, shop2_id, new_sess = _register_and_login_session(
        logout_app, email="single@shop.local", shop_name="Shop A", extra_shop_name="Shop B"
    )
    shop1_id, rt1, csrf1 = new_sess()
    _, rt2, csrf2 = new_sess(shop2_id)
    initial_tv = user.token_version

    # Logout session 1
    res = _post_auth(logout_app, "/api/auth/logout", refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1)
    assert res.status_code == 200
    assert res.get_json() == {"status": "logged_out"}

    # Cookies cleared with expected attributes
    raw_headers, cleared = _extract_set_cookies(res)
    assert cleared["refresh_token"] == ""
    assert cleared["csrf_token"] == ""
    assert "Max-Age=0" in raw_headers["refresh_token"]
    assert "Path=/api/auth" in raw_headers["refresh_token"]
    assert "HttpOnly" in raw_headers["refresh_token"]
    assert "Path=/" in raw_headers["csrf_token"]
    assert "Path=/api/auth" not in raw_headers["csrf_token"]
    assert "HttpOnly" not in raw_headers["csrf_token"]
    assert "HttpOnly" in raw_headers["refresh_token"]
    assert "SameSite=Lax" in raw_headers["refresh_token"]
    assert "Max-Age=0" in raw_headers["csrf_token"]

    # Family 1 revoked, Family 2 still active, token_version unchanged
    db.session.expire_all()
    row1 = db.session.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt1))).scalar_one()
    row2 = db.session.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt2))).scalar_one()
    assert row1.revoked_at is not None
    assert row2.revoked_at is None
    assert db.session.get(User, user.id).token_version == initial_tv

    # AuditLog("logout") recorded
    audit = db.session.execute(
        select(AuditLog).where(AuditLog.shop_id == shop1_id, AuditLog.event_type == "logout")
    ).scalar_one()
    assert audit.user_id == user.id

    # Repeated logout with same rt1 + csrf1 is idempotent (200, cookies cleared)
    res_repeat = _post_auth(logout_app, "/api/auth/logout", refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1)
    assert res_repeat.status_code == 200
    assert "Max-Age=0" in _extract_set_cookies(res_repeat)[0]["refresh_token"]

    # Refresh with logged-out rt1 fails (401), while rt2 still refreshes (200)
    assert _post_auth(logout_app, "/api/auth/refresh", refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1).status_code == 401
    assert _post_auth(logout_app, "/api/auth/refresh", refresh_cookie=rt2, csrf_cookie=csrf2, csrf_header=csrf2).status_code == 200


def test_logout_all_sessions_across_shops_bumps_token_version_and_isolates_other_users(logout_app):
    user_a, shop_a2_id, new_sess_a = _register_and_login_session(
        logout_app, email="usera@shop.local", shop_name="A Shop 1", extra_shop_name="A Shop 2"
    )
    user_b, _, new_sess_b = _register_and_login_session(
        logout_app, email="userb@shop.local", shop_name="B Shop 1"
    )
    shop_a1_id, rta1, csrfa1 = new_sess_a()
    _, rta2, _ = new_sess_a(shop_a2_id)
    _, rtb1, csrfb1 = new_sess_b()
    orig_tv_a = user_a.token_version
    orig_tv_b = user_b.token_version

    res = _post_auth(logout_app, "/api/auth/logout-all", refresh_cookie=rta1, csrf_cookie=csrfa1, csrf_header=csrfa1)
    assert res.status_code == 200
    assert res.get_json() == {"status": "logged_out_all"}
    assert "Max-Age=0" in _extract_set_cookies(res)[0]["refresh_token"]

    db.session.expire_all()
    # User A: all tokens across both shops revoked, token_version incremented by exactly 1
    a_tokens = db.session.execute(select(RefreshToken).where(RefreshToken.user_id == user_a.id)).scalars().all()
    assert len(a_tokens) == 2
    assert all(t.revoked_at is not None for t in a_tokens)
    assert db.session.get(User, user_a.id).token_version == orig_tv_a + 1

    # AuditLog("logout_all") created for both affected active shops
    audits = db.session.execute(
        select(AuditLog).where(AuditLog.user_id == user_a.id, AuditLog.event_type == "logout_all")
    ).scalars().all()
    assert {a.shop_id for a in audits} == {shop_a1_id, shop_a2_id}

    # User B: completely untouched
    b_tok = db.session.execute(select(RefreshToken).where(RefreshToken.user_id == user_b.id)).scalar_one()
    assert b_tok.revoked_at is None
    assert db.session.get(User, user_b.id).token_version == orig_tv_b
    assert _post_auth(logout_app, "/api/auth/refresh", refresh_cookie=rtb1, csrf_cookie=csrfb1, csrf_header=csrfb1).status_code == 200

    # User A cannot use rta1 on logout-all again (401)
    assert _post_auth(logout_app, "/api/auth/logout-all", refresh_cookie=rta1, csrf_cookie=csrfa1, csrf_header=csrfa1).status_code == 401


def test_logout_unknown_expired_inactive_csrf_and_origin_edges(logout_app):
    user, _, new_sess = _register_and_login_session(logout_app, email="edges@shop.local")
    shop_id, rt1, csrf1 = new_sess()

    # Unknown refresh token + valid Origin + matching CSRF -> logout returns 200 & clears cookies (no DB/audit)
    unk = _post_auth(logout_app, "/api/auth/logout", refresh_cookie="unknown-rt", csrf_cookie="abc", csrf_header="abc")
    assert unk.status_code == 200
    assert "Max-Age=0" in _extract_set_cookies(unk)[0]["refresh_token"]
    assert db.session.execute(select(AuditLog).where(AuditLog.event_type == "logout")).first() is None
    # Unknown refresh token on logout-all -> 401, no cookies cleared
    unk_all = _post_auth(logout_app, "/api/auth/logout-all", refresh_cookie="unknown-rt", csrf_cookie="abc", csrf_header="abc")
    assert unk_all.status_code == 401
    assert unk_all.headers.getlist("Set-Cookie") == []

    # Invalid/missing Origin -> 403, no cookies cleared, token still active
    for path in ("/api/auth/logout", "/api/auth/logout-all"):
        r_no_orig = _post_auth(logout_app, path, refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1, origin=None)
        assert r_no_orig.status_code == 403
        assert r_no_orig.headers.getlist("Set-Cookie") == []
        r_bad_orig = _post_auth(logout_app, path, refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1, origin="http://evil.local")
        assert r_bad_orig.status_code == 403
        assert r_bad_orig.headers.getlist("Set-Cookie") == []

    # Missing/mismatched/tampered CSRF -> 401, no cookies cleared, token still active
    for path in ("/api/auth/logout", "/api/auth/logout-all"):
        assert _post_auth(logout_app, path, refresh_cookie=None, csrf_cookie=csrf1, csrf_header=csrf1).status_code == 401
        r_mis = _post_auth(logout_app, path, refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1 + "x")
        assert r_mis.status_code == 401
        assert r_mis.headers.getlist("Set-Cookie") == []
        r_tamper = _post_auth(logout_app, path, refresh_cookie=rt1, csrf_cookie="bad.sig", csrf_header="bad.sig")
        assert r_tamper.status_code == 401
        assert r_tamper.headers.getlist("Set-Cookie") == []

    # Expired token -> logout-all rejects (401), logout succeeds & revokes (200)
    rt_row = db.session.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt1))).scalar_one()
    rt_row.expires_at = utc_now() - timedelta(seconds=5)
    db.session.commit()
    assert _post_auth(logout_app, "/api/auth/logout-all", refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1).status_code == 401
    r_exp = _post_auth(logout_app, "/api/auth/logout", refresh_cookie=rt1, csrf_cookie=csrf1, csrf_header=csrf1)
    assert r_exp.status_code == 200
    assert "Max-Age=0" in _extract_set_cookies(r_exp)[0]["refresh_token"]

    # Inactive user / membership / shop -> logout-all rejects (401), logout succeeds & clears cookies (200)
    for mutator in (
        lambda u, s, m: setattr(u, "is_active", False),
        lambda u, s, m: setattr(m, "is_active", False),
        lambda u, s, m: setattr(s, "is_active", False),
    ):
        u = db.session.get(User, user.id)
        s = db.session.get(Shop, shop_id)
        m = db.session.execute(select(ShopStaff).where(ShopStaff.user_id == u.id, ShopStaff.shop_id == s.id)).scalar_one()
        u.is_active = True
        s.is_active = True
        m.is_active = True
        db.session.commit()
        _, rti, csrfi = new_sess()

        mutator(u, s, m)
        db.session.commit()
        assert _post_auth(logout_app, "/api/auth/logout-all", refresh_cookie=rti, csrf_cookie=csrfi, csrf_header=csrfi).status_code == 401
        r_inact = _post_auth(logout_app, "/api/auth/logout", refresh_cookie=rti, csrf_cookie=csrfi, csrf_header=csrfi)
        assert r_inact.status_code == 200
        assert "Max-Age=0" in _extract_set_cookies(r_inact)[0]["refresh_token"]


def test_logout_and_logout_all_rollback_on_audit_failure(logout_app, monkeypatch):
    user, _, new_sess = _register_and_login_session(logout_app, email="rollback@shop.local")
    _, rt1, csrf1 = new_sess()
    orig_tv = user.token_version

    def _fail_commit():
        raise RuntimeError("simulated audit/commit failure")

    monkeypatch.setattr(db.session, "commit", _fail_commit)

    with pytest.raises(RuntimeError, match="simulated audit/commit failure"):
        from app.services import logout_current_session
        logout_current_session(raw_refresh_token=rt1, csrf_cookie=csrf1, csrf_header=csrf1)

    db.session.expire_all()
    row = db.session.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt1))).scalar_one()
    assert row.revoked_at is None

    with pytest.raises(RuntimeError, match="simulated audit/commit failure"):
        from app.services import logout_all_sessions
        logout_all_sessions(raw_refresh_token=rt1, csrf_cookie=csrf1, csrf_header=csrf1)

    db.session.expire_all()
    row2 = db.session.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_opaque_token(rt1))).scalar_one()
    assert row2.revoked_at is None
    assert db.session.get(User, user.id).token_version == orig_tv
