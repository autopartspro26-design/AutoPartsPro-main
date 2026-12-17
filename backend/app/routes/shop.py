from flask import Blueprint, jsonify, request

from app.services.shop_service import (
    ShopNotFoundError,
    ShopPermissionError,
    ShopValidationError,
    get_shop_profile,
    update_shop_profile,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

shop_bp = Blueprint("shop", __name__, url_prefix="/api/shop")


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


def _require_json_object() -> dict | None:
    if not request.is_json:
        return None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None
    return payload


@shop_bp.get("")
@require_auth
def get_shop():
    auth = get_current_auth()
    try:
        return jsonify({"shop": get_shop_profile(shop_id=auth.shop_id)}), 200
    except ShopNotFoundError as exc:
        return _json_error(404, str(exc))


@shop_bp.patch("")
@require_auth
@require_roles("Shop Owner", "Admin")
def patch_shop():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        updated = update_shop_profile(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"shop": updated}), 200
    except ShopPermissionError as exc:
        return _json_error(403, str(exc))
    except ShopValidationError as exc:
        return _json_error(400, str(exc))
    except ShopNotFoundError as exc:
        return _json_error(404, str(exc))
