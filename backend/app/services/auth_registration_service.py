from datetime import timedelta
import hashlib
import hmac
import re
import secrets
from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.extensions import db
from app.models import AuditLog, AuthActionToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services.email_service import send_verification_email
from app.services.password_service import PasswordPolicyError, hash_password
from app.services.rate_limiter import get_rate_limiter
from app.services.token_service import generate_refresh_token, hash_opaque_token

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_VERIFY_PURPOSE = "email_verify"
MYSQL_DEADLOCK_ERRNO = 1213
OTP_REGEX = re.compile(r"^\d{6}$")


def generate_email_otp() -> str:
    """Generate a cryptographically secure 6-digit numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_email_otp(*, user_id: int, nonce: str, otp: str) -> str:
    """Compute keyed HMAC-SHA256 digest bound to user_id, per-OTP nonce, and 6-digit OTP."""
    secret_key = str(current_app.config.get("SECRET_KEY", "")).encode("utf-8")
    payload = f"{user_id}:{nonce}:{otp}".encode("utf-8")
    return hmac.new(secret_key, payload, hashlib.sha256).hexdigest()


def create_email_otp_for_user(*, user_id: int, now=None) -> tuple[str, AuthActionToken]:
    """Create a 5-minute single-use 6-digit OTP AuthActionToken for user_id."""
    ts = now or utc_now()
    otp_minutes = int(current_app.config.get("EMAIL_VERIFICATION_OTP_EXPIRES_MINUTES", 5))
    raw_otp = generate_email_otp()
    nonce = secrets.token_hex(16)
    otp_hash = hash_email_otp(user_id=user_id, nonce=nonce, otp=raw_otp)
    action_token = AuthActionToken(
        user_id=user_id,
        purpose=EMAIL_VERIFY_PURPOSE,
        token_hash=otp_hash,
        otp_nonce=nonce,
        failed_attempts=0,
        expires_at=ts + timedelta(minutes=otp_minutes),
    )
    return raw_otp, action_token


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


class RegistrationValidationError(ValueError):
    """Raised when registration or verification input fails validation."""


class VerificationTokenError(ValueError):
    """Raised when an email verification token is invalid, expired, or unusable."""


class RateLimitExceededError(RuntimeError):
    """Raised when abuse protection / rate limiting is triggered."""


def normalize_email(raw_email: str) -> str:
    if not isinstance(raw_email, str):
        raise RegistrationValidationError("Valid email is required.")
    email = raw_email.strip().lower()
    if len(email) < 5 or len(email) > 150 or not EMAIL_REGEX.match(email):
        raise RegistrationValidationError("Valid email address is required.")
    return email


def register_shop_owner(
    *,
    shop_name: str,
    full_name: str,
    email: str,
    password: str,
) -> dict:
    """Atomically register a new shop, owner user, ShopStaff membership, and email token."""
    if not isinstance(shop_name, str) or not isinstance(full_name, str):
        raise RegistrationValidationError("Shop name and full name must be strings.")

    clean_shop = shop_name.strip()
    clean_name = full_name.strip()
    if len(clean_shop) < 2 or len(clean_shop) > 150:
        raise RegistrationValidationError("Shop name must be between 2 and 150 characters.")
    if len(clean_name) < 2 or len(clean_name) > 120:
        raise RegistrationValidationError("Full name must be between 2 and 120 characters.")

    clean_email = normalize_email(email)

    min_len = int(current_app.config.get("PASSWORD_MIN_LENGTH", 10))
    time_cost = int(current_app.config.get("ARGON2_TIME_COST", 3))
    memory_cost = int(current_app.config.get("ARGON2_MEMORY_COST", 65536))
    parallelism = int(current_app.config.get("ARGON2_PARALLELISM", 4))
    try:
        pw_hash = hash_password(
            password,
            min_length=min_len,
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
        )
    except PasswordPolicyError as exc:
        raise RegistrationValidationError(str(exc)) from exc

    generic_response = {
        "status": "pending_verification",
        "message": "If the provided details are eligible, a verification email has been sent.",
    }

    existing = db.session.execute(
        select(User.id).where(User.email == clean_email)
    ).scalar_one_or_none()
    if existing is not None:
        current_app.logger.info(
            "Registration email delivery not attempted for %s (account already exists)",
            clean_email,
        )
        return generic_response

    try:
        user = User(
            full_name=clean_name,
            email=clean_email,
            password_hash=pw_hash,
            is_active=True,
            is_verified=False,
            token_version=1,
        )
        db.session.add(user)
        db.session.flush()

        shop = Shop(
            name=clean_shop,
            is_active=True,
            owner_user_id=user.id,
        )
        db.session.add(shop)
        db.session.flush()

        staff = ShopStaff(
            shop_id=shop.id,
            user_id=user.id,
            display_name=clean_name,
            role="Shop Owner",
            is_active=True,
        )
        db.session.add(staff)

        audit = AuditLog(
            shop_id=shop.id,
            event_type="shop_registered",
            entity_type="shop",
            entity_id=shop.id,
            entity_label=shop.name,
            summary="New shop and owner registered pending email verification",
            user_id=user.id,
            actor_role="Shop Owner",
        )
        db.session.add(audit)

        raw_otp, action_token = create_email_otp_for_user(user_id=user.id)
        db.session.add(action_token)
        committed_shop_name = shop.name
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return generic_response
    except Exception:
        db.session.rollback()
        raise

    # Send verification email after committing so DB locks are never held during SMTP I/O.
    send_verification_email(
        to_email=clean_email,
        raw_token=raw_otp,
        shop_name=committed_shop_name,
    )

    return generic_response


def verify_email_otp(*, email: object, otp: object, client_ip: str = "unknown") -> dict:
    """Verify a 6-digit email OTP atomically with User -> AuthActionToken locking and 5-attempt lockout."""
    clean_email = normalize_email(email)
    if not isinstance(otp, str) or not OTP_REGEX.fullmatch(otp.strip()):
        raise VerificationTokenError("Enter a valid 6-digit verification code.")
    clean_otp = otp.strip()

    limiter = get_rate_limiter()
    max_verify = int(current_app.config.get("EMAIL_VERIFICATION_VERIFY_MAX_PER_15M", 20))
    ip_key = f"verify_otp:ip:{client_ip or 'unknown'}"
    email_key = f"verify_otp:email:{hash_opaque_token(clean_email)}"
    if not limiter.allow(ip_key, limit=max_verify * 2, window_seconds=900):
        raise RateLimitExceededError("Too many verification attempts. Please try again later.")
    if not limiter.allow(email_key, limit=max_verify, window_seconds=900):
        raise RateLimitExceededError("Too many verification attempts. Please try again later.")

    max_attempts = int(current_app.config.get("EMAIL_VERIFICATION_MAX_ATTEMPTS", 5))

    for attempt in range(3):
        now = utc_now()
        try:
            # 1. Lock User FIRST
            user = db.session.execute(
                select(User).where(User.email == clean_email).with_for_update()
            ).scalar_one_or_none()

            if user is None or not user.is_active or user.is_verified:
                db.session.rollback()
                raise VerificationTokenError("Invalid or expired verification code.")

            # 2. Lock latest unused email_verify OTP SECOND
            token_row = db.session.execute(
                select(AuthActionToken)
                .where(
                    AuthActionToken.user_id == user.id,
                    AuthActionToken.purpose == EMAIL_VERIFY_PURPOSE,
                    AuthActionToken.used_at.is_(None),
                )
                .order_by(AuthActionToken.created_at.desc(), AuthActionToken.id.desc())
                .with_for_update()
            ).scalars().first()

            if token_row is None or not token_row.otp_nonce:
                db.session.rollback()
                raise VerificationTokenError("Invalid or expired verification code.")

            if token_row.expires_at <= now:
                token_row.used_at = now
                db.session.commit()
                raise VerificationTokenError("Verification code has expired. Please request a new code.")

            if token_row.failed_attempts >= max_attempts:
                token_row.used_at = now
                db.session.commit()
                raise VerificationTokenError("Maximum verification attempts exceeded. Please request a new code.")

            expected_hash = hash_email_otp(user_id=user.id, nonce=token_row.otp_nonce, otp=clean_otp)
            if not hmac.compare_digest(token_row.token_hash, expected_hash):
                token_row.failed_attempts += 1
                locked_out = token_row.failed_attempts >= max_attempts
                if locked_out:
                    token_row.used_at = now
                db.session.commit()
                if locked_out:
                    raise VerificationTokenError("Maximum verification attempts exceeded. Please request a new code.")
                raise VerificationTokenError("Invalid verification code.")

            memberships = (
                db.session.execute(
                    select(ShopStaff, Shop)
                    .join(Shop, Shop.id == ShopStaff.shop_id)
                    .where(
                        ShopStaff.user_id == user.id,
                        ShopStaff.is_active.is_(True),
                        Shop.is_active.is_(True),
                    )
                    .order_by(ShopStaff.id.asc())
                )
                .all()
            )

            if not memberships:
                db.session.rollback()
                raise VerificationTokenError("Invalid or expired verification code.")

            staff, shop = memberships[0]
            token_row.used_at = now
            user.is_verified = True
            user.verified_at = now

            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="email_verified",
                    entity_type="user",
                    entity_id=user.id,
                    entity_label=user.full_name,
                    summary="User email verified via OTP",
                    user_id=user.id,
                    actor_role=staff.role,
                )
            )

            from app.services.auth_login_service import issue_pre_auth_for_verified_user

            pre_auth = issue_pre_auth_for_verified_user(user=user, memberships=memberships, now=now)
            db.session.commit()
            return {
                "status": "verified",
                "message": "Email verified successfully.",
                **pre_auth,
            }
        except VerificationTokenError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise VerificationTokenError("Invalid or expired verification code.")


def resend_verification_email(*, email: str, client_ip: str) -> dict:
    """Resend verification email with User -> AuthActionToken locking and post-commit delivery."""
    clean_email = normalize_email(email)
    limiter = get_rate_limiter()
    max_per_hour = int(current_app.config.get("RESEND_VERIFICATION_MAX_PER_HOUR", 5))
    cooldown_seconds = int(current_app.config.get("RESEND_VERIFICATION_COOLDOWN_SECONDS", 60))

    ip_key = f"resend:ip:{client_ip or 'unknown'}"
    email_key = f"resend:email:{hash_opaque_token(clean_email)}"
    if not limiter.allow(ip_key, limit=max_per_hour * 3, window_seconds=3600):
        raise RateLimitExceededError("Too many requests. Please try again later.")
    if not limiter.allow(email_key, limit=max_per_hour, window_seconds=3600):
        raise RateLimitExceededError("Too many requests. Please try again later.")

    generic_response = {
        "status": "ok",
        "message": "If an unverified account exists for this email, a verification link has been sent.",
    }

    expires_hours = int(current_app.config.get("EMAIL_VERIFICATION_EXPIRES_HOURS", 24))
    raw_token_to_send: str | None = None
    shop_name_to_send: str | None = None

    for attempt in range(3):
        now = utc_now()
        try:
            # 1. Lock User FIRST before reading latest token or checking cooldown
            user = db.session.execute(
                select(User).where(User.email == clean_email).with_for_update()
            ).scalar_one_or_none()

            if user is None or not user.is_active or user.is_verified:
                db.session.rollback()
                current_app.logger.info(
                    "Resend verification email delivery not attempted for %s (not found, inactive, or already verified)",
                    clean_email,
                )
                return generic_response

            membership = db.session.execute(
                select(ShopStaff, Shop)
                .join(Shop, Shop.id == ShopStaff.shop_id)
                .where(
                    ShopStaff.user_id == user.id,
                    ShopStaff.is_active.is_(True),
                    Shop.is_active.is_(True),
                )
            ).first()
            if membership is None:
                db.session.rollback()
                return generic_response
            _staff, shop = membership

            # 2. Lock AuthActionToken rows SECOND while holding User lock
            tokens = db.session.execute(
                select(AuthActionToken)
                .where(
                    AuthActionToken.user_id == user.id,
                    AuthActionToken.purpose == EMAIL_VERIFY_PURPOSE,
                )
                .order_by(AuthActionToken.created_at.desc(), AuthActionToken.id.desc())
                .with_for_update()
            ).scalars().all()

            latest_token = tokens[0] if tokens else None
            if latest_token is not None and (now - latest_token.created_at).total_seconds() < cooldown_seconds:
                db.session.rollback()
                current_app.logger.info(
                    "Resend verification email delivery not attempted for %s (cooldown active)",
                    clean_email,
                )
                return generic_response

            for old in tokens:
                if old.used_at is None:
                    old.used_at = now

            raw_otp, action_token = create_email_otp_for_user(user_id=user.id, now=now)
            db.session.add(action_token)
            db.session.commit()
            raw_token_to_send = raw_otp
            shop_name_to_send = shop.name
            break
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    # Send email after releasing DB locks so SMTP latency never holds row locks or duplicates on retry
    if raw_token_to_send is not None and shop_name_to_send is not None:
        send_verification_email(
            to_email=clean_email,
            raw_token=raw_token_to_send,
            shop_name=shop_name_to_send,
        )

    return generic_response
