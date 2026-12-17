from datetime import timedelta
import logging

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, AuthActionToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services import get_test_outbox, hash_opaque_token


@pytest.fixture()
def auth_app():
    app = create_app(
        "testing",
        config_overrides={
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
            "RESEND_VERIFICATION_COOLDOWN_SECONDS": 60,
            "RESEND_VERIFICATION_MAX_PER_HOUR": 3,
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


def _register_sample(client, email="Owner@AutoParts.Local", shop_name="Metro Spares"):
    return client.post(
        "/api/auth/register",
        json={
            "shop_name": shop_name,
            "full_name": "Ramesh Kumar",
            "email": f"  {email}  ",
            "password": "StrongPassword#2026",
        },
    )


def test_registration_success_atomic_and_duplicate_safe(auth_app, caplog):
    caplog.set_level(logging.DEBUG)
    client = auth_app.test_client()

    res1 = _register_sample(client)
    assert res1.status_code == 202
    body1 = res1.get_json()
    assert body1["status"] == "pending_verification"
    assert "token" not in str(body1).lower()

    user = db.session.execute(select(User).where(User.email == "owner@autoparts.local")).scalar_one()
    shop = db.session.execute(select(Shop)).scalar_one()
    staff = db.session.execute(select(ShopStaff)).scalar_one()
    token_row = db.session.execute(select(AuthActionToken)).scalar_one()
    audit = db.session.execute(select(AuditLog)).scalar_one()

    assert user.is_verified is False
    assert user.password_hash.startswith("$argon2id$")
    assert shop.owner_user_id == user.id
    assert staff.shop_id == shop.id and staff.user_id == user.id and staff.role == "Shop Owner"
    assert token_row.purpose == "email_verify"
    assert audit.event_type == "shop_registered"

    outbox = get_test_outbox(auth_app)
    assert len(outbox) == 1
    raw_token = outbox[0]["token"]
    from app.services.auth_registration_service import hash_email_otp

    assert raw_token not in caplog.text
    assert token_row.otp_nonce and len(token_row.otp_nonce) == 32
    assert token_row.token_hash == hash_email_otp(
        user_id=token_row.user_id,
        nonce=token_row.otp_nonce,
        otp=raw_token,
    )

    # Duplicate registration returns identical non-enumerating 202 and sends no extra email
    res2 = _register_sample(client, email="owner@autoparts.local")
    assert res2.status_code == 202
    assert res2.get_json() == body1
    assert len(outbox) == 1
    assert db.session.query(User).count() == 1
    assert db.session.query(Shop).count() == 1


def test_registration_rejects_invalid_and_privileged_fields(auth_app):
    client = auth_app.test_client()

    # Privileged client fields rejected
    for field in ("role", "shop_id", "user_id", "owner_user_id", "is_verified"):
        res = client.post(
            "/api/auth/register",
            json={
                "shop_name": "Shop X",
                "full_name": "User X",
                "email": "x@example.com",
                "password": "StrongPassword#2026",
                field: "injected",
            },
        )
        assert res.status_code == 400

    # Weak password rejected
    weak = client.post(
        "/api/auth/register",
        json={
            "shop_name": "Shop X",
            "full_name": "User X",
            "email": "x@example.com",
            "password": "short",
        },
    )
    assert weak.status_code == 400
    assert db.session.query(Shop).count() == 0


def test_registration_commits_before_smtp_and_retains_unverified_account_on_failure(auth_app, monkeypatch):
    from app.services.email_service import EmailDeliveryError

    observed = {}

    def _boom(**_kw):
        # Verify the DB transaction is already committed (no pending dirty/new objects)
        # before SMTP network I/O is attempted.
        assert not db.session.new
        assert not db.session.dirty
        assert not db.session.deleted
        observed["user_count_during_smtp"] = db.session.query(User).count()
        observed["otp_count_during_smtp"] = db.session.query(AuthActionToken).count()
        raise EmailDeliveryError("SMTP down")

    monkeypatch.setattr("app.services.auth_registration_service.send_verification_email", _boom)
    client = auth_app.test_client()
    res = _register_sample(client, email="retry@shop.local", shop_name="Retry Parts")
    assert res.status_code == 503
    assert observed["user_count_during_smtp"] == 1
    assert observed["otp_count_during_smtp"] == 1

    # Unverified account and OTP record are retained so user can resend and verify
    user = db.session.query(User).filter_by(email="retry@shop.local").one()
    assert user.is_verified is False
    assert db.session.query(Shop).count() == 1
    assert db.session.query(ShopStaff).count() == 1
    assert db.session.query(AuthActionToken).filter_by(user_id=user.id, used_at=None).count() == 1

    # Restore email delivery and verify resend + OTP verification succeed after cooldown
    monkeypatch.undo()
    auth_app.config["RESEND_VERIFICATION_COOLDOWN_SECONDS"] = 0
    resend_res = client.post("/api/auth/resend-verification", json={"email": "retry@shop.local"})
    assert resend_res.status_code == 200
    fresh_otp = get_test_outbox(auth_app)[-1]["otp"]

    verify_res = client.post(
        "/api/auth/verify-email",
        json={"email": "retry@shop.local", "otp": fresh_otp},
    )
    assert verify_res.status_code == 200
    assert verify_res.get_json()["status"] == "verified"


def test_verify_email_success_and_rejects_replay_expired_wrong_purpose_inactive(auth_app):
    from app.services.auth_registration_service import hash_email_otp

    client = auth_app.test_client()
    _register_sample(client)
    raw_otp = get_test_outbox(auth_app)[0]["otp"]
    assert len(raw_otp) == 6 and raw_otp.isdigit()

    user = db.session.execute(select(User)).scalar_one()
    tok_row = db.session.execute(select(AuthActionToken)).scalar_one()
    assert tok_row.otp_nonce and len(tok_row.otp_nonce) == 32
    assert tok_row.token_hash != raw_otp
    assert tok_row.token_hash == hash_email_otp(user_id=user.id, nonce=tok_row.otp_nonce, otp=raw_otp)
    assert tok_row.failed_attempts == 0

    # Successful verification
    res = client.post("/api/auth/verify-email", json={"email": "owner@autoparts.local", "otp": raw_otp})
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "verified"
    assert "access_token" not in body and "refresh_token" not in body

    user = db.session.execute(select(User)).scalar_one()
    assert user.is_verified is True and user.verified_at is not None

    # Replay rejected
    replay = client.post("/api/auth/verify-email", json={"email": "owner@autoparts.local", "otp": raw_otp})
    assert replay.status_code == 400

    # Invalid OTP format rejected
    assert client.post("/api/auth/verify-email", json={"email": "owner@autoparts.local", "otp": "bad"}).status_code == 400

    # Expired OTP rejected
    user.is_verified = False
    exp_tok = AuthActionToken(
        user_id=user.id,
        purpose="email_verify",
        token_hash=hash_email_otp(user_id=user.id, nonce="nonce-exp", otp="111222"),
        otp_nonce="nonce-exp",
        expires_at=utc_now() - timedelta(minutes=1),
    )
    # Wrong-purpose token rejected
    wrong_tok = AuthActionToken(
        user_id=user.id,
        purpose="password_reset",
        token_hash=hash_email_otp(user_id=user.id, nonce="nonce-wrong", otp="333444"),
        otp_nonce="nonce-wrong",
        expires_at=utc_now() + timedelta(minutes=5),
    )
    db.session.add_all([exp_tok, wrong_tok])
    db.session.commit()
    assert client.post("/api/auth/verify-email", json={"email": "owner@autoparts.local", "otp": "111222"}).status_code == 400
    assert client.post("/api/auth/verify-email", json={"email": "owner@autoparts.local", "otp": "333444"}).status_code == 400

    # Inactive shop rejects fresh OTP
    shop = db.session.execute(select(Shop)).scalar_one()
    shop.is_active = False
    active_tok = AuthActionToken(
        user_id=user.id,
        purpose="email_verify",
        token_hash=hash_email_otp(user_id=user.id, nonce="nonce-inact", otp="555666"),
        otp_nonce="nonce-inact",
        expires_at=utc_now() + timedelta(minutes=5),
    )
    db.session.add(active_tok)
    db.session.commit()
    assert client.post("/api/auth/verify-email", json={"email": "owner@autoparts.local", "otp": "555666"}).status_code == 400


def test_resend_verification_cooldown_invalidation_and_rate_limit(auth_app):
    client = auth_app.test_client()
    _register_sample(client, email="resend@shop.local")
    outbox = get_test_outbox(auth_app)
    first_otp = outbox[0]["otp"]

    # Unknown email -> generic 200
    unk = client.post("/api/auth/resend-verification", json={"email": "nobody@shop.local"})
    assert unk.status_code == 200
    assert len(outbox) == 1

    # Within 60s cooldown -> generic 200 without sending duplicate email
    cool = client.post("/api/auth/resend-verification", json={"email": "resend@shop.local"})
    assert cool.status_code == 200
    assert len(outbox) == 1

    # Simulate cooldown elapsed -> old OTP invalidated, new OTP sent and works
    tok_row = db.session.execute(select(AuthActionToken)).scalar_one()
    tok_row.created_at = utc_now() - timedelta(seconds=120)
    db.session.commit()

    res2 = client.post("/api/auth/resend-verification", json={"email": "resend@shop.local"})
    assert res2.status_code == 200
    assert len(outbox) == 2
    second_otp = outbox[1]["otp"]

    db.session.expire_all()
    assert db.session.get(AuthActionToken, tok_row.id).used_at is not None
    if second_otp != first_otp:
        assert client.post("/api/auth/verify-email", json={"email": "resend@shop.local", "otp": first_otp}).status_code == 400
    # New OTP succeeds
    assert client.post("/api/auth/verify-email", json={"email": "resend@shop.local", "otp": second_otp}).status_code == 200

    # Rate limit triggers 429 after max per hour (3)
    res3 = client.post("/api/auth/resend-verification", json={"email": "resend@shop.local"})
    assert res3.status_code == 200
    user = db.session.execute(select(User)).scalar_one()
    assert user.is_verified is True

    res4 = client.post("/api/auth/resend-verification", json={"email": "resend@shop.local"})
    assert res4.status_code == 429


def test_production_blocks_test_outbox_and_missing_smtp(monkeypatch):
    from app.services.email_service import get_test_outbox

    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "prod-flask-secret-key-at-least-32-chars")
    monkeypatch.setenv("JWT_SECRET_KEY", "prod-jwt-signing-secret-key-at-least-32")
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://user:pass@127.0.0.1:3306/autoparts_pro?charset=utf8mb4")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "autopartspro26@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-secret")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("EMAIL_FROM", "autopartspro26@gmail.com")
    monkeypatch.setenv("FRONTEND_ORIGIN", "https://app.autopartspro.com")
    monkeypatch.setenv("FRONTEND_APP_URL", "https://app.autopartspro.com")
    monkeypatch.delenv("SMTP_HOST", raising=False)

    with pytest.raises(RuntimeError, match="SMTP_HOST"):
        create_app("production")

    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    prod_app = create_app("production")
    with prod_app.app_context():
        with pytest.raises(RuntimeError, match="disabled in production"):
            get_test_outbox(prod_app)


def test_verify_email_returns_pre_auth_for_auto_login_refresh_and_logout(auth_app):
    client = auth_app.test_client()
    _register_sample(client, email="autologin@shop.local", shop_name="AutoLogin Shop")
    raw_token = get_test_outbox(auth_app)[-1]["token"]

    # GET is not accepted (prevents email scanner prefetch from consuming token)
    assert client.get(f"/api/auth/verify-email?token={raw_token}").status_code == 405

    verify_res = client.post("/api/auth/verify-email", json={"email": "autologin@shop.local", "otp": raw_token})
    assert verify_res.status_code == 200
    v_body = verify_res.get_json()
    assert v_body["status"] == "verified"
    assert v_body["pre_auth_token"]
    assert len(v_body["shops"]) == 1
    shop_id = v_body["shops"][0]["id"]

    # Complete select-shop + session creation using existing pipeline
    sel = client.post(
        "/api/auth/select-shop",
        json={"pre_auth_token": v_body["pre_auth_token"], "shop_id": shop_id},
    )
    assert sel.status_code == 200
    handoff_token = sel.get_json()["handoff_token"]

    sess = client.post("/api/auth/session", json={"handoff_token": handoff_token})
    assert sess.status_code == 200
    s_body = sess.get_json()
    assert s_body["access_token"]
    assert s_body["csrf_token"]
    assert s_body["shop"]["id"] == shop_id

    # Authenticated /me, /refresh, and /logout all work seamlessly
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {s_body['access_token']}"})
    assert me.status_code == 200
    assert me.get_json()["user"]["email"] == "autologin@shop.local"

    ref = client.post(
        "/api/auth/refresh",
        headers={"X-CSRF-Token": s_body["csrf_token"], "Origin": "http://localhost:8443"},
    )
    assert ref.status_code == 200
    r_body = ref.get_json()
    assert r_body["access_token"]

    out = client.post(
        "/api/auth/logout",
        headers={"X-CSRF-Token": r_body["csrf_token"], "Origin": "http://localhost:8443"},
    )
    assert out.status_code == 200

    # Replay / invalid token does not issue pre_auth_token
    replay = client.post("/api/auth/verify-email", json={"email": "autologin@shop.local", "otp": raw_token})
    assert replay.status_code == 400
    assert "pre_auth_token" not in replay.get_json()


def test_verify_email_returns_all_active_shops_for_multi_shop_user(auth_app):
    client = auth_app.test_client()
    _register_sample(client, email="multi@shop.local", shop_name="Primary Shop")
    raw_token = get_test_outbox(auth_app)[-1]["token"]

    with auth_app.app_context():
        user = db.session.execute(select(User).where(User.email == "multi@shop.local")).scalar_one()
        other_owner = User(full_name="Other Owner", email="other@shop.local", password_hash="x", is_active=True, is_verified=True)
        db.session.add(other_owner)
        db.session.flush()
        second_shop = Shop(name="Secondary Shop", owner_user_id=other_owner.id, is_active=True)
        db.session.add(second_shop)
        db.session.flush()
        db.session.add(
            ShopStaff(shop_id=second_shop.id, user_id=user.id, display_name="Multi User", role="Admin", is_active=True)
        )
        db.session.commit()

    verify_res = client.post("/api/auth/verify-email", json={"email": "multi@shop.local", "otp": raw_token})
    assert verify_res.status_code == 200
    v_body = verify_res.get_json()
    assert len(v_body["shops"]) == 2
    assert {s["name"] for s in v_body["shops"]} == {"Primary Shop", "Secondary Shop"}
    assert {s["role"] for s in v_body["shops"]} == {"Shop Owner", "Admin"}


def test_otp_five_attempt_lockout_and_rate_limiting(auth_app):
    client = auth_app.test_client()
    _register_sample(client, email="lockout@shop.local", shop_name="Lockout Shop")
    real_otp = get_test_outbox(auth_app)[-1]["otp"]
    wrong_otp = "000000" if real_otp != "000000" else "999999"

    for _ in range(4):
        r = client.post("/api/auth/verify-email", json={"email": "lockout@shop.local", "otp": wrong_otp})
        assert r.status_code == 400
        assert "Invalid verification code" in r.get_json()["error"]["message"]

    r5 = client.post("/api/auth/verify-email", json={"email": "lockout@shop.local", "otp": wrong_otp})
    assert r5.status_code == 400
    assert "Maximum verification attempts exceeded" in r5.get_json()["error"]["message"]

    r_real = client.post("/api/auth/verify-email", json={"email": "lockout@shop.local", "otp": real_otp})
    assert r_real.status_code == 400

    auth_app.config["EMAIL_VERIFICATION_VERIFY_MAX_PER_15M"] = 6
    hit_429 = False
    for _ in range(20):
        res = client.post("/api/auth/verify-email", json={"email": "lockout@shop.local", "otp": wrong_otp})
        if res.status_code == 429:
            hit_429 = True
            break
    assert hit_429 is True


def test_otp_migration_upgrade_and_downgrade(tmp_path):
    from flask_migrate import downgrade as alembic_downgrade
    from flask_migrate import upgrade as alembic_upgrade
    from sqlalchemy import inspect

    db_file = tmp_path / "otp_mig.db"
    app = create_app(
        "testing",
        config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}"},
    )
    with app.app_context():
        alembic_upgrade(revision="b2c3d4e5f6a7")
        cols_before = {c["name"] for c in inspect(db.engine).get_columns("auth_action_tokens")}
        assert "otp_nonce" not in cols_before and "failed_attempts" not in cols_before

        alembic_upgrade(revision="d3e4f5a6b7c8")
        cols_after = {c["name"] for c in inspect(db.engine).get_columns("auth_action_tokens")}
        assert "otp_nonce" in cols_after and "failed_attempts" in cols_after

        alembic_downgrade(revision="b2c3d4e5f6a7")
        cols_down = {c["name"] for c in inspect(db.engine).get_columns("auth_action_tokens")}
        assert "otp_nonce" not in cols_down and "failed_attempts" not in cols_down
