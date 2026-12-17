from datetime import timedelta
from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.extensions import db
from app.models import AuditLog, AuthActionToken, Shop, ShopStaff, StaffInvitation, User
from app.models.base import utc_now
from app.services.auth_registration_service import (
    EMAIL_VERIFY_PURPOSE,
    MYSQL_DEADLOCK_ERRNO,
    RateLimitExceededError,
    RegistrationValidationError,
    create_email_otp_for_user,
    normalize_email,
)
from app.services.email_service import send_staff_invitation_email, send_verification_email
from app.services.password_service import PasswordPolicyError, hash_password
from app.services.rate_limiter import get_rate_limiter
from app.services.token_service import generate_refresh_token, hash_opaque_token

INVITABLE_ROLES = {"Admin", "Billing Staff", "Viewer"}
ADMIN_MANAGEABLE_ROLES = {"Billing Staff", "Viewer"}


class StaffValidationError(ValueError):
    """Raised when staff management or invitation input is invalid."""


class StaffPermissionError(PermissionError):
    """Raised when an actor attempts a staff action beyond their role authority."""


class StaffConflictError(ValueError):
    """Raised when a staff membership or invitation conflicts with existing state."""


class StaffNotFoundError(LookupError):
    """Raised when a staff member or invitation does not exist in the authenticated shop."""


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ())
    return bool(args and args[0] == MYSQL_DEADLOCK_ERRNO)


def _invitation_status(inv: StaffInvitation, now=None) -> str:
    ref = now or utc_now()
    if inv.accepted_at is not None:
        return "accepted"
    if inv.revoked_at is not None:
        return "revoked"
    if inv.expires_at <= ref:
        return "expired"
    return "pending"


def serialize_staff(staff: ShopStaff, user: User | None = None) -> dict:
    return {
        "id": staff.id,
        "shop_id": staff.shop_id,
        "user_id": staff.user_id,
        "display_name": staff.display_name,
        "email": user.email if user else None,
        "role": staff.role,
        "is_active": staff.is_active,
        "created_at": staff.created_at.isoformat() if staff.created_at else None,
        "updated_at": staff.updated_at.isoformat() if staff.updated_at else None,
    }


def serialize_invitation(inv: StaffInvitation) -> dict:
    return {
        "id": inv.id,
        "shop_id": inv.shop_id,
        "invited_email": inv.invited_email,
        "invited_name": inv.invited_name,
        "role": inv.role,
        "status": _invitation_status(inv),
        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
        "last_sent_at": inv.last_sent_at.isoformat() if inv.last_sent_at else None,
        "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
        "revoked_at": inv.revoked_at.isoformat() if inv.revoked_at else None,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
    }


def list_shop_staff(*, shop_id: int) -> dict:
    """List all staff memberships and invitations for the authenticated shop."""
    staff_rows = db.session.execute(
        select(ShopStaff, User)
        .outerjoin(User, User.id == ShopStaff.user_id)
        .where(ShopStaff.shop_id == shop_id)
        .order_by(ShopStaff.id.asc())
    ).all()

    inv_rows = (
        db.session.execute(
            select(StaffInvitation)
            .where(StaffInvitation.shop_id == shop_id)
            .order_by(StaffInvitation.id.desc())
        )
        .scalars()
        .all()
    )

    return {
        "staff": [serialize_staff(s, u) for s, u in staff_rows],
        "invitations": [serialize_invitation(inv) for inv in inv_rows],
    }


def get_shop_staff_member(*, shop_id: int, staff_id: int) -> dict:
    """Retrieve a single shop-scoped staff membership."""
    row = db.session.execute(
        select(ShopStaff, User)
        .outerjoin(User, User.id == ShopStaff.user_id)
        .where(ShopStaff.id == staff_id, ShopStaff.shop_id == shop_id)
    ).one_or_none()
    if row is None:
        raise StaffNotFoundError("Staff member not found.")
    staff, user = row
    return serialize_staff(staff, user)


def _assert_can_manage_target_role(*, actor_role: str, target_role: str) -> None:
    if target_role == "Shop Owner":
        raise StaffPermissionError("Shop Owner memberships cannot be modified or invited.")
    if target_role not in INVITABLE_ROLES:
        raise StaffValidationError("Invalid staff role.")
    if actor_role == "Shop Owner":
        return
    if actor_role == "Admin":
        if target_role not in ADMIN_MANAGEABLE_ROLES:
            raise StaffPermissionError("Admins can only manage Billing Staff and Viewer roles.")
        return
    raise StaffPermissionError("Insufficient permissions for staff management.")


def _enforce_staff_invite_rate_limit(
    *,
    action: str,
    shop_id: int,
    actor_user_id: int,
    actor_limit: int,
    shop_limit: int,
) -> None:
    """Enforce single-process per-actor then per-shop rate limits (Redis needed for multi-worker)."""
    limiter = get_rate_limiter()
    actor_key = f"staff_invite:{action}:actor:{shop_id}:{actor_user_id}"
    shop_key = f"staff_invite:{action}:shop:{shop_id}"
    if not limiter.allow(actor_key, limit=actor_limit, window_seconds=3600):
        raise RateLimitExceededError("Too many invitation requests for this user. Please try again later.")
    if not limiter.allow(shop_key, limit=shop_limit, window_seconds=3600):
        raise RateLimitExceededError("Too many invitation requests for this shop. Please try again later.")


def _compensate_created_invitation(*, shop_id: int, invitation_id: int, token_hash: str, actor_user_id: int, actor_role: str) -> None:
    """Safely revoke a newly created invitation if initial SMTP delivery fails, without touching newer/accepted rows."""
    for attempt in range(3):
        try:
            inv = db.session.execute(
                select(StaffInvitation)
                .where(
                    StaffInvitation.id == invitation_id,
                    StaffInvitation.shop_id == shop_id,
                    StaffInvitation.token_hash == token_hash,
                    StaffInvitation.accepted_at.is_(None),
                    StaffInvitation.revoked_at.is_(None),
                )
                .with_for_update()
            ).scalar_one_or_none()
            if inv is None:
                db.session.rollback()
                return
            inv.revoked_at = utc_now()
            inv.last_sent_at = None
            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="staff_invitation_delivery_failed",
                    entity_type="staff_invitation",
                    entity_id=inv.id,
                    entity_label=inv.invited_email,
                    summary=f"Initial email delivery failed for {inv.invited_email}",
                    details_json={"invited_email": inv.invited_email, "role": inv.role},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            return
        except Exception:
            db.session.rollback()
            return


def _compensate_resent_invitation(
    *,
    shop_id: int,
    invitation_id: int,
    new_token_hash: str,
    prev_token_hash: str,
    prev_expires_at,
    prev_last_sent_at,
    actor_user_id: int,
    actor_role: str,
) -> None:
    """Restore previous working invitation token if resend SMTP delivery fails."""
    for attempt in range(3):
        try:
            inv = db.session.execute(
                select(StaffInvitation)
                .where(
                    StaffInvitation.id == invitation_id,
                    StaffInvitation.shop_id == shop_id,
                    StaffInvitation.token_hash == new_token_hash,
                    StaffInvitation.accepted_at.is_(None),
                    StaffInvitation.revoked_at.is_(None),
                )
                .with_for_update()
            ).scalar_one_or_none()
            if inv is None:
                db.session.rollback()
                return
            inv.token_hash = prev_token_hash
            inv.expires_at = prev_expires_at
            inv.last_sent_at = prev_last_sent_at
            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="staff_invitation_delivery_failed",
                    entity_type="staff_invitation",
                    entity_id=inv.id,
                    entity_label=inv.invited_email,
                    summary=f"Resend email delivery failed for {inv.invited_email}",
                    details_json={"invited_email": inv.invited_email, "role": inv.role},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            return
        except Exception:
            db.session.rollback()
            return


def create_staff_invitation(
    *,
    shop_id: int,
    actor_user_id: int,
    actor_role: str,
    payload: dict,
) -> dict:
    """Create a single-use staff invitation in a short transaction, then send email outside DB locks."""
    if not isinstance(payload, dict):
        raise StaffValidationError("Request body must be a valid JSON object.")

    try:
        clean_email = normalize_email(payload.get("email"))
    except RegistrationValidationError as exc:
        raise StaffValidationError(str(exc)) from exc

    raw_name = payload.get("name", "")
    if not isinstance(raw_name, str) or len(raw_name.strip()) < 2 or len(raw_name.strip()) > 120:
        raise StaffValidationError("Invited staff name must be between 2 and 120 characters.")
    clean_name = raw_name.strip()

    role = payload.get("role")
    if not isinstance(role, str) or role not in (INVITABLE_ROLES | {"Shop Owner"}):
        raise StaffValidationError("Valid staff role is required.")
    _assert_can_manage_target_role(actor_role=actor_role, target_role=role)

    _enforce_staff_invite_rate_limit(
        action="create",
        shop_id=shop_id,
        actor_user_id=actor_user_id,
        actor_limit=int(current_app.config.get("STAFF_INVITE_CREATE_MAX_PER_ACTOR_HOUR", 20)),
        shop_limit=int(current_app.config.get("STAFF_INVITE_CREATE_MAX_PER_SHOP_HOUR", 50)),
    )

    ttl_hours = int(current_app.config.get("STAFF_INVITATION_EXPIRES_HOURS", 72))
    committed_inv_id = None
    committed_shop_name = None
    raw_token = None
    token_hash = None
    serialized = None

    for attempt in range(3):
        now = utc_now()
        try:
            shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()
            if shop is None or not shop.is_active:
                db.session.rollback()
                raise StaffNotFoundError("Shop not found.")

            active_member = db.session.execute(
                select(ShopStaff.id)
                .join(User, User.id == ShopStaff.user_id)
                .where(
                    ShopStaff.shop_id == shop_id,
                    ShopStaff.is_active.is_(True),
                    User.email == clean_email,
                )
            ).scalar_one_or_none()
            if active_member is not None:
                db.session.rollback()
                raise StaffConflictError("An active staff member with this email already belongs to this shop.")

            prior_pending = (
                db.session.execute(
                    select(StaffInvitation)
                    .where(
                        StaffInvitation.shop_id == shop_id,
                        StaffInvitation.invited_email == clean_email,
                        StaffInvitation.accepted_at.is_(None),
                        StaffInvitation.revoked_at.is_(None),
                    )
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            for old_inv in prior_pending:
                old_inv.revoked_at = now

            raw_token, token_hash = generate_refresh_token()
            invitation = StaffInvitation(
                shop_id=shop.id,
                invited_email=clean_email,
                invited_name=clean_name,
                role=role,
                token_hash=token_hash,
                invited_by_user_id=actor_user_id,
                expires_at=now + timedelta(hours=ttl_hours),
                last_sent_at=now,
            )
            db.session.add(invitation)
            db.session.flush()

            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="staff_invitation_created",
                    entity_type="staff_invitation",
                    entity_id=invitation.id,
                    entity_label=clean_email,
                    summary=f"Invited {clean_email} as {role}",
                    details_json={"invited_email": clean_email, "role": role},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            committed_inv_id = invitation.id
            committed_shop_name = shop.name
            serialized = serialize_invitation(invitation)
            db.session.commit()
            break
        except (StaffValidationError, StaffPermissionError, StaffConflictError, StaffNotFoundError):
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    if serialized is None:
        raise StaffConflictError("Unable to create invitation due to concurrent update.")

    try:
        send_staff_invitation_email(
            to_email=clean_email,
            raw_token=raw_token,
            shop_name=committed_shop_name,
            role=role,
        )
    except Exception:
        _compensate_created_invitation(
            shop_id=shop_id,
            invitation_id=committed_inv_id,
            token_hash=token_hash,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        raise

    return serialized


def resend_staff_invitation(
    *,
    shop_id: int,
    invitation_id: int,
    actor_user_id: int,
    actor_role: str,
) -> dict:
    """Rotate token and resend a non-expired pending invitation outside DB row locks."""
    ttl_hours = int(current_app.config.get("STAFF_INVITATION_EXPIRES_HOURS", 72))
    cooldown_seconds = int(current_app.config.get("STAFF_INVITE_RESEND_COOLDOWN_SECONDS", 60))

    raw_token = None
    new_token_hash = None
    prev_token_hash = None
    prev_expires_at = None
    prev_last_sent_at = None
    invited_email = None
    target_role = None
    shop_name = None
    serialized = None

    for attempt in range(3):
        now = utc_now()
        try:
            shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()
            if shop is None or not shop.is_active:
                db.session.rollback()
                raise StaffNotFoundError("Shop not found.")

            invitation = db.session.execute(
                select(StaffInvitation)
                .where(StaffInvitation.id == invitation_id, StaffInvitation.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if invitation is None:
                db.session.rollback()
                raise StaffNotFoundError("Invitation not found.")

            _assert_can_manage_target_role(actor_role=actor_role, target_role=invitation.role)

            if (
                invitation.accepted_at is not None
                or invitation.revoked_at is not None
                or invitation.expires_at <= now
            ):
                db.session.rollback()
                raise StaffConflictError("Only pending, non-expired invitations can be resent.")

            if (
                invitation.last_sent_at is not None
                and (now - invitation.last_sent_at).total_seconds() < cooldown_seconds
            ):
                db.session.rollback()
                raise RateLimitExceededError("Please wait before resending this invitation.")

            _enforce_staff_invite_rate_limit(
                action="resend",
                shop_id=shop_id,
                actor_user_id=actor_user_id,
                actor_limit=int(current_app.config.get("STAFF_INVITE_RESEND_MAX_PER_ACTOR_HOUR", 20)),
                shop_limit=int(current_app.config.get("STAFF_INVITE_RESEND_MAX_PER_SHOP_HOUR", 50)),
            )

            prev_token_hash = invitation.token_hash
            prev_expires_at = invitation.expires_at
            prev_last_sent_at = invitation.last_sent_at

            raw_token, new_token_hash = generate_refresh_token()
            invitation.token_hash = new_token_hash
            invitation.expires_at = now + timedelta(hours=ttl_hours)
            invitation.last_sent_at = now

            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="staff_invitation_resent",
                    entity_type="staff_invitation",
                    entity_id=invitation.id,
                    entity_label=invitation.invited_email,
                    summary=f"Resent invitation to {invitation.invited_email}",
                    details_json={"invited_email": invitation.invited_email, "role": invitation.role},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            invited_email = invitation.invited_email
            target_role = invitation.role
            shop_name = shop.name
            serialized = serialize_invitation(invitation)
            db.session.commit()
            break
        except (StaffPermissionError, StaffConflictError, StaffNotFoundError, RateLimitExceededError):
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    if serialized is None:
        raise StaffConflictError("Unable to resend invitation due to concurrent update.")

    try:
        send_staff_invitation_email(
            to_email=invited_email,
            raw_token=raw_token,
            shop_name=shop_name,
            role=target_role,
        )
    except Exception:
        _compensate_resent_invitation(
            shop_id=shop_id,
            invitation_id=invitation_id,
            new_token_hash=new_token_hash,
            prev_token_hash=prev_token_hash,
            prev_expires_at=prev_expires_at,
            prev_last_sent_at=prev_last_sent_at,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        raise

    return serialized


def revoke_staff_invitation(
    *,
    shop_id: int,
    invitation_id: int,
    actor_user_id: int,
    actor_role: str,
) -> dict:
    """Revoke a pending staff invitation atomically."""
    for attempt in range(3):
        now = utc_now()
        try:
            _shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()

            invitation = db.session.execute(
                select(StaffInvitation)
                .where(StaffInvitation.id == invitation_id, StaffInvitation.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if invitation is None:
                db.session.rollback()
                raise StaffNotFoundError("Invitation not found.")

            _assert_can_manage_target_role(actor_role=actor_role, target_role=invitation.role)

            if invitation.accepted_at is not None:
                db.session.rollback()
                raise StaffConflictError("Accepted invitations cannot be revoked.")

            if invitation.revoked_at is None:
                invitation.revoked_at = now

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="staff_invitation_revoked",
                    entity_type="staff_invitation",
                    entity_id=invitation.id,
                    entity_label=invitation.invited_email,
                    summary=f"Revoked invitation for {invitation.invited_email}",
                    details_json={"invited_email": invitation.invited_email, "role": invitation.role},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_invitation(invitation)
        except (StaffPermissionError, StaffConflictError, StaffNotFoundError):
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise StaffConflictError("Unable to revoke invitation due to concurrent update.")


def accept_staff_invitation(
    *,
    raw_token: str | None,
    email: str | None,
    full_name: str | None = None,
    password: str | None = None,
    client_ip: str = "unknown",
) -> dict:
    """Accept a single-use staff invitation for either an existing verified user or a new user."""
    if not isinstance(raw_token, str) or not raw_token.strip():
        raise StaffValidationError("Invalid or expired invitation token.")

    try:
        clean_email = normalize_email(email)
    except RegistrationValidationError as exc:
        raise StaffValidationError("Valid email address matching the invitation is required.") from exc

    limiter = get_rate_limiter()
    ip_key = f"invite_accept:ip:{client_ip or 'unknown'}"
    if not limiter.allow(ip_key, limit=20, window_seconds=900):
        raise RateLimitExceededError("Too many invitation acceptance attempts. Please try again later.")

    token_hash = hash_opaque_token(raw_token.strip())
    min_pw_len = int(current_app.config.get("PASSWORD_MIN_LENGTH", 10))
    verify_hours = int(current_app.config.get("EMAIL_VERIFICATION_EXPIRES_HOURS", 24))

    for attempt in range(3):
        now = utc_now()
        try:
            lookup = db.session.execute(
                select(StaffInvitation.id, StaffInvitation.shop_id).where(
                    StaffInvitation.token_hash == token_hash
                )
            ).one_or_none()
            if lookup is None:
                db.session.rollback()
                raise StaffValidationError("Invalid or expired invitation token.")

            # Lock User (if exists) -> Shop -> StaffInvitation -> ShopStaff
            existing_user = db.session.execute(
                select(User).where(User.email == clean_email).with_for_update()
            ).scalar_one_or_none()

            shop = db.session.execute(
                select(Shop).where(Shop.id == lookup.shop_id).with_for_update()
            ).scalar_one_or_none()

            invitation = db.session.execute(
                select(StaffInvitation)
                .where(StaffInvitation.id == lookup.id)
                .with_for_update()
            ).scalar_one_or_none()

            if (
                invitation is None
                or shop is None
                or not shop.is_active
                or invitation.revoked_at is not None
                or invitation.accepted_at is not None
                or invitation.expires_at <= now
                or invitation.invited_email != clean_email
            ):
                db.session.rollback()
                raise StaffValidationError("Invalid or expired invitation token.")

            if existing_user is not None:
                if not existing_user.is_active or not existing_user.is_verified:
                    db.session.rollback()
                    raise StaffValidationError("Account must be active and verified before accepting this invitation.")

                existing_staff = db.session.execute(
                    select(ShopStaff)
                    .where(ShopStaff.shop_id == shop.id, ShopStaff.user_id == existing_user.id)
                    .with_for_update()
                ).scalar_one_or_none()

                if existing_staff is not None:
                    if existing_staff.is_active:
                        db.session.rollback()
                        raise StaffConflictError("Account is already an active member of this shop.")
                    existing_staff.is_active = True
                    existing_staff.role = invitation.role
                    existing_staff.display_name = existing_user.full_name
                    staff = existing_staff
                else:
                    staff = ShopStaff(
                        shop_id=shop.id,
                        user_id=existing_user.id,
                        display_name=existing_user.full_name,
                        role=invitation.role,
                        is_active=True,
                    )
                    db.session.add(staff)
                    db.session.flush()

                invitation.accepted_at = now
                invitation.accepted_by_user_id = existing_user.id

                db.session.add(
                    AuditLog(
                        shop_id=shop.id,
                        event_type="staff_invitation_accepted",
                        entity_type="shop_staff",
                        entity_id=staff.id,
                        entity_label=existing_user.email,
                        summary=f"{existing_user.email} joined as {invitation.role}",
                        details_json={"invitation_id": invitation.id, "role": invitation.role},
                        user_id=existing_user.id,
                        actor_role=invitation.role,
                    )
                )
                db.session.commit()
                return {
                    "status": "accepted",
                    "requires_email_verification": False,
                    "staff": serialize_staff(staff, existing_user),
                }

            # New user registration via invitation (must set valid password and verify email)
            clean_name = (full_name or invitation.invited_name).strip() if isinstance(full_name, str) or full_name is None else ""
            if len(clean_name) < 2 or len(clean_name) > 120:
                db.session.rollback()
                raise StaffValidationError("Full name must be between 2 and 120 characters.")

            try:
                pw_hash = hash_password(password or "", min_length=min_pw_len)
            except PasswordPolicyError as exc:
                db.session.rollback()
                raise StaffValidationError(str(exc)) from exc

            new_user = User(
                full_name=clean_name,
                email=clean_email,
                password_hash=pw_hash,
                is_active=True,
                is_verified=False,
            )
            db.session.add(new_user)
            db.session.flush()

            staff = ShopStaff(
                shop_id=shop.id,
                user_id=new_user.id,
                display_name=clean_name,
                role=invitation.role,
                is_active=True,
            )
            db.session.add(staff)
            db.session.flush()

            raw_verify, action_token = create_email_otp_for_user(user_id=new_user.id, now=now)
            db.session.add(action_token)

            invitation.accepted_at = now
            invitation.accepted_by_user_id = new_user.id

            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="staff_invitation_accepted",
                    entity_type="shop_staff",
                    entity_id=staff.id,
                    entity_label=new_user.email,
                    summary=f"{new_user.email} accepted invitation as {invitation.role}",
                    details_json={"invitation_id": invitation.id, "role": invitation.role},
                    user_id=new_user.id,
                    actor_role=invitation.role,
                )
            )
            committed_shop_id = shop.id
            committed_shop_name = shop.name
            committed_user_id = new_user.id
            committed_role = invitation.role
            committed_staff = serialize_staff(staff, new_user)
            db.session.commit()
            break
        except (StaffValidationError, StaffConflictError):
            raise
        except IntegrityError as exc:
            db.session.rollback()
            raise StaffConflictError("Staff membership already exists.") from exc
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    if committed_staff is None:
        raise StaffConflictError("Unable to accept invitation due to concurrent update.")

    try:
        send_verification_email(
            to_email=clean_email,
            raw_token=raw_verify,
            shop_name=committed_shop_name,
        )
    except Exception:
        try:
            db.session.add(
                AuditLog(
                    shop_id=committed_shop_id,
                    event_type="verification_email_delivery_failed",
                    entity_type="user",
                    entity_id=committed_user_id,
                    entity_label=clean_email,
                    summary=f"Verification email delivery failed for {clean_email}",
                    details_json={"email": clean_email},
                    user_id=committed_user_id,
                    actor_role=committed_role,
                )
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
        raise

    return {
        "status": "verification_required",
        "requires_email_verification": True,
        "staff": committed_staff,
    }


def update_staff_role(
    *,
    shop_id: int,
    staff_id: int,
    actor_user_id: int,
    actor_role: str,
    new_role: object,
) -> dict:
    """Update a permitted staff member's role within the authenticated shop."""
    if not isinstance(new_role, str) or new_role not in (INVITABLE_ROLES | {"Shop Owner"}):
        raise StaffValidationError("Valid staff role is required.")
    _assert_can_manage_target_role(actor_role=actor_role, target_role=new_role)

    for attempt in range(3):
        try:
            _shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()

            target = db.session.execute(
                select(ShopStaff)
                .where(ShopStaff.id == staff_id, ShopStaff.shop_id == shop_id)
                .with_for_update()
            ).scalar_one_or_none()
            if target is None:
                db.session.rollback()
                raise StaffNotFoundError("Staff member not found.")

            if target.user_id == actor_user_id:
                db.session.rollback()
                raise StaffPermissionError("You cannot change your own role.")

            _assert_can_manage_target_role(actor_role=actor_role, target_role=target.role)

            old_role = target.role
            target.role = new_role

            user = (
                db.session.execute(select(User).where(User.id == target.user_id)).scalar_one_or_none()
                if target.user_id
                else None
            )

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="staff_role_changed",
                    entity_type="shop_staff",
                    entity_id=target.id,
                    entity_label=target.display_name,
                    summary=f"Changed role from {old_role} to {new_role}",
                    details_json={"old_role": old_role, "new_role": new_role},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_staff(target, user)
        except (StaffValidationError, StaffPermissionError, StaffNotFoundError):
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise StaffNotFoundError("Staff member not found.")


def update_staff_status(
    *,
    shop_id: int,
    staff_id: int,
    actor_user_id: int,
    actor_role: str,
    is_active: object,
) -> dict:
    """Deactivate or reactivate a permitted staff membership atomically."""
    if not isinstance(is_active, bool):
        raise StaffValidationError("is_active must be a boolean.")

    for attempt in range(3):
        try:
            _shop = db.session.execute(
                select(Shop).where(Shop.id == shop_id).with_for_update()
            ).scalar_one_or_none()

            shop_staff_rows = (
                db.session.execute(
                    select(ShopStaff)
                    .where(ShopStaff.shop_id == shop_id)
                    .order_by(ShopStaff.id.asc())
                    .with_for_update()
                )
                .scalars()
                .all()
            )

            target = next((s for s in shop_staff_rows if s.id == staff_id), None)
            if target is None:
                db.session.rollback()
                raise StaffNotFoundError("Staff member not found.")

            if target.user_id == actor_user_id and not is_active:
                db.session.rollback()
                raise StaffPermissionError("You cannot deactivate your own membership.")

            if target.role == "Shop Owner":
                if not is_active:
                    active_owners = [s for s in shop_staff_rows if s.role == "Shop Owner" and s.is_active]
                    if len(active_owners) <= 1:
                        db.session.rollback()
                        raise StaffConflictError("Cannot deactivate the last active Shop Owner.")
                if actor_role != "Shop Owner":
                    db.session.rollback()
                    raise StaffPermissionError("Only a Shop Owner can manage Shop Owner status.")
            else:
                _assert_can_manage_target_role(actor_role=actor_role, target_role=target.role)

            target.is_active = is_active
            user = (
                db.session.execute(select(User).where(User.id == target.user_id)).scalar_one_or_none()
                if target.user_id
                else None
            )

            db.session.add(
                AuditLog(
                    shop_id=shop_id,
                    event_type="staff_reactivated" if is_active else "staff_deactivated",
                    entity_type="shop_staff",
                    entity_id=target.id,
                    entity_label=target.display_name,
                    summary="Staff membership reactivated" if is_active else "Staff membership deactivated",
                    details_json={"role": target.role, "is_active": is_active},
                    user_id=actor_user_id,
                    actor_role=actor_role,
                )
            )
            db.session.commit()
            return serialize_staff(target, user)
        except (StaffValidationError, StaffPermissionError, StaffConflictError, StaffNotFoundError):
            raise
        except OperationalError as exc:
            db.session.rollback()
            if _is_mysql_deadlock(exc) and attempt < 2:
                continue
            raise
        except Exception:
            db.session.rollback()
            raise

    raise StaffNotFoundError("Staff member not found.")
