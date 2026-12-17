from dataclasses import dataclass
from functools import wraps
from flask import current_app, g, jsonify, request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import Shop, ShopStaff, User
from app.services.jwt_service import AccessTokenError, decode_access_token


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Immutable, request-scoped authenticated identity resolved from JWT + MySQL."""

    user_id: int
    shop_id: int
    role: str
    token_version: int
    jti: str


def get_current_auth() -> AuthContext | None:
    """Return the verified AuthContext for the current request, if authenticated."""
    return getattr(g, "auth", None)


def _auth_json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


def _extract_bearer_token() -> str | None:
    auth_headers = request.headers.getlist("Authorization")
    if len(auth_headers) != 1:
        return None
    raw = auth_headers[0].strip()
    if not raw:
        return None
    parts = raw.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        return None
    return parts[1]


def require_auth(fn):
    """Authenticate Bearer access JWT and verify authoritative User/ShopStaff/Shop state."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = _extract_bearer_token()
        if token is None:
            return _auth_json_error(401, "Authentication required.")

        try:
            claims = decode_access_token(token)
        except AccessTokenError:
            return _auth_json_error(401, "Authentication required.")

        try:
            row = db.session.execute(
                select(User, ShopStaff, Shop)
                .join(
                    ShopStaff,
                    (ShopStaff.user_id == User.id) & (ShopStaff.shop_id == claims["shop_id"]),
                )
                .join(Shop, Shop.id == ShopStaff.shop_id)
                .where(User.id == claims["user_id"])
            ).one_or_none()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Database error during request authentication")
            return _auth_json_error(500, "An unexpected internal error occurred.")

        if row is None:
            return _auth_json_error(401, "Authentication required.")

        user, staff, shop = row
        if (
            not user.is_active
            or not user.is_verified
            or claims["token_version"] != user.token_version
            or not staff.is_active
            or not shop.is_active
        ):
            return _auth_json_error(401, "Authentication required.")

        g.auth = AuthContext(
            user_id=user.id,
            shop_id=shop.id,
            role=staff.role,
            token_version=user.token_version,
            jti=claims["jti"],
        )
        return fn(*args, **kwargs)

    return wrapper


def require_roles(*allowed_roles: str):
    """Authorize the authenticated caller against database-resolved ShopStaff roles."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            auth = get_current_auth()
            if auth is None:
                return _auth_json_error(401, "Authentication required.")
            if auth.role not in allowed_roles:
                return _auth_json_error(403, "Insufficient permissions.")
            return fn(*args, **kwargs)

        return wrapper

    return decorator
