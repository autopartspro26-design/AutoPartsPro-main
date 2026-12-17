from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from app.extensions import db

health_bp = Blueprint("health", __name__, url_prefix="/api")


@health_bp.get("/health")
def health_check():
    """Return API health and safe database connectivity status."""
    db_configured = bool(current_app.config.get("DATABASE_CONFIGURED", False))
    db_status = "not_configured"

    if db_configured:
        try:
            db.session.execute(text("SELECT 1"))
            db_status = "connected"
        except Exception:
            db.session.rollback()
            db_status = "unavailable"

    return (
        jsonify(
            {
                "status": "ok",
                "service": "autoparts-pro-api",
                "environment": current_app.config.get("ENV_NAME", "development"),
                "database": {
                    "configured": db_configured,
                    "status": db_status,
                },
            }
        ),
        200,
    )
