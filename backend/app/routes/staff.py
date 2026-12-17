from flask import Blueprint, jsonify, request

from app.services.auth_registration_service import RateLimitExceededError
from app.services.email_service import EmailDeliveryError
from app.services.staff_service import (
    StaffConflictError,
    StaffNotFoundError,
    StaffPermissionError,
    StaffValidationError,
    accept_staff_invitation,
    create_staff_invitation,
    get_shop_staff_member,
    list_shop_staff,
    resend_staff_invitation,
    revoke_staff_invitation,
    update_staff_role,
    update_staff_status,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

staff_bp = Blueprint("staff", __name__, url_prefix="/api/staff")

FORBIDDEN_STAFF_FIELDS = {"shop_id", "user_id", "actor_id", "owner_user_id"}


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


def _require_json_object() -> dict | None:
    if not request.is_json:
        return None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None
    return payload


@staff_bp.get("")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_staff_list():
    auth = get_current_auth()
    return jsonify(list_shop_staff(shop_id=auth.shop_id)), 200


@staff_bp.get("/<int:staff_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_staff_detail(staff_id: int):
    auth = get_current_auth()
    try:
        return jsonify({"staff": get_shop_staff_member(shop_id=auth.shop_id, staff_id=staff_id)}), 200
    except StaffNotFoundError as exc:
        return _json_error(404, str(exc))


@staff_bp.post("/invitations")
@require_auth
@require_roles("Shop Owner", "Admin")
def post_staff_invitation():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")
    if any(f in payload for f in FORBIDDEN_STAFF_FIELDS):
        return _json_error(400, "Unexpected privileged fields in invitation request.")

    auth = get_current_auth()
    try:
        inv = create_staff_invitation(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"invitation": inv}), 201
    except StaffValidationError as exc:
        return _json_error(400, str(exc))
    except StaffPermissionError as exc:
        return _json_error(403, str(exc))
    except StaffNotFoundError as exc:
        return _json_error(404, str(exc))
    except StaffConflictError as exc:
        return _json_error(409, str(exc))
    except RateLimitExceededError as exc:
        return _json_error(429, str(exc))
    except EmailDeliveryError:
        return _json_error(503, "Unable to send invitation email at this time.")


@staff_bp.post("/invitations/accept")
def post_accept_invitation():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")
    if any(f in payload for f in FORBIDDEN_STAFF_FIELDS | {"role", "is_verified", "is_active"}):
        return _json_error(400, "Unexpected privileged fields in invitation acceptance request.")

    try:
        result = accept_staff_invitation(
            raw_token=payload.get("token"),
            email=payload.get("email"),
            full_name=payload.get("full_name"),
            password=payload.get("password"),
            client_ip=request.remote_addr or "unknown",
        )
        return jsonify(result), 200
    except StaffValidationError as exc:
        return _json_error(400, str(exc))
    except StaffConflictError as exc:
        return _json_error(409, str(exc))
    except RateLimitExceededError as exc:
        return _json_error(429, str(exc))
    except EmailDeliveryError:
        return _json_error(503, "Unable to send verification email at this time.")


@staff_bp.post("/invitations/<int:invitation_id>/resend")
@require_auth
@require_roles("Shop Owner", "Admin")
def post_resend_invitation(invitation_id: int):
    auth = get_current_auth()
    try:
        inv = resend_staff_invitation(
            shop_id=auth.shop_id,
            invitation_id=invitation_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
        )
        return jsonify({"invitation": inv}), 200
    except StaffPermissionError as exc:
        return _json_error(403, str(exc))
    except StaffNotFoundError as exc:
        return _json_error(404, str(exc))
    except StaffConflictError as exc:
        return _json_error(409, str(exc))
    except RateLimitExceededError as exc:
        return _json_error(429, str(exc))
    except EmailDeliveryError:
        return _json_error(503, "Unable to send invitation email at this time.")


@staff_bp.delete("/invitations/<int:invitation_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def delete_invitation(invitation_id: int):
    auth = get_current_auth()
    try:
        inv = revoke_staff_invitation(
            shop_id=auth.shop_id,
            invitation_id=invitation_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
        )
        return jsonify({"invitation": inv}), 200
    except StaffPermissionError as exc:
        return _json_error(403, str(exc))
    except StaffNotFoundError as exc:
        return _json_error(404, str(exc))
    except StaffConflictError as exc:
        return _json_error(409, str(exc))


@staff_bp.patch("/<int:staff_id>/role")
@require_auth
@require_roles("Shop Owner", "Admin")
def patch_staff_role(staff_id: int):
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")
    if any(f in payload for f in FORBIDDEN_STAFF_FIELDS):
        return _json_error(400, "Unexpected privileged fields in role update request.")

    auth = get_current_auth()
    try:
        updated = update_staff_role(
            shop_id=auth.shop_id,
            staff_id=staff_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            new_role=payload.get("role"),
        )
        return jsonify({"staff": updated}), 200
    except StaffValidationError as exc:
        return _json_error(400, str(exc))
    except StaffPermissionError as exc:
        return _json_error(403, str(exc))
    except StaffNotFoundError as exc:
        return _json_error(404, str(exc))


@staff_bp.patch("/<int:staff_id>/status")
@require_auth
@require_roles("Shop Owner", "Admin")
def patch_staff_status(staff_id: int):
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")
    if any(f in payload for f in FORBIDDEN_STAFF_FIELDS):
        return _json_error(400, "Unexpected privileged fields in status update request.")

    auth = get_current_auth()
    try:
        updated = update_staff_status(
            shop_id=auth.shop_id,
            staff_id=staff_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            is_active=payload.get("is_active"),
        )
        return jsonify({"staff": updated}), 200
    except StaffValidationError as exc:
        return _json_error(400, str(exc))
    except StaffPermissionError as exc:
        return _json_error(403, str(exc))
    except StaffNotFoundError as exc:
        return _json_error(404, str(exc))
    except StaffConflictError as exc:
        return _json_error(409, str(exc))
