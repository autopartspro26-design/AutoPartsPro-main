import os
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

_BACKEND_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(_BACKEND_ENV_PATH)

INSECURE_DEFAULT_SECRETS = {
    "",
    "dev-secret-key-change-me",
    "dev-jwt-secret-change-me",
    "change-me-in-production",
    "change-me-jwt-in-production",
    "secret",
    "jwt-secret",
}


def _normalize_origin(raw_origin: str, *, name: str = "FRONTEND_ORIGIN") -> str:
    if not isinstance(raw_origin, str):
        raise RuntimeError(f"{name} must be a valid HTTP(S) origin.")
    cleaned = raw_origin.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise RuntimeError(f"{name} contains a malformed origin.")
    if "*" in cleaned:
        raise RuntimeError(f"{name} must not contain wildcards.")
    try:
        parsed = urlsplit(cleaned)
        port = parsed.port
    except ValueError as exc:
        raise RuntimeError(f"{name} contains a malformed origin.") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise RuntimeError(f"{name} must use http:// or https://.")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise RuntimeError(f"{name} must include a valid hostname without credentials.")
    if parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        raise RuntimeError(f"{name} must be an exact origin without a path, query, or fragment.")
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if port is not None:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def _parse_origins(raw: str, *, allow_dev_default: bool = True) -> list[str]:
    items = [origin.strip() for origin in raw.split(",") if origin.strip()]
    if not items:
        return ["http://localhost:8443"] if allow_dev_default else []
    normalized = [_normalize_origin(origin, name="FRONTEND_ORIGIN") for origin in items]
    return list(dict.fromkeys(normalized))


def _is_valid_email_address(addr: str) -> bool:
    if not addr or any(ch.isspace() for ch in addr) or addr.count("@") != 1:
        return False
    local, domain = addr.split("@", 1)
    if not local or not domain or "." not in domain:
        return False
    labels = domain.split(".")
    return len(labels) >= 2 and all(bool(label) for label in labels)
def _is_disallowed_prod_host(hostname: str) -> bool:
    host = hostname.strip().lower().strip("[]")
    return host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or host.endswith(".localhost")


def _validate_prod_https_url(raw_url: str, *, name: str, allow_path: bool) -> None:
    if not raw_url or any(ch.isspace() for ch in raw_url):
        raise RuntimeError(f"Production {name} must be a valid HTTPS URL.")
    if "*" in raw_url:
        raise RuntimeError(f"Production {name} must not contain wildcards.")
    try:
        parsed = urlsplit(raw_url)
        _ = parsed.port
    except ValueError as exc:
        raise RuntimeError(f"Production {name} is malformed.") from exc
    if parsed.scheme.lower() != "https":
        raise RuntimeError(f"Production {name} must use https://.")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise RuntimeError(f"Production {name} must include a valid hostname without credentials.")
    if _is_disallowed_prod_host(parsed.hostname):
        raise RuntimeError(f"Production {name} must not use localhost or loopback addresses.")
    if parsed.query or parsed.fragment:
        raise RuntimeError(f"Production {name} must not include query or fragment components.")
    if not allow_path and parsed.path not in {"", "/"}:
        raise RuntimeError(f"Production {name} must be an exact origin without a path.")


_SAMESITE_MAP = {"lax": "Lax", "strict": "Strict", "none": "None"}


def _parse_samesite(raw: str) -> str:
    normalized = _SAMESITE_MAP.get(raw.strip().lower()) if isinstance(raw, str) else None
    if normalized is None:
        raise RuntimeError("AUTH_COOKIE_SAMESITE must be one of: Lax, Strict, None.")
    return normalized


def _parse_bool_env(raw: str, name: str) -> bool:
    val = raw.strip().lower()
    if val in {"1", "true", "yes"}:
        return True
    if val in {"0", "false", "no"}:
        return False
    raise RuntimeError(f"{name} must be an explicit boolean (true/false or 1/0).")


def validate_security_config(config: dict) -> None:
    """Fail fast on invalid cookie settings or weak production signing secrets."""
    samesite = _parse_samesite(config.get("AUTH_COOKIE_SAMESITE"))
    config["AUTH_COOKIE_SAMESITE"] = samesite

    cookie_secure = config.get("AUTH_COOKIE_SECURE")
    if not isinstance(cookie_secure, bool):
        raise RuntimeError("AUTH_COOKIE_SECURE must be a boolean.")

    if samesite == "None" and cookie_secure is not True:
        raise RuntimeError("AUTH_COOKIE_SAMESITE='None' requires AUTH_COOKIE_SECURE=True.")

    env_name = str(config.get("ENV_NAME", "development")).lower()
    if env_name == "production" and cookie_secure is not True:
        raise RuntimeError("Production AUTH_COOKIE_SECURE must be True.")

    trusted_hops = config.get("TRUSTED_PROXY_HOPS", 0)
    if isinstance(trusted_hops, bool) or not isinstance(trusted_hops, int) or trusted_hops < 0 or trusted_hops > 5:
        raise RuntimeError("TRUSTED_PROXY_HOPS must be an integer between 0 and 5.")

    raw_origins = config.get("FRONTEND_ORIGINS")
    if isinstance(raw_origins, (list, tuple)):
        config["FRONTEND_ORIGINS"] = list(
            dict.fromkeys(_normalize_origin(o, name="FRONTEND_ORIGIN") for o in raw_origins)
        )
    elif raw_origins is not None:
        raise RuntimeError("FRONTEND_ORIGINS must be a list of origins.")

    if env_name != "production" or config.get("TESTING"):
        return

    tz_name = str(config.get("APP_TIMEZONE") or "").strip()
    if not tz_name:
        raise RuntimeError("Production APP_TIMEZONE must be configured with a valid IANA timezone.")
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise RuntimeError(f"Invalid APP_TIMEZONE '{tz_name}': timezone data not found.") from exc

    raw_db_uri = str(config.get("SQLALCHEMY_DATABASE_URI") or "").strip()
    if not raw_db_uri:
        raise RuntimeError("Production DATABASE_URL must be configured.")
    try:
        parsed_url = make_url(raw_db_uri)
    except (ArgumentError, Exception):
        raise RuntimeError("Production DATABASE_URL is malformed or invalid.") from None
    if parsed_url.get_backend_name() != "mysql":
        raise RuntimeError("Production DATABASE_URL must use a MySQL dialect.")
    if not parsed_url.host or not (parsed_url.database or "").strip():
        raise RuntimeError("Production DATABASE_URL must include a MySQL host and database name.")

    raw_redis_url = str(config.get("REDIS_URL") or "").strip()
    if not raw_redis_url:
        raise RuntimeError("Production REDIS_URL must be configured for shared rate limiting.")
    if not (raw_redis_url.startswith("redis://") or raw_redis_url.startswith("rediss://")):
        raise RuntimeError("Production REDIS_URL must use redis:// or rediss:// scheme.")
    try:
        parsed_redis = urlsplit(raw_redis_url)
        _ = parsed_redis.port
    except ValueError:
        raise RuntimeError("Production REDIS_URL is malformed.") from None
    if not parsed_redis.hostname:
        raise RuntimeError("Production REDIS_URL must include a hostname.")

    smtp_host = str(config.get("SMTP_HOST") or "").strip()
    if not smtp_host:
        raise RuntimeError("Production SMTP_HOST must be configured.")
    smtp_port = config.get("SMTP_PORT")
    if isinstance(smtp_port, bool) or not isinstance(smtp_port, int) or smtp_port < 1 or smtp_port > 65535:
        raise RuntimeError("Production SMTP_PORT must be a valid port between 1 and 65535.")
    if config.get("SMTP_USE_TLS") is not True:
        raise RuntimeError("Production SMTP_USE_TLS must be True.")
    smtp_user = str(config.get("SMTP_USERNAME") or config.get("SMTP_USER") or "").strip()
    if not smtp_user:
        raise RuntimeError("Production SMTP_USERNAME must be configured.")
    smtp_password = str(config.get("SMTP_PASSWORD") or "").strip()
    if not smtp_password:
        raise RuntimeError("Production SMTP_PASSWORD must be configured.")
    email_from = str(config.get("EMAIL_FROM") or "").strip()
    _, parsed_from_addr = parseaddr(email_from)
    if not email_from or not _is_valid_email_address(parsed_from_addr.strip()):
        raise RuntimeError("Production EMAIL_FROM must be a valid email address.")

    frontend_origins = config.get("FRONTEND_ORIGINS")
    if not isinstance(frontend_origins, (list, tuple)) or not frontend_origins:
        raise RuntimeError("Production FRONTEND_ORIGIN must be configured.")
    for origin in frontend_origins:
        _validate_prod_https_url(str(origin or "").strip(), name="FRONTEND_ORIGIN", allow_path=False)

    frontend_app_url = str(config.get("FRONTEND_APP_URL") or "").strip()
    if not frontend_app_url:
        raise RuntimeError("Production FRONTEND_APP_URL must be configured.")
    _validate_prod_https_url(frontend_app_url, name="FRONTEND_APP_URL", allow_path=True)

    secret_key = str(config.get("SECRET_KEY", "")).strip()
    jwt_secret = str(config.get("JWT_SECRET_KEY", "")).strip()

    if secret_key in INSECURE_DEFAULT_SECRETS or len(secret_key) < 32:
        raise RuntimeError("Production SECRET_KEY must be at least 32 characters and non-default.")
    if jwt_secret in INSECURE_DEFAULT_SECRETS or len(jwt_secret) < 32:
        raise RuntimeError("Production JWT_SECRET_KEY must be at least 32 characters and non-default.")
    if jwt_secret == secret_key:
        raise RuntimeError("Production JWT_SECRET_KEY must be distinct from SECRET_KEY.")


class BaseConfig:
    """Base Flask configuration loaded from environment variables."""

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}


def get_config(config_name: str | None = None) -> dict:
    """Build configuration dictionary dynamically from environment variables."""
    env_name = (config_name or os.environ.get("FLASK_ENV", "development")).lower()
    raw_db_url = os.environ.get("DATABASE_URL", "").strip()
    is_testing = env_name == "testing"
    is_dev = env_name == "development"
    is_prod = env_name == "production"

    if "AUTH_COOKIE_SAMESITE" in os.environ:
        cookie_samesite = _parse_samesite(os.environ["AUTH_COOKIE_SAMESITE"])
    else:
        cookie_samesite = "Lax"

    if "AUTH_COOKIE_SECURE" in os.environ:
        cookie_secure = _parse_bool_env(os.environ["AUTH_COOKIE_SECURE"], "AUTH_COOKIE_SECURE")
    else:
        cookie_secure = is_prod or cookie_samesite == "None"

    if is_testing:
        db_configured = False
        db_uri = "sqlite:///:memory:"
    elif is_prod:
        db_configured = bool(raw_db_url)
        db_uri = raw_db_url
    else:
        db_configured = bool(raw_db_url)
        db_uri = raw_db_url or "sqlite:///:memory:"

    app_timezone = os.environ.get("APP_TIMEZONE", "Asia/Kolkata").strip() if "APP_TIMEZONE" in os.environ else "Asia/Kolkata"
    smtp_host = "" if is_testing else os.environ.get("SMTP_HOST", "").strip()
    smtp_user = (
        os.environ.get("SMTP_USERNAME", "").strip()
        or os.environ.get("SMTP_USER", "").strip()
    )
    smtp_use_tls = (
        _parse_bool_env(os.environ["SMTP_USE_TLS"], "SMTP_USE_TLS")
        if "SMTP_USE_TLS" in os.environ
        else True
    )

    if "SMTP_PORT" in os.environ:
        raw_smtp_port = os.environ["SMTP_PORT"].strip()
        if not raw_smtp_port:
            raise RuntimeError("SMTP_PORT must be a valid port between 1 and 65535.")
        try:
            smtp_port = int(raw_smtp_port)
        except ValueError as exc:
            raise RuntimeError("SMTP_PORT must be a valid port between 1 and 65535.") from exc
        if smtp_port < 1 or smtp_port > 65535:
            raise RuntimeError("SMTP_PORT must be a valid port between 1 and 65535.")
    else:
        smtp_port = 587

    raw_hops = os.environ.get("TRUSTED_PROXY_HOPS", "0").strip() if "TRUSTED_PROXY_HOPS" in os.environ else "0"
    try:
        trusted_proxy_hops = int(raw_hops)
    except ValueError as exc:
        raise RuntimeError("TRUSTED_PROXY_HOPS must be an integer between 0 and 5.") from exc
    redis_url = "" if is_testing else os.environ.get("REDIS_URL", "").strip()

    raw_frontend_origins = (
        os.environ.get("FRONTEND_ORIGIN", "").strip()
        or os.environ.get("FRONTEND_ORIGINS", "").strip()
    )
    frontend_origins = _parse_origins(raw_frontend_origins, allow_dev_default=not is_prod)
    raw_frontend_app_url = os.environ.get("FRONTEND_APP_URL", "").strip()
    frontend_app_url = raw_frontend_app_url or ("" if is_prod else "http://localhost:8443")

    return {
        "ENV_NAME": env_name,
        "DEBUG": is_dev,
        "TESTING": is_testing,
        "APP_TIMEZONE": app_timezone,
        "REDIS_URL": redis_url,
        "TRUSTED_PROXY_HOPS": trusted_proxy_hops,
        "SECRET_KEY": os.environ.get("SECRET_KEY", "dev-secret-key-change-me"),
        "JWT_SECRET_KEY": os.environ.get("JWT_SECRET_KEY", "dev-jwt-secret-change-me"),
        "JWT_ALGORITHM": "HS256",
        "JWT_ACCESS_EXPIRES_SECONDS": int(os.environ.get("JWT_ACCESS_EXPIRES_SECONDS", 900)),
        "REFRESH_TOKEN_EXPIRES_DAYS": int(os.environ.get("REFRESH_TOKEN_EXPIRES_DAYS", 14)),
        "PASSWORD_MIN_LENGTH": int(os.environ.get("PASSWORD_MIN_LENGTH", 10)),
        "ARGON2_TIME_COST": int(os.environ.get("ARGON2_TIME_COST", 3)),
        "ARGON2_MEMORY_COST": int(os.environ.get("ARGON2_MEMORY_COST", 65536)),
        "ARGON2_PARALLELISM": int(os.environ.get("ARGON2_PARALLELISM", 4)),
        "EMAIL_VERIFICATION_EXPIRES_HOURS": int(os.environ.get("EMAIL_VERIFICATION_EXPIRES_HOURS", 24)),
        "EMAIL_VERIFICATION_OTP_EXPIRES_MINUTES": int(os.environ.get("EMAIL_VERIFICATION_OTP_EXPIRES_MINUTES", 5)),
        "EMAIL_VERIFICATION_MAX_ATTEMPTS": int(os.environ.get("EMAIL_VERIFICATION_MAX_ATTEMPTS", 5)),
        "EMAIL_VERIFICATION_VERIFY_MAX_PER_15M": int(os.environ.get("EMAIL_VERIFICATION_VERIFY_MAX_PER_15M", 20)),
        "STAFF_INVITATION_EXPIRES_HOURS": int(os.environ.get("STAFF_INVITATION_EXPIRES_HOURS", 72)),
        "STAFF_INVITE_RESEND_COOLDOWN_SECONDS": int(os.environ.get("STAFF_INVITE_RESEND_COOLDOWN_SECONDS", 60)),
        "STAFF_INVITE_CREATE_MAX_PER_ACTOR_HOUR": int(os.environ.get("STAFF_INVITE_CREATE_MAX_PER_ACTOR_HOUR", 20)),
        "STAFF_INVITE_CREATE_MAX_PER_SHOP_HOUR": int(os.environ.get("STAFF_INVITE_CREATE_MAX_PER_SHOP_HOUR", 50)),
        "STAFF_INVITE_RESEND_MAX_PER_ACTOR_HOUR": int(os.environ.get("STAFF_INVITE_RESEND_MAX_PER_ACTOR_HOUR", 20)),
        "STAFF_INVITE_RESEND_MAX_PER_SHOP_HOUR": int(os.environ.get("STAFF_INVITE_RESEND_MAX_PER_SHOP_HOUR", 50)),
        "RESEND_VERIFICATION_COOLDOWN_SECONDS": int(os.environ.get("RESEND_VERIFICATION_COOLDOWN_SECONDS", 60)),
        "RESEND_VERIFICATION_MAX_PER_HOUR": int(os.environ.get("RESEND_VERIFICATION_MAX_PER_HOUR", 5)),
        "PRE_AUTH_EXPIRES_MINUTES": int(os.environ.get("PRE_AUTH_EXPIRES_MINUTES", 5)),
        "SESSION_HANDOFF_EXPIRES_MINUTES": int(os.environ.get("SESSION_HANDOFF_EXPIRES_MINUTES", 5)),
        "LOGIN_MAX_ATTEMPTS_PER_15M": int(os.environ.get("LOGIN_MAX_ATTEMPTS_PER_15M", 10)),
        "AUTH_COOKIE_SAMESITE": cookie_samesite,
        "AUTH_COOKIE_SECURE": cookie_secure,
        "SMTP_HOST": smtp_host,
        "SMTP_PORT": smtp_port,
        "SMTP_USER": smtp_user,
        "SMTP_USERNAME": smtp_user,
        "SMTP_PASSWORD": os.environ.get("SMTP_PASSWORD", ""),
        "SMTP_USE_TLS": smtp_use_tls,
        "EMAIL_FROM": os.environ.get("EMAIL_FROM", "autopartspro26@gmail.com").strip(),
        "FRONTEND_APP_URL": frontend_app_url,
        "MAX_CONTENT_LENGTH": 65536,
        "DATABASE_CONFIGURED": db_configured,
        "SQLALCHEMY_DATABASE_URI": db_uri,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "FRONTEND_ORIGINS": frontend_origins,
    }
