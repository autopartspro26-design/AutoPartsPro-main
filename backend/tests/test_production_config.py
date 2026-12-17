from zoneinfo import ZoneInfo
import pytest

from app.config import get_config, validate_security_config


def _base_prod_env(monkeypatch, **overrides):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "prod-secret-key-at-least-32-chars-long-A")
    monkeypatch.setenv("JWT_SECRET_KEY", "prod-jwt-secret-key-at-least-32-chars-B")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true")
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "Lax")
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kolkata")
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://user:supersecretpw@127.0.0.1:3306/autoparts_pro?charset=utf8mb4")
    monkeypatch.setenv("REDIS_URL", "rediss://:secretredis@redis.example.com:6379/0")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "autopartspro26@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "super-secret-app-password")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("EMAIL_FROM", "autopartspro26@gmail.com")
    monkeypatch.setenv("FRONTEND_ORIGIN", "https://app.autopartspro.com")
    monkeypatch.setenv("FRONTEND_APP_URL", "https://app.autopartspro.com")
    for k, v in overrides.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)


def test_production_missing_and_empty_database_url_rejected(monkeypatch):
    _base_prod_env(monkeypatch, DATABASE_URL=None)
    cfg_missing = get_config("production")
    assert cfg_missing["SQLALCHEMY_DATABASE_URI"] == ""
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        validate_security_config(cfg_missing)

    _base_prod_env(monkeypatch, DATABASE_URL="   ")
    cfg_empty = get_config("production")
    assert cfg_empty["SQLALCHEMY_DATABASE_URI"] == ""
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        validate_security_config(cfg_empty)


def test_production_invalid_and_non_mysql_database_url_rejected_without_leaking_credentials(monkeypatch):
    _base_prod_env(monkeypatch, DATABASE_URL="not-a-valid-url://user:TopSecretPass999")
    with pytest.raises(RuntimeError) as exc_bad:
        validate_security_config(get_config("production"))
    assert "TopSecretPass999" not in str(exc_bad.value)

    _base_prod_env(monkeypatch, DATABASE_URL="sqlite:///prod.db")
    with pytest.raises(RuntimeError, match="MySQL"):
        validate_security_config(get_config("production"))

    _base_prod_env(monkeypatch, DATABASE_URL="sqlite:///:memory:")
    with pytest.raises(RuntimeError, match="MySQL"):
        validate_security_config(get_config("production"))

    _base_prod_env(monkeypatch, DATABASE_URL="mysql+pymysql://user:TopSecretPass999@127.0.0.1:3306")
    with pytest.raises(RuntimeError) as exc_nodb:
        validate_security_config(get_config("production"))
    assert "TopSecretPass999" not in str(exc_nodb.value)


def test_production_valid_mysql_url_and_dev_test_sqlite_fallback(monkeypatch):
    _base_prod_env(monkeypatch)
    prod_cfg = get_config("production")
    validate_security_config(prod_cfg)
    assert prod_cfg["DATABASE_CONFIGURED"] is True
    assert prod_cfg["SQLALCHEMY_DATABASE_URI"].startswith("mysql+pymysql://")

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    dev_cfg = get_config("development")
    validate_security_config(dev_cfg)
    assert dev_cfg["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"
    assert dev_cfg["DATABASE_CONFIGURED"] is False

    test_cfg = get_config("testing")
    validate_security_config(test_cfg)
    assert test_cfg["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"


def test_app_timezone_loading_default_and_validation(monkeypatch):
    _base_prod_env(monkeypatch, APP_TIMEZONE=None)
    cfg_default = get_config("production")
    assert cfg_default["APP_TIMEZONE"] == "Asia/Kolkata"
    assert ZoneInfo(cfg_default["APP_TIMEZONE"]).key == "Asia/Kolkata"
    validate_security_config(cfg_default)

    _base_prod_env(monkeypatch, APP_TIMEZONE="UTC")
    cfg_env = get_config("production")
    assert cfg_env["APP_TIMEZONE"] == "UTC"
    validate_security_config(cfg_env)

    _base_prod_env(monkeypatch, APP_TIMEZONE="")
    with pytest.raises(RuntimeError, match="APP_TIMEZONE"):
        validate_security_config(get_config("production"))

    _base_prod_env(monkeypatch, APP_TIMEZONE="Mars/Olympus_Mons")
    with pytest.raises(RuntimeError, match="APP_TIMEZONE"):
        validate_security_config(get_config("production"))


def test_production_redis_url_and_trusted_proxy_hops_validation(monkeypatch):
    _base_prod_env(monkeypatch, REDIS_URL=None)
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        validate_security_config(get_config("production"))

    _base_prod_env(monkeypatch, REDIS_URL="http://localhost:6379/0")
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        validate_security_config(get_config("production"))

    for bad_hops in ("-1", "6", "abc"):
        _base_prod_env(monkeypatch, TRUSTED_PROXY_HOPS=bad_hops)
        with pytest.raises(RuntimeError, match="TRUSTED_PROXY_HOPS"):
            validate_security_config(get_config("production"))

    _base_prod_env(monkeypatch, REDIS_URL="redis://:secretredis@/0")
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        validate_security_config(get_config("production"))


def test_production_smtp_and_origin_validation(monkeypatch):
    _base_prod_env(monkeypatch, SMTP_HOST=None)
    with pytest.raises(RuntimeError, match="SMTP_HOST"):
        validate_security_config(get_config("production"))

    for bad_port in ("", "abc", "0", "-1", "70000"):
        _base_prod_env(monkeypatch, SMTP_PORT=bad_port)
        with pytest.raises(RuntimeError, match="SMTP_PORT"):
            get_config("production")

    _base_prod_env(monkeypatch, SMTP_PORT=None)
    assert get_config("production")["SMTP_PORT"] == 587
    _base_prod_env(monkeypatch, SMTP_PORT="465")
    assert get_config("production")["SMTP_PORT"] == 465

    _base_prod_env(monkeypatch, SMTP_USE_TLS="false")
    with pytest.raises(RuntimeError, match="SMTP_USE_TLS"):
        validate_security_config(get_config("production"))

    _base_prod_env(monkeypatch, SMTP_USERNAME=None, SMTP_USER=None)
    with pytest.raises(RuntimeError, match="SMTP_USERNAME"):
        validate_security_config(get_config("production"))

    _base_prod_env(monkeypatch, SMTP_PASSWORD=None)
    with pytest.raises(RuntimeError, match="SMTP_PASSWORD"):
        validate_security_config(get_config("production"))

    for bad_email in ("not-an-email", "a@.com", "a@b.", "a@b", "@gmail.com"):
        _base_prod_env(monkeypatch, EMAIL_FROM=bad_email)
        with pytest.raises(RuntimeError, match="EMAIL_FROM"):
            validate_security_config(get_config("production"))

    for good_email in ("autopartspro26@gmail.com", "AutoParts Pro <autopartspro26@gmail.com>"):
        _base_prod_env(monkeypatch, EMAIL_FROM=good_email)
        validate_security_config(get_config("production"))

    # FRONTEND_ORIGIN / FRONTEND_ORIGINS validation
    _base_prod_env(monkeypatch, FRONTEND_ORIGIN=None, FRONTEND_ORIGINS=None)
    with pytest.raises(RuntimeError, match="FRONTEND_ORIGIN"):
        validate_security_config(get_config("production"))

    for bad_origin in (
        "http://app.autopartspro.com",
        "https://localhost:8443",
        "https://127.0.0.1:8443",
        "*",
        "https://*.autopartspro.com",
        "https://app.autopartspro.com/subpath",
    ):
        _base_prod_env(monkeypatch, FRONTEND_ORIGIN=bad_origin)
        with pytest.raises(RuntimeError, match="FRONTEND_ORIGIN"):
            validate_security_config(get_config("production"))

    # Plural FRONTEND_ORIGINS alias works when FRONTEND_ORIGIN is unset
    _base_prod_env(
        monkeypatch,
        FRONTEND_ORIGIN=None,
        FRONTEND_ORIGINS="https://app.autopartspro.com,https://admin.autopartspro.com",
    )
    cfg_plural = get_config("production")
    validate_security_config(cfg_plural)
    assert cfg_plural["FRONTEND_ORIGINS"] == [
        "https://app.autopartspro.com",
        "https://admin.autopartspro.com",
    ]

    # FRONTEND_APP_URL validation
    _base_prod_env(monkeypatch, FRONTEND_APP_URL=None)
    with pytest.raises(RuntimeError, match="FRONTEND_APP_URL"):
        validate_security_config(get_config("production"))

    for bad_app_url in (
        "http://app.autopartspro.com",
        "https://localhost:8443",
        "https://app.autopartspro.com/?next=/",
    ):
        _base_prod_env(monkeypatch, FRONTEND_APP_URL=bad_app_url)
        with pytest.raises(RuntimeError, match="FRONTEND_APP_URL"):
            validate_security_config(get_config("production"))


def test_frontend_origin_normalization_deduplication_and_cors_consistency(monkeypatch):
    from app import create_app
    from app.services.auth_session_service import validate_request_origin

    _base_prod_env(
        monkeypatch,
        FRONTEND_ORIGIN="HTTPS://APP.AutoPartsPro.COM/, https://admin.autopartspro.com:8443/ , https://app.autopartspro.com",
    )
    prod_app = create_app("production")
    assert prod_app.config["FRONTEND_ORIGINS"] == [
        "https://app.autopartspro.com",
        "https://admin.autopartspro.com:8443",
    ]

    # Both Flask-CORS and validate_request_origin accept exact normalized origin and reject mismatched origin
    client = prod_app.test_client()
    ok_cors = client.get("/api/health", headers={"Origin": "https://app.autopartspro.com"})
    assert ok_cors.headers.get("Access-Control-Allow-Origin") == "https://app.autopartspro.com"

    bad_cors = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert bad_cors.headers.get("Access-Control-Allow-Origin") is None

    assert validate_request_origin(
        origin="https://app.autopartspro.com",
        referer=None,
        allowed_origins=prod_app.config["FRONTEND_ORIGINS"],
    ) is True
    assert validate_request_origin(
        origin="https://evil.example.com",
        referer=None,
        allowed_origins=prod_app.config["FRONTEND_ORIGINS"],
    ) is False

    # Malformed origins are rejected rather than silently accepted even in development
    monkeypatch.setenv("FRONTEND_ORIGIN", "not-a-valid-origin")
    with pytest.raises(RuntimeError, match="FRONTEND_ORIGIN"):
        get_config("development")


def test_smtp_uses_explicit_ssl_context_and_redacts_secrets_on_failure(monkeypatch, caplog):
    import logging
    from app import create_app
    from app.services import email_service

    _base_prod_env(monkeypatch)
    prod_app = create_app("production")

    sentinel_ctx = object()
    monkeypatch.setattr(email_service.ssl, "create_default_context", lambda: sentinel_ctx)

    recorded = {}

    class _FakeSMTP:
        def __init__(self, host, port, timeout=None):
            recorded["host"] = host
            recorded["port"] = port
            recorded["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            recorded["ehlo"] = recorded.get("ehlo", 0) + 1

        def starttls(self, *, context=None):
            recorded["starttls_context"] = context

        def login(self, user, password):
            recorded["login_user"] = user
            recorded["login_password"] = password

        def send_message(self, msg):
            recorded["sent_subject"] = msg["Subject"]

    monkeypatch.setattr(email_service.smtplib, "SMTP", _FakeSMTP)

    with prod_app.app_context():
        email_service.send_verification_email(
            to_email="owner@autopartspro.com",
            raw_token="654321",
            shop_name="Apex Parts",
        )

    assert recorded["host"] == "smtp.gmail.com"
    assert recorded["port"] == 587
    assert recorded["timeout"] == 10
    assert recorded["starttls_context"] is sentinel_ctx
    assert recorded["login_user"] == "autopartspro26@gmail.com"
    assert recorded["login_password"] == "super-secret-app-password"

    class _FailingSMTP(_FakeSMTP):
        def send_message(self, msg):
            raise RuntimeError("SMTP auth/send failed with super-secret-app-password and 654321")

    monkeypatch.setattr(email_service.smtplib, "SMTP", _FailingSMTP)
    with caplog.at_level(logging.ERROR):
        with prod_app.app_context():
            with pytest.raises(email_service.EmailDeliveryError, match="Failed to deliver verification email"):
                email_service.send_verification_email(
                    to_email="owner@autopartspro.com",
                    raw_token="654321",
                    shop_name="Apex Parts",
                )

    assert "super-secret-app-password" not in caplog.text
    assert "654321" not in caplog.text
