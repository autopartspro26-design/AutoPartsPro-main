from app import create_app
from app.extensions import db, migrate


def test_required_dependencies_import():
    """Verify all required backend packages import cleanly."""
    import flask
    import flask_cors
    import flask_migrate
    import flask_sqlalchemy
    import jwt
    import pymysql
    import sqlalchemy
    import werkzeug

    assert flask is not None
    assert sqlalchemy is not None
    assert flask_sqlalchemy is not None
    assert flask_migrate is not None
    assert flask_cors is not None
    assert pymysql is not None
    assert jwt is not None
    assert werkzeug is not None


def test_flask_app_startup_and_sqlalchemy_init():
    """Verify create_app initializes Flask, SQLAlchemy, and Flask-Migrate cleanly."""
    app = create_app("testing")
    assert app is not None
    assert app.config["TESTING"] is True
    with app.app_context():
        assert db.engine is not None
        assert "sqlalchemy" in app.extensions
        assert migrate is not None


def test_config_loading_from_env(monkeypatch):
    """Verify environment variables populate Flask configuration."""
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-at-least-32-chars-long")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars-long")
    monkeypatch.setenv("FRONTEND_ORIGIN", "https://app.autopartspro.com,https://admin.autopartspro.com")
    monkeypatch.setenv("FRONTEND_APP_URL", "https://app.autopartspro.com")
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://user:pass@127.0.0.1:3306/autoparts_pro?charset=utf8mb4")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "autopartspro26@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-secret")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("EMAIL_FROM", "autopartspro26@gmail.com")

    app = create_app()
    assert app.config["ENV_NAME"] == "production"
    assert app.config["DEBUG"] is False
    assert app.config["SECRET_KEY"] == "test-secret-key-at-least-32-chars-long"
    assert app.config["JWT_SECRET_KEY"] == "test-jwt-secret-key-at-least-32-chars-long"
    assert app.config["FRONTEND_ORIGINS"] == [
        "https://app.autopartspro.com",
        "https://admin.autopartspro.com",
    ]


def test_missing_database_config_handled_gracefully(monkeypatch):
    """Verify missing DATABASE_URL does not crash startup or /api/health."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = create_app("development")
    assert app.config["DATABASE_CONFIGURED"] is False

    client = app.test_client()
    response = client.get("/api/health", headers={"Origin": "http://localhost:8443"})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload == {
        "status": "ok",
        "service": "autoparts-pro-api",
        "environment": "development",
        "database": {
            "configured": False,
            "status": "not_configured",
        },
    }
    assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:8443"


def test_unreachable_database_does_not_leak_secrets(monkeypatch):
    """Verify /api/health reports unavailable without leaking DB credentials."""
    monkeypatch.setenv(
        "DATABASE_URL",
        "mysql+pymysql://secret_user:super_secret_pw@127.0.0.1:33999/nonexistent_db",
    )
    app = create_app("development")
    assert app.config["DATABASE_CONFIGURED"] is True

    client = app.test_client()
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ok"
    assert payload["database"] == {
        "configured": True,
        "status": "unavailable",
    }
    raw_text = response.get_data(as_text=True)
    assert "super_secret_pw" not in raw_text
    assert "secret_user" not in raw_text


def _set_prod_secrets(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "prod-secret-key-at-least-32-bytes-long-1")
    monkeypatch.setenv("JWT_SECRET_KEY", "prod-jwt-secret-key-at-least-32-bytes-long-2")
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


def test_cookie_config_defaults_by_environment(monkeypatch):
    monkeypatch.delenv("AUTH_COOKIE_SAMESITE", raising=False)
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)

    dev_app = create_app("development")
    assert dev_app.config["AUTH_COOKIE_SAMESITE"] == "Lax"
    assert dev_app.config["AUTH_COOKIE_SECURE"] is False

    test_app = create_app("testing")
    assert test_app.config["AUTH_COOKIE_SAMESITE"] == "Lax"
    assert test_app.config["AUTH_COOKIE_SECURE"] is False

    _set_prod_secrets(monkeypatch)
    prod_app = create_app("production")
    assert prod_app.config["AUTH_COOKIE_SAMESITE"] == "Lax"
    assert prod_app.config["AUTH_COOKIE_SECURE"] is True


def test_cookie_config_matrix_and_env_overrides(monkeypatch):
    import pytest

    # development + None + true -> PASS
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "none")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true")
    app = create_app("development")
    assert app.config["AUTH_COOKIE_SAMESITE"] == "None"
    assert app.config["AUTH_COOKIE_SECURE"] is True

    # development + None (no explicit Secure) -> defaults Secure=True -> PASS
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    app_none_default = create_app("development")
    assert app_none_default.config["AUTH_COOKIE_SAMESITE"] == "None"
    assert app_none_default.config["AUTH_COOKIE_SECURE"] is True

    # development + None + false -> REJECT
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "None")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SAMESITE='None' requires AUTH_COOKIE_SECURE=True"):
        create_app("development")

    # testing + Strict + false -> PASS
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "strict")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "0")
    t_app = create_app("testing")
    assert t_app.config["AUTH_COOKIE_SAMESITE"] == "Strict"
    assert t_app.config["AUTH_COOKIE_SECURE"] is False

    # production + Lax + false -> REJECT
    _set_prod_secrets(monkeypatch)
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "Lax")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError, match="Production AUTH_COOKIE_SECURE must be True"):
        create_app("production")

    # invalid SameSite -> REJECT (including empty string)
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    for bad_ss in ("invalid", ""):
        monkeypatch.setenv("AUTH_COOKIE_SAMESITE", bad_ss)
        with pytest.raises(RuntimeError, match="AUTH_COOKIE_SAMESITE"):
            create_app("development")

    # invalid Secure -> REJECT (including empty string)
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "Lax")
    for bad_sec in ("maybe", "falsehood", ""):
        monkeypatch.setenv("AUTH_COOKIE_SECURE", bad_sec)
        with pytest.raises(RuntimeError, match="AUTH_COOKIE_SECURE"):
            create_app("development")


def test_cookie_config_overrides_cannot_bypass_invariants(monkeypatch):
    import pytest

    monkeypatch.delenv("AUTH_COOKIE_SAMESITE", raising=False)
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    _set_prod_secrets(monkeypatch)

    with pytest.raises(RuntimeError, match="Production AUTH_COOKIE_SECURE must be True"):
        create_app("production", config_overrides={"AUTH_COOKIE_SECURE": False})

    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SAMESITE='None' requires AUTH_COOKIE_SECURE=True"):
        create_app(
            "development",
            config_overrides={"AUTH_COOKIE_SAMESITE": "None", "AUTH_COOKIE_SECURE": False},
        )

    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SECURE must be a boolean"):
        create_app("development", config_overrides={"AUTH_COOKIE_SECURE": "false"})

    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SAMESITE"):
        create_app("development", config_overrides={"AUTH_COOKIE_SAMESITE": "Bogus"})

    # TESTING=True must never bypass production AUTH_COOKIE_SECURE=True invariant
    with pytest.raises(RuntimeError, match="Production AUTH_COOKIE_SECURE must be True"):
        create_app(
            "production",
            config_overrides={"TESTING": True, "AUTH_COOKIE_SECURE": False},
        )

    prod_testing_app = create_app(
        "production",
        config_overrides={"TESTING": True, "AUTH_COOKIE_SECURE": True},
    )
    assert prod_testing_app.config["ENV_NAME"] == "production"
    assert prod_testing_app.config["TESTING"] is True
    assert prod_testing_app.config["AUTH_COOKIE_SECURE"] is True


def test_centralized_404_json_error():
    """Verify unknown API routes return structured JSON errors."""
    app = create_app("testing")
    client = app.test_client()
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    payload = response.get_json()
    assert payload["error"]["code"] == 404
    assert payload["error"]["name"] == "Not Found"
