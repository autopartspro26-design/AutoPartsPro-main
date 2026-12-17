from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import get_config, validate_security_config
from app.extensions import cors, db, migrate
from app.routes import register_blueprints
from app.utils import register_error_handlers


def create_app(
    config_name: str | None = None,
    config_overrides: dict | None = None,
) -> Flask:
    """Application factory for the AutoParts Pro Flask backend."""
    app = Flask(__name__)
    app.config.from_mapping(get_config(config_name))

    if config_overrides:
        app.config.from_mapping(config_overrides)

    validate_security_config(app.config)

    trusted_hops = int(app.config.get("TRUSTED_PROXY_HOPS", 0) or 0)
    if trusted_hops > 0:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=trusted_hops,
            x_proto=1,
            x_host=0,
            x_port=0,
            x_prefix=0,
        )

    # Ensure SQLAlchemy always has a valid URI even when DATABASE_URL is unset
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        app.config["DATABASE_CONFIGURED"] = False

    db.init_app(app)
    from app import models as _models  # noqa: F401 - register all SQLAlchemy models

    migrate.init_app(app, db)
    cors.init_app(
        app,
        resources={r"/api/*": {"origins": app.config.get("FRONTEND_ORIGINS", [])}},
        supports_credentials=True,
    )

    register_blueprints(app)
    register_error_handlers(app)

    return app
