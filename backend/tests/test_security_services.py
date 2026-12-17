import time
import uuid

import jwt
import pytest

from app import create_app
from app.services import (
    AccessTokenError,
    InvalidTokenError,
    PasswordPolicyError,
    TokenExpiredError,
    create_access_token,
    decode_access_token,
    generate_family_id,
    generate_refresh_token,
    hash_opaque_token,
    hash_password,
    needs_rehash,
    validate_password_policy,
    verify_opaque_token,
    verify_password,
)


@pytest.fixture()
def app_ctx():
    app = create_app(
        "testing",
        config_overrides={"JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long"},
    )
    with app.app_context():
        yield app


def test_argon2id_hash_verify_salts_and_rehash():
    pw = "Workshop@2026!"
    h1 = hash_password(pw)
    h2 = hash_password(pw)

    assert h1.startswith("$argon2id$")
    assert h2.startswith("$argon2id$")
    assert h1 != h2  # unique random salts
    assert verify_password(pw, h1) is True
    assert verify_password("WrongPass123!", h1) is False

    # Malformed / unsupported hashes fail closed without raising
    assert verify_password(pw, None) is False
    assert verify_password(pw, "") is False
    assert verify_password(pw, "not-a-valid-hash") is False
    assert verify_password(pw, "$2b$12$abcdefghijklmnopqrstuv") is False
    assert needs_rehash("not-a-valid-hash") is False

    # Rehash detection when parameters change
    assert needs_rehash(h1, time_cost=3, memory_cost=65536, parallelism=4) is False
    assert needs_rehash(h1, time_cost=4, memory_cost=65536, parallelism=4) is True


def test_password_policy_validation():
    for bad in ("", "   ", "Short1!", "onlylettersonly", "12345678901", "A1" * 70):
        with pytest.raises(PasswordPolicyError):
            validate_password_policy(bad)
    validate_password_policy("ValidPart#2026")


def test_jwt_creation_claims_and_validation(app_ctx):
    token = create_access_token(user_id=7, shop_id=3, token_version=2)
    raw_claims = jwt.decode(
        token,
        app_ctx.config["JWT_SECRET_KEY"],
        algorithms=["HS256"],
    )
    assert set(raw_claims.keys()) == {"sub", "sid", "tv", "jti", "iat", "exp"}
    assert raw_claims["exp"] - raw_claims["iat"] == 900
    assert "role" not in raw_claims
    assert "email" not in raw_claims

    decoded = decode_access_token(token)
    assert decoded["user_id"] == 7
    assert decoded["shop_id"] == 3
    assert decoded["token_version"] == 2
    assert isinstance(decoded["jti"], str) and len(decoded["jti"]) == 32


def test_jwt_rejects_expired_bad_sig_bad_alg_and_missing_claims(app_ctx):
    # Expired token
    expired = create_access_token(user_id=1, shop_id=1, token_version=1, expires_in_seconds=1)
    time.sleep(1.2)
    with pytest.raises(TokenExpiredError):
        decode_access_token(expired)

    # Wrong signature
    wrong_sig = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "x", "iat": int(time.time()), "exp": int(time.time()) + 60},
        "wrong-secret-key-wrong-secret-key-32bytes",
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(wrong_sig)

    # Wrong algorithm
    wrong_alg = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "x", "iat": int(time.time()), "exp": int(time.time()) + 60},
        app_ctx.config["JWT_SECRET_KEY"],
        algorithm="HS512",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(wrong_alg)

    # Missing required claim (tv)
    missing_tv = jwt.encode(
        {"sub": "1", "sid": 1, "jti": "x", "iat": int(time.time()), "exp": int(time.time()) + 60},
        app_ctx.config["JWT_SECRET_KEY"],
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(missing_tv)

    # Invalid creator inputs
    for kwargs in (
        {"user_id": 0, "shop_id": 1, "token_version": 1},
        {"user_id": True, "shop_id": 1, "token_version": 1},
        {"user_id": 1, "shop_id": -5, "token_version": 1},
        {"user_id": 1, "shop_id": 1, "token_version": -1},
        {"user_id": 1, "shop_id": 1, "token_version": True},
    ):
        with pytest.raises(InvalidTokenError):
            create_access_token(**kwargs)


def test_jwt_token_version_zero_and_lifetime_bounds(app_ctx):
    # tv=0 accepted on create and decode
    tok_tv0 = create_access_token(user_id=2, shop_id=3, token_version=0)
    decoded_tv0 = decode_access_token(tok_tv0)
    assert decoded_tv0["token_version"] == 0

    secret = app_ctx.config["JWT_SECRET_KEY"]
    now = int(time.time())

    # Boolean / negative tv rejected on decode
    for bad_tv in (-1, True, False, "1"):
        bad_tok = jwt.encode(
            {"sub": "1", "sid": 1, "tv": bad_tv, "jti": "j1", "iat": now, "exp": now + 60},
            secret,
            algorithm="HS256",
        )
        with pytest.raises(InvalidTokenError):
            decode_access_token(bad_tok)

    # Token exceeding 15-minute max lifetime rejected
    over_ttl = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "j2", "iat": now, "exp": now + 901},
        secret,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(over_ttl)

    # exp <= iat rejected (unexpired future iat > exp -> InvalidTokenError; exp == now -> TokenExpiredError)
    bad_order = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "j3", "iat": now + 60, "exp": now + 30},
        secret,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(bad_order)

    zero_ttl = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "j3b", "iat": now, "exp": now},
        secret,
        algorithm="HS256",
    )
    with pytest.raises(TokenExpiredError):
        decode_access_token(zero_ttl)

    # Boolean / invalid iat & exp rejected
    for bad_iat, bad_exp in ((True, now + 60), ("100", now + 60), (now, "not-an-int")):
        bad_ts = jwt.encode(
            {"sub": "1", "sid": 1, "tv": 1, "jti": "j4", "iat": bad_iat, "exp": bad_exp},
            secret,
            algorithm="HS256",
        )
        with pytest.raises(InvalidTokenError):
            decode_access_token(bad_ts)

    bool_exp = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "j4b", "iat": now, "exp": True},
        secret,
        algorithm="HS256",
    )
    with pytest.raises(AccessTokenError):
        decode_access_token(bool_exp)

    # Future-issued iat within 30s skew accepted; >30s rejected
    near_future = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "j5", "iat": now + 10, "exp": now + 600},
        secret,
        algorithm="HS256",
    )
    assert decode_access_token(near_future)["iat"] == now + 10

    far_future = jwt.encode(
        {"sub": "1", "sid": 1, "tv": 1, "jti": "j6", "iat": now + 45, "exp": now + 600},
        secret,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError, match="future"):
        decode_access_token(far_future)


def test_opaque_refresh_token_utilities():
    raw1, hash1 = generate_refresh_token()
    raw2, hash2 = generate_refresh_token()

    assert raw1 != raw2
    assert hash1 != hash2
    assert raw1 != hash1
    assert len(raw1) >= 43  # 256-bit base64url
    assert len(hash1) == 64
    assert hash_opaque_token(raw1) == hash1
    assert verify_opaque_token(raw1, hash1) is True
    assert verify_opaque_token(raw2, hash1) is False

    fam = generate_family_id()
    parsed = uuid.UUID(fam, version=4)
    assert str(parsed) == fam


def test_production_rejects_weak_or_shared_jwt_secrets(monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "prod-flask-secret-key-at-least-32-chars")
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://user:pass@127.0.0.1:3306/autoparts_pro?charset=utf8mb4")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "autopartspro26@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-secret")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("EMAIL_FROM", "autopartspro26@gmail.com")
    monkeypatch.setenv("FRONTEND_ORIGIN", "https://app.autopartspro.com")
    monkeypatch.setenv("FRONTEND_APP_URL", "https://app.autopartspro.com")
    monkeypatch.setenv("JWT_SECRET_KEY", "dev-jwt-secret-change-me")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        create_app("production")

    monkeypatch.setenv("JWT_SECRET_KEY", "prod-flask-secret-key-at-least-32-chars")
    with pytest.raises(RuntimeError, match="distinct"):
        create_app("production")

    monkeypatch.setenv("JWT_SECRET_KEY", "prod-jwt-signing-secret-key-at-least-32")
    prod_app = create_app("production")
    assert prod_app.config["ENV_NAME"] == "production"
