from datetime import timedelta
import hashlib
import hmac
import secrets
from urllib.parse import urlsplit
from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.extensions import db
from app.models import AuditLog, AuthActionToken, RefreshToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services.auth_registration_service import MYSQL_DEADLOCK_ERRNO
from app.services.jwt_service import create_access_token
from app.services.token_service import (
    generate_family_id,
    generate_refresh_token,
    hash_opaque_token,
)

SESSION_HANDOFF_PURPOSE = "session_handoff"


class SessionHandoffError(ValueError):
    """Raised when a session_handoff credential cannot establish a session."""


class RefreshAuthError(ValueError):
    """Raised when refresh-token rotation fails authentication or validation."""


class RefreshReuseDetectedError(RefreshAuthError):
    """Raised when a rotated or revoked refresh token is reused and its family is revoked."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def generate_csrf_token(*, family_id: str, refresh_token_id: int, secret_key: str) -> str:
    """Create an HMAC-SHA256 CSRF token bound to a refresh-token family and record ID."""
    if not isinstance(family_id, str) or not family_id.strip():
        raise ValueError("family_id is required.")
    if isinstance(refresh_token_id, bool) or not isinstance(refresh_token_id, int) or refresh_token_id <= 0:
        raise ValueError("refresh_token_id must be a positive integer.")
    if not isinstance(secret_key, str) or not secret_key:
        raise ValueError("secret_key is required.")
    nonce = secrets.token_urlsafe(24)
    msg = f"{family_id}:{refresh_token_id}:{nonce}".encode("utf-8")
    signature = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{nonce}.{signature}"


def verify_csrf_token(*, token: str, family_id: str, refresh_token_id: int, secret_key: str) -> bool:
    """Constant-time verification of an HMAC-signed, token-bound CSRF token."""
    if not isinstance(token, str) or "." not in token:
        return False
    if not isinstance(family_id, str) or not family_id.strip():
        return False
    if isinstance(refresh_token_id, bool) or not isinstance(refresh_token_id, int) or refresh_token_id <= 0:
        return False
    if not isinstance(secret_key, str) or not secret_key:
        return False
    parts = token.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return False
    nonce, signature = parts
    msg = f"{family_id}:{refresh_token_id}:{nonce}".encode("utf-8")
    expected = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature.lower(), expected)


def _extract_exact_origin(raw_url: str, *, allow_path: bool) -> str | None:
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return None
    try:
        parsed = urlsplit(cleaned)
        port = parsed.port
    except ValueError:
        return None

    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        return None
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        return None
    if not allow_path and (parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        return None

    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if port is not None:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def validate_request_origin(
    *,
    origin: str | None,
    referer: str | None,
    allowed_origins: list[str] | tuple[str, ...],
) -> bool:
    """Validate exact Origin (or Referer fallback when Origin is absent) against allowlist."""
    normalized_allowed: set[str] = set()
    for candidate in allowed_origins or ():
        extracted = _extract_exact_origin(candidate, allow_path=False)
        if extracted is not None:
            normalized_allowed.add(extracted)

    if not normalized_allowed:
        return False

    if origin is not None:
        extracted_origin = _extract_exact_origin(origin, allow_path=False)
        return extracted_origin is not None and extracted_origin in normalized_allowed

    if referer is not None:
        extracted_referer = _extract_exact_origin(referer, allow_path=True)
        return extracted_referer is not None and extracted_referer in normalized_allowed

    return False


def create_session_from_handoff(
    *,
    raw_handoff_token: str,
    user_agent: str | None = None,
    client_ip: str | None = None,
) -> tuple[dict, str, int]:
    """Consume a single-use session_handoff token and issue an access JWT + refresh token.

    Lock order: User -> AuthActionToken -> ShopStaff -> Shop.
    Returns (json_payload, raw_refresh_token, refresh_max_age_seconds).
    """
    if not isinstance(raw_handoff_token, str) or not raw_handoff_token.strip():
        raise SessionHandoffError("Invalid or expired session handoff token.")

    token_hash = hash_opaque_token(raw_handoff_token.strip())
    refresh_days = int(current_app.config.get("REFRESH_TOKEN_EXPIRES_DAYS", 14))
    jwt_ttl = int(current_app.config.get("JWT_ACCESS_EXPIRES_SECONDS", 900))
    secret_key = str(current_app.config.get("SECRET_KEY", ""))

    clean_ua = (user_agent or "").strip()[:255] or None
    clean_ip = (client_ip or "").strip()[:45] or None

    for attempt in range(3):
        now = utc_now()
        try:
            lookup = db.session.execute(
                select(AuthActionToken.user_id, AuthActionToken.shop_id).where(
                    AuthActionToken.token_hash == token_hash
                )
            ).one_or_none()

            if lookup is None or lookup.shop_id is None:
                db.session.rollback()
                raise SessionHandoffError("Invalid or expired session handoff token.")

            target_user_id = lookup.user_id
            target_shop_id = lookup.shop_id

            user = db.session.execute(
                select(User).where(User.id == target_user_id).with_for_update()
            ).scalar_one_or_none()

            if user is None or not user.is_active or not user.is_verified:
                db.session.rollback()
                raise SessionHandoffError("Invalid or expired session handoff token.")

            token_row = db.session.execute(
                select(AuthActionToken)
                .where(AuthActionToken.token_hash == token_hash)
                .with_for_update()
            ).scalar_one_or_none()

            if (
                token_row is None
                or token_row.user_id != user.id
                or token_row.shop_id != target_shop_id
                or token_row.purpose != SESSION_HANDOFF_PURPOSE
                or token_row.used_at is not None
                or token_row.expires_at <= now
            ):
                db.session.rollback()
                raise SessionHandoffError("Invalid or expired session handoff token.")

            staff = db.session.execute(
                select(ShopStaff)
                .where(ShopStaff.shop_id == target_shop_id, ShopStaff.user_id == user.id)
                .with_for_update()
            ).scalar_one_or_none()

            if staff is None or not staff.is_active:
                db.session.rollback()
                raise SessionHandoffError("Unauthorized or inactive shop membership.")

            shop = db.session.execute(
                select(Shop).where(Shop.id == target_shop_id).with_for_update()
            ).scalar_one_or_none()

            if shop is None or not shop.is_active:
                db.session.rollback()
                raise SessionHandoffError("Unauthorized or inactive shop.")

            token_row.used_at = now
            raw_refresh, refresh_hash = generate_refresh_token()
            family_id = generate_family_id()

            refresh_row = RefreshToken(
                user_id=user.id,
                shop_id=shop.id,
                token_hash=refresh_hash,
                family_id=family_id,
                expires_at=now + timedelta(days=refresh_days),
                user_agent=clean_ua,
                ip_address=clean_ip,
            )
            db.session.add(refresh_row)
            db.session.flush()

            csrf_token = generate_csrf_token(
                family_id=family_id,
                refresh_token_id=refresh_row.id,
                secret_key=secret_key,
            )

            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="session_created",
                    entity_type="user",
                    entity_id=user.id,
                    entity_label=user.full_name,
                    summary="Authenticated session created",
                    user_id=user.id,
                    actor_role=staff.role,
                )
            )

            access_token = create_access_token(
                user_id=user.id,
                shop_id=shop.id,
                token_version=user.token_version,
                expires_in_seconds=jwt_ttl,
            )

            db.session.commit()

            payload = {
                "access_token": access_token,
                "expires_in_seconds": jwt_ttl,
                "csrf_token": csrf_token,
                "user": {
                    "id": user.id,
                    "full_name": user.full_name,
                    "email": user.email,
                },
                "shop": {
                    "id": shop.id,
                    "name": shop.name,
                },
                "role": staff.role,
            }
            return payload, raw_refresh, refresh_days * 86400
        except SessionHandoffError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise SessionHandoffError("Invalid or expired session handoff token.")


def rotate_refresh_session(
    *,
    raw_refresh_token: str | None,
    csrf_cookie: str | None,
    csrf_header: str | None,
    user_agent: str | None = None,
    client_ip: str | None = None,
) -> tuple[dict, str, int]:
    """Rotate a refresh token atomically with token-family reuse detection.

    Lock order: User -> ShopStaff -> Shop -> RefreshToken (family_id ORDER BY id ASC).
    Returns (json_payload, new_raw_refresh_token, refresh_max_age_seconds).
    """
    generic_msg = "Invalid or expired session."

    if (
        not isinstance(raw_refresh_token, str)
        or not raw_refresh_token.strip()
        or not isinstance(csrf_cookie, str)
        or not csrf_cookie.strip()
        or not isinstance(csrf_header, str)
        or not csrf_header.strip()
    ):
        raise RefreshAuthError(generic_msg)

    if not hmac.compare_digest(csrf_cookie.strip(), csrf_header.strip()):
        raise RefreshAuthError(generic_msg)

    token_hash = hash_opaque_token(raw_refresh_token.strip())
    refresh_days = int(current_app.config.get("REFRESH_TOKEN_EXPIRES_DAYS", 14))
    jwt_ttl = int(current_app.config.get("JWT_ACCESS_EXPIRES_SECONDS", 900))
    secret_key = str(current_app.config.get("SECRET_KEY", ""))

    clean_ua = (user_agent or "").strip()[:255] or None
    clean_ip = (client_ip or "").strip()[:45] or None

    for attempt in range(3):
        now = utc_now()
        try:
            lookup = db.session.execute(
                select(
                    RefreshToken.user_id,
                    RefreshToken.shop_id,
                    RefreshToken.family_id,
                ).where(RefreshToken.token_hash == token_hash)
            ).one_or_none()

            if lookup is None:
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            target_user_id = lookup.user_id
            target_shop_id = lookup.shop_id
            target_family_id = lookup.family_id

            user = db.session.execute(
                select(User).where(User.id == target_user_id).with_for_update()
            ).scalar_one_or_none()

            staff = db.session.execute(
                select(ShopStaff)
                .where(ShopStaff.shop_id == target_shop_id, ShopStaff.user_id == target_user_id)
                .with_for_update()
            ).scalar_one_or_none()

            shop = db.session.execute(
                select(Shop).where(Shop.id == target_shop_id).with_for_update()
            ).scalar_one_or_none()

            family_rows = db.session.execute(
                select(RefreshToken)
                .where(RefreshToken.family_id == target_family_id)
                .order_by(RefreshToken.id.asc())
                .with_for_update()
            ).scalars().all()

            token_row = next((row for row in family_rows if row.token_hash == token_hash), None)
            if token_row is None:
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            if not verify_csrf_token(
                token=csrf_header.strip(),
                family_id=target_family_id,
                refresh_token_id=token_row.id,
                secret_key=secret_key,
            ):
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            if token_row.replaced_by_id is not None or token_row.revoked_at is not None:
                for row in family_rows:
                    if row.revoked_at is None:
                        row.revoked_at = now
                db.session.add(
                    AuditLog(
                        shop_id=target_shop_id,
                        event_type="refresh_token_reuse_detected",
                        entity_type="refresh_token",
                        entity_id=token_row.id,
                        entity_label=user.full_name if user else f"user:{target_user_id}",
                        summary="Refresh token reuse detected; token family revoked",
                        user_id=target_user_id,
                        actor_role=staff.role if staff else "Unknown",
                    )
                )
                db.session.commit()
                raise RefreshReuseDetectedError(generic_msg)

            if (
                token_row.expires_at <= now
                or user is None
                or not user.is_active
                or not user.is_verified
                or staff is None
                or not staff.is_active
                or shop is None
                or not shop.is_active
            ):
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            new_raw, new_hash = generate_refresh_token()
            replacement = RefreshToken(
                user_id=user.id,
                shop_id=shop.id,
                token_hash=new_hash,
                family_id=target_family_id,
                expires_at=now + timedelta(days=refresh_days),
                user_agent=clean_ua,
                ip_address=clean_ip,
            )
            db.session.add(replacement)
            db.session.flush()

            token_row.replaced_by_id = replacement.id
            token_row.revoked_at = now

            new_csrf = generate_csrf_token(
                family_id=target_family_id,
                refresh_token_id=replacement.id,
                secret_key=secret_key,
            )
            access_token = create_access_token(
                user_id=user.id,
                shop_id=shop.id,
                token_version=user.token_version,
                expires_in_seconds=jwt_ttl,
            )

            db.session.commit()

            payload = {
                "access_token": access_token,
                "expires_in_seconds": jwt_ttl,
                "csrf_token": new_csrf,
                "user": {
                    "id": user.id,
                    "full_name": user.full_name,
                    "email": user.email,
                },
                "shop": {
                    "id": shop.id,
                    "name": shop.name,
                },
                "role": staff.role,
            }
            return payload, new_raw, refresh_days * 86400
        except RefreshAuthError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise RefreshAuthError(generic_msg)


def logout_current_session(
    *,
    raw_refresh_token: str | None,
    csrf_cookie: str | None,
    csrf_header: str | None,
) -> dict:
    """Revoke only the current refresh-token family and record an atomic logout AuditLog.

    Lock order: User -> ShopStaff -> Shop -> RefreshToken (family_id ORDER BY id ASC).
    """
    generic_msg = "Invalid or expired session."

    if (
        not isinstance(raw_refresh_token, str)
        or not raw_refresh_token.strip()
        or not isinstance(csrf_cookie, str)
        or not csrf_cookie.strip()
        or not isinstance(csrf_header, str)
        or not csrf_header.strip()
    ):
        raise RefreshAuthError(generic_msg)

    if not hmac.compare_digest(csrf_cookie.strip(), csrf_header.strip()):
        raise RefreshAuthError(generic_msg)

    token_hash = hash_opaque_token(raw_refresh_token.strip())
    secret_key = str(current_app.config.get("SECRET_KEY", ""))

    for attempt in range(3):
        now = utc_now()
        try:
            lookup = db.session.execute(
                select(
                    RefreshToken.user_id,
                    RefreshToken.shop_id,
                    RefreshToken.family_id,
                ).where(RefreshToken.token_hash == token_hash)
            ).one_or_none()

            if lookup is None:
                db.session.rollback()
                return {"status": "logged_out"}

            target_user_id = lookup.user_id
            target_shop_id = lookup.shop_id
            target_family_id = lookup.family_id

            user = db.session.execute(
                select(User).where(User.id == target_user_id).with_for_update()
            ).scalar_one_or_none()

            staff = db.session.execute(
                select(ShopStaff)
                .where(ShopStaff.shop_id == target_shop_id, ShopStaff.user_id == target_user_id)
                .with_for_update()
            ).scalar_one_or_none()

            _shop = db.session.execute(
                select(Shop).where(Shop.id == target_shop_id).with_for_update()
            ).scalar_one_or_none()

            family_rows = db.session.execute(
                select(RefreshToken)
                .where(RefreshToken.family_id == target_family_id)
                .order_by(RefreshToken.id.asc())
                .with_for_update()
            ).scalars().all()

            token_row = next((row for row in family_rows if row.token_hash == token_hash), None)
            if token_row is None:
                db.session.rollback()
                return {"status": "logged_out"}

            if not verify_csrf_token(
                token=csrf_header.strip(),
                family_id=target_family_id,
                refresh_token_id=token_row.id,
                secret_key=secret_key,
            ):
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            revoked_count = 0
            for row in family_rows:
                if row.revoked_at is None:
                    row.revoked_at = now
                    revoked_count += 1

            db.session.add(
                AuditLog(
                    shop_id=target_shop_id,
                    event_type="logout",
                    entity_type="refresh_token",
                    entity_id=token_row.id,
                    entity_label=user.full_name if user else f"user:{target_user_id}",
                    summary="User logged out of current session",
                    details_json={
                        "family_id": target_family_id,
                        "revoked_token_count": revoked_count,
                    },
                    user_id=target_user_id,
                    actor_role=staff.role if staff else "Unknown",
                )
            )
            db.session.commit()
            return {"status": "logged_out"}
        except RefreshAuthError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise RefreshAuthError(generic_msg)


def logout_all_sessions(
    *,
    raw_refresh_token: str | None,
    csrf_cookie: str | None,
    csrf_header: str | None,
) -> dict:
    """Revoke all refresh tokens for the authenticated user across all shops and bump token_version.

    Lock order: User -> ShopStaff (shop_id, id ASC) -> Shop (id ASC) -> RefreshToken (id ASC).
    """
    generic_msg = "Invalid or expired session."

    if (
        not isinstance(raw_refresh_token, str)
        or not raw_refresh_token.strip()
        or not isinstance(csrf_cookie, str)
        or not csrf_cookie.strip()
        or not isinstance(csrf_header, str)
        or not csrf_header.strip()
    ):
        raise RefreshAuthError(generic_msg)

    if not hmac.compare_digest(csrf_cookie.strip(), csrf_header.strip()):
        raise RefreshAuthError(generic_msg)

    token_hash = hash_opaque_token(raw_refresh_token.strip())
    secret_key = str(current_app.config.get("SECRET_KEY", ""))

    for attempt in range(3):
        now = utc_now()
        try:
            lookup = db.session.execute(
                select(
                    RefreshToken.user_id,
                    RefreshToken.shop_id,
                    RefreshToken.family_id,
                ).where(RefreshToken.token_hash == token_hash)
            ).one_or_none()

            if lookup is None:
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            target_user_id = lookup.user_id
            target_shop_id = lookup.shop_id
            target_family_id = lookup.family_id

            user = db.session.execute(
                select(User).where(User.id == target_user_id).with_for_update()
            ).scalar_one_or_none()

            staff_rows = db.session.execute(
                select(ShopStaff)
                .where(ShopStaff.user_id == target_user_id)
                .order_by(ShopStaff.shop_id.asc(), ShopStaff.id.asc())
                .with_for_update()
            ).scalars().all()

            shop_ids = sorted({s.shop_id for s in staff_rows} | {target_shop_id})
            shop_rows = db.session.execute(
                select(Shop)
                .where(Shop.id.in_(shop_ids))
                .order_by(Shop.id.asc())
                .with_for_update()
            ).scalars().all()

            user_tokens = db.session.execute(
                select(RefreshToken)
                .where(RefreshToken.user_id == target_user_id)
                .order_by(RefreshToken.id.asc())
                .with_for_update()
            ).scalars().all()

            token_row = next((row for row in user_tokens if row.token_hash == token_hash), None)
            if token_row is None:
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            if not verify_csrf_token(
                token=csrf_header.strip(),
                family_id=target_family_id,
                refresh_token_id=token_row.id,
                secret_key=secret_key,
            ):
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            staff_by_shop = {s.shop_id: s for s in staff_rows}
            shop_by_id = {s.id: s for s in shop_rows}
            current_staff = staff_by_shop.get(target_shop_id)
            current_shop = shop_by_id.get(target_shop_id)

            if (
                token_row.replaced_by_id is not None
                or token_row.revoked_at is not None
                or token_row.expires_at <= now
                or user is None
                or not user.is_active
                or not user.is_verified
                or current_staff is None
                or not current_staff.is_active
                or current_shop is None
                or not current_shop.is_active
            ):
                db.session.rollback()
                raise RefreshAuthError(generic_msg)

            revoked_by_shop: dict[int, int] = {}
            for row in user_tokens:
                if row.revoked_at is None:
                    row.revoked_at = now
                    revoked_by_shop[row.shop_id] = revoked_by_shop.get(row.shop_id, 0) + 1

            user.token_version = int(user.token_version) + 1

            affected_active_shops = sorted(
                sid
                for sid in revoked_by_shop
                if (
                    shop_by_id.get(sid) is not None
                    and shop_by_id[sid].is_active
                    and staff_by_shop.get(sid) is not None
                    and staff_by_shop[sid].is_active
                )
            )
            audit_shop_ids = sorted(set(affected_active_shops) | {target_shop_id})
            affected_summary = sorted(revoked_by_shop.keys())
            total_revoked = sum(revoked_by_shop.values())

            for sid in audit_shop_ids:
                s_staff = staff_by_shop.get(sid)
                db.session.add(
                    AuditLog(
                        shop_id=sid,
                        event_type="logout_all",
                        entity_type="user",
                        entity_id=user.id,
                        entity_label=user.full_name,
                        summary="User logged out of all sessions",
                        details_json={
                            "initiated_from_shop_id": target_shop_id,
                            "affected_shop_ids": affected_summary,
                            "revoked_in_shop_count": revoked_by_shop.get(sid, 0),
                            "total_revoked_tokens": total_revoked,
                            "new_token_version": user.token_version,
                        },
                        user_id=user.id,
                        actor_role=s_staff.role if s_staff else current_staff.role,
                    )
                )

            db.session.commit()
            return {"status": "logged_out_all"}
        except RefreshAuthError:
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise RefreshAuthError(generic_msg)
