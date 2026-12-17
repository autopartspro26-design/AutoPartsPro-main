from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException
from app.services.rate_limiter import RateLimiterUnavailableError


def register_error_handlers(app: Flask) -> None:
    """Register centralized JSON error handlers without leaking internal details."""

    @app.errorhandler(RateLimiterUnavailableError)
    def handle_rate_limiter_unavailable(_exc: RateLimiterUnavailableError):
        return (
            jsonify(
                {
                    "error": {
                        "code": 503,
                        "name": "Service Unavailable",
                        "message": "Service temporarily unavailable. Please try again shortly.",
                    }
                }
            ),
            503,
        )

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc: HTTPException):
        return (
            jsonify(
                {
                    "error": {
                        "code": exc.code or 500,
                        "name": exc.name,
                        "message": exc.description,
                    }
                }
            ),
            exc.code or 500,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_exception(_exc: Exception):
        app.logger.exception("Unhandled server exception")
        return (
            jsonify(
                {
                    "error": {
                        "code": 500,
                        "name": "Internal Server Error",
                        "message": "An unexpected internal error occurred.",
                    }
                }
            ),
            500,
        )
