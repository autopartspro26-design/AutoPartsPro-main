import secrets
from datetime import datetime, timedelta, timezone

import jwt
from flask import current_app


class AccessTokenError(ValueError):
    """Base error for JWT access-token creation or validation failures."""


class TokenExpiredError(AccessTokenError):
    """Raised when an access token has expired."""


class InvalidTokenError(AccessTokenError):
    """Raised when an access token is malformed, unsigned, or missing required claims."""


def _require_positive_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise InvalidTokenError(f"Invalid {field_name}: must be a positive integer.")
    return value


def _require_non_negative_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InvalidTokenError(f"Invalid {field_name}: must be a non-negative integer.")
    return value


def _get_jwt_secret() -> str:
    secret = current_app.config.get("JWT_SECRET_KEY")
    if not isinstance(secret, str) or not secret.strip():
        raise AccessTokenError("JWT_SECRET_KEY is not configured.")
    return secret


def create_access_token(
    *,
    user_id: int,
    shop_id: int,
    token_version: int,
    expires_in_seconds: int | None = None,
) -> str:
    """Create a short-lived HS256 JWT access token from trusted server identifiers."""
    uid = _require_positive_int(user_id, "user_id")
    sid = _require_positive_int(shop_id, "shop_id")
    tv = _require_non_negative_int(token_version, "token_version")

    ttl = (
        int(expires_in_seconds)
        if expires_in_seconds is not None
        else int(current_app.config.get("JWT_ACCESS_EXPIRES_SECONDS", 900))
    )
    if ttl <= 0:
        raise AccessTokenError("Access token TTL must be positive.")

    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(uid),
        "sid": sid,
        "tv": tv,
        "jti": secrets.token_hex(16),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
    }
    secret = _get_jwt_secret()
    algorithm = str(current_app.config.get("JWT_ALGORITHM", "HS256"))
    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_access_token(token: str) -> dict:
    """Validate and decode an HS256 JWT access token, returning normalized claims."""
    if not isinstance(token, str) or not token.strip():
        raise InvalidTokenError("Access token is required.")

    secret = _get_jwt_secret()
    algorithm = str(current_app.config.get("JWT_ALGORITHM", "HS256"))

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Malformed token header.") from exc

    if header.get("alg") != algorithm:
        raise InvalidTokenError("Unsupported token algorithm.")

    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[algorithm],
            options={"require": ["sub", "sid", "tv", "jti", "iat", "exp"], "verify_iat": False},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("Access token has expired.") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid access token.") from exc

    sub_raw = claims.get("sub")
    if not isinstance(sub_raw, str) or not sub_raw.isdigit():
        raise InvalidTokenError("Invalid sub claim.")
    user_id = _require_positive_int(int(sub_raw), "sub")
    shop_id = _require_positive_int(claims.get("sid"), "sid")
    token_version = _require_non_negative_int(claims.get("tv"), "tv")
    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise InvalidTokenError("Invalid jti claim.")

    iat = _require_non_negative_int(claims.get("iat"), "iat")
    now_ts = int(datetime.now(timezone.utc).timestamp())
    if iat > now_ts + 30:
        raise InvalidTokenError("Token issued-at timestamp is too far in the future.")

    exp = _require_non_negative_int(claims.get("exp"), "exp")
    if exp <= iat:
        raise InvalidTokenError("Invalid token lifetime: exp must be greater than iat.")
    max_ttl = int(current_app.config.get("JWT_ACCESS_EXPIRES_SECONDS", 900))
    if exp - iat > max_ttl:
        raise InvalidTokenError("Token lifetime exceeds maximum allowed duration.")

    return {
        "user_id": user_id,
        "shop_id": shop_id,
        "token_version": token_version,
        "jti": jti,
        "iat": iat,
        "exp": exp,
    }
