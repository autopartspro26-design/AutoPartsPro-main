from datetime import timedelta
from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.extensions import db
from app.models import AuditLog, AuthActionToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services.auth_registration_service import (
    MYSQL_DEADLOCK_ERRNO,
    RateLimitExceededError,
    RegistrationValidationError,
    normalize_email,
)
from app.services.password_service import verify_password
from app.services.rate_limiter import get_rate_limiter
from app.services.token_service import generate_refresh_token, hash_opaque_token

PRE_AUTH_PURPOSE = "pre_auth"
SESSION_HANDOFF_PURPOSE = "session_handoff"

# Pre-computed Argon2id hash used only to equalize timing when email does not exist
_DUMMY_ARGON2ID_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$AlWoATtF5BFQb7JQx8P2XQ$3MsnUvaieZzIDe/0/Ee6Nxg+hi4ddWxxNPx3wPrp1E8"
)


class InvalidCredentialsError(ValueError):
    """Raised when login credentials or account eligibility fail."""


class PreAuthError(ValueError):
    """Raised when a pre-authentication challenge or shop selection is invalid."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def issue_pre_auth_for_verified_user(*, user: User, memberships: list, now) -> dict:
    """Issue a shop-selection pre_auth token for an already-locked active & verified user."""
    ttl_minutes = int(current_app.config.get("PRE_AUTH_EXPIRES_MINUTES", 5))
    outstanding = db.session.execute(
        select(AuthActionToken)
        .where(
            AuthActionToken.user_id == user.id,
            AuthActionToken.purpose == PRE_AUTH_PURPOSE,
            AuthActionToken.used_at.is_(None),
        )
        .with_for_update()
    ).scalars().all()
    for old in outstanding:
        old.used_at = now

    raw_token, token_hash = generate_refresh_token()
    db.session.add(
        AuthActionToken(
            user_id=user.id,
            shop_id=None,
            purpose=PRE_AUTH_PURPOSE,
            token_hash=token_hash,
            expires_at=now + timedelta(minutes=ttl_minutes),
        )
    )
    return {
        "pre_auth_token": raw_token,
        "expires_in_seconds": ttl_minutes * 60,
        "shops": [
            {"id": shop.id, "name": shop.name, "role": staff.role}
            for staff, shop in memberships
        ],
    }


def login_with_password(*, email: str, password: str, client_ip: str) -> dict:
    """Verify email + Argon2id password and issue a 5-minute single-use pre_auth challenge."""
    if not isinstance(email, str) or not isinstance(password, str) or not password:
        raise InvalidCredentialsError("Invalid email or password.")

    try:
        clean_email = normalize_email(email)
    except RegistrationValidationError as exc:
        raise InvalidCredentialsError("Invalid email or password.") from exc

    limiter = get_rate_limiter()
    max_attempts = int(current_app.config.get("LOGIN_MAX_ATTEMPTS_PER_15M", 10))
    ip_key = f"login:ip:{client_ip or 'unknown'}"
    acct_key = f"login:acct:{hash_opaque_token(clean_email)}"

    if not limiter.allow(ip_key, limit=max_attempts * 3, window_seconds=900):
        raise RateLimitExceededError("Too many login attempts. Please try again later.")
    if not limiter.allow(acct_key, limit=max_attempts, window_seconds=900):
        raise RateLimitExceededError("Too many login attempts. Please try again later.")

    user_lookup = db.session.execute(
        select(User).where(User.email == clean_email)
    ).scalar_one_or_none()

    if user_lookup is None or not user_lookup.password_hash:
        verify_password(password, _DUMMY_ARGON2ID_HASH)
        raise InvalidCredentialsError("Invalid email or password.")

    if not verify_password(password, user_lookup.password_hash):
        raise InvalidCredentialsError("Invalid email or password.")

    if not user_lookup.is_active or not user_lookup.is_verified:
        raise InvalidCredentialsError("Invalid email or password.")

    ttl_minutes = int(current_app.config.get("PRE_AUTH_EXPIRES_MINUTES", 5))

    for attempt in range(3):
        now = utc_now()
        try:
            user = db.session.execute(
                select(User).where(User.id == user_lookup.id).with_for_update()
            ).scalar_one_or_none()

            if user is None or not user.is_active or not user.is_verified:
                db.session.rollback()
                raise InvalidCredentialsError("Invalid email or password.")

            memberships = db.session.execute(
                select(ShopStaff, Shop)
                .join(Shop, Shop.id == ShopStaff.shop_id)
                .where(
                    ShopStaff.user_id == user.id,
                    ShopStaff.is_active.is_(True),
                    Shop.is_active.is_(True),
                )
                .order_by(ShopStaff.id.asc())
            ).all()

            if not memberships:
                db.session.rollback()
                raise InvalidCredentialsError("Invalid email or password.")

            pre_auth = issue_pre_auth_for_verified_user(user=user, memberships=memberships, now=now)
            db.session.commit()

            return {
                "status": "pre_auth_required",
                **pre_auth,
            }
        except InvalidCredentialsError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise InvalidCredentialsError("Invalid email or password.")


def select_shop_for_login(*, raw_pre_auth_token: str, shop_id: int) -> dict:
    """Consume pre_auth token and issue a shop-bound session_handoff token.

    Lock order: User -> AuthActionToken -> ShopStaff -> Shop.
    """
    if not isinstance(raw_pre_auth_token, str) or not raw_pre_auth_token.strip():
        raise PreAuthError("Invalid or expired pre-authentication token.")
    if isinstance(shop_id, bool) or not isinstance(shop_id, int) or shop_id <= 0:
        raise PreAuthError("Valid shop_id is required.")

    token_hash = hash_opaque_token(raw_pre_auth_token.strip())
    handoff_minutes = int(current_app.config.get("SESSION_HANDOFF_EXPIRES_MINUTES", 5))

    for attempt in range(3):
        now = utc_now()
        try:
            # 1. Non-locking lookup to identify user_id
            target_user_id = db.session.execute(
                select(AuthActionToken.user_id).where(AuthActionToken.token_hash == token_hash)
            ).scalar_one_or_none()

            if target_user_id is None:
                db.session.rollback()
                raise PreAuthError("Invalid or expired pre-authentication token.")

            # 2. Lock User FIRST
            user = db.session.execute(
                select(User).where(User.id == target_user_id).with_for_update()
            ).scalar_one_or_none()

            if user is None or not user.is_active or not user.is_verified:
                db.session.rollback()
                raise PreAuthError("Invalid or expired pre-authentication token.")

            # 3. Lock AuthActionToken SECOND
            token_row = db.session.execute(
                select(AuthActionToken)
                .where(AuthActionToken.token_hash == token_hash)
                .with_for_update()
            ).scalar_one_or_none()

            if (
                token_row is None
                or token_row.user_id != user.id
                or token_row.purpose != PRE_AUTH_PURPOSE
                or token_row.used_at is not None
                or token_row.expires_at <= now
            ):
                db.session.rollback()
                raise PreAuthError("Invalid or expired pre-authentication token.")

            # 4. Lock ShopStaff THIRD
            staff = db.session.execute(
                select(ShopStaff)
                .where(ShopStaff.shop_id == shop_id, ShopStaff.user_id == user.id)
                .with_for_update()
            ).scalar_one_or_none()

            if staff is None or not staff.is_active:
                db.session.rollback()
                raise PreAuthError("Unauthorized or inactive shop membership.")

            # 5. Lock Shop FOURTH
            shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()

            if shop is None or not shop.is_active:
                db.session.rollback()
                raise PreAuthError("Unauthorized or inactive shop.")

            # Consume pre_auth token atomically & issue shop-bound session_handoff token
            token_row.used_at = now
            raw_handoff, handoff_hash = generate_refresh_token()
            db.session.add(
                AuthActionToken(
                    user_id=user.id,
                    shop_id=shop.id,
                    purpose=SESSION_HANDOFF_PURPOSE,
                    token_hash=handoff_hash,
                    expires_at=now + timedelta(minutes=handoff_minutes),
                )
            )
            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="shop_selected",
                    entity_type="user",
                    entity_id=user.id,
                    entity_label=user.full_name,
                    summary="Shop selected for login session handoff",
                    user_id=user.id,
                    actor_role=staff.role,
                )
            )
            db.session.commit()

            return {
                "status": "handoff_ready",
                "handoff_token": raw_handoff,
                "expires_in_seconds": handoff_minutes * 60,
                "shop": {
                    "id": shop.id,
                    "name": shop.name,
                    "role": staff.role,
                },
            }
        except PreAuthError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise PreAuthError("Invalid or expired pre-authentication token.")
