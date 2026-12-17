from flask import Blueprint, jsonify, request

from app.services.purchases_service import (
    PurchaseConflictError,
    PurchaseNotFoundError,
    PurchaseValidationError,
    create_purchase,
    get_purchase,
    list_purchases,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

purchases_bp = Blueprint("purchases", __name__, url_prefix="/api/purchases")


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


def _require_json_object() -> dict | None:
    if not request.is_json:
        return None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None
    return payload


def _parse_int_query(name: str, default: int | None) -> int | None:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise PurchaseValidationError(f"Query parameter '{name}' must be an integer.") from exc


@purchases_bp.get("")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_purchases():
    auth = get_current_auth()
    try:
        result = list_purchases(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            supplier_id=_parse_int_query("supplier_id", None),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            q=request.args.get("q", ""),
        )
        return jsonify(result), 200
    except PurchaseValidationError as exc:
        return _json_error(400, str(exc))


@purchases_bp.get("/<int:purchase_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_purchase_detail(purchase_id: int):
    auth = get_current_auth()
    try:
        return jsonify({"purchase": get_purchase(shop_id=auth.shop_id, purchase_id=purchase_id)}), 200
    except PurchaseNotFoundError as exc:
        return _json_error(404, str(exc))


@purchases_bp.post("")
@require_auth
@require_roles("Shop Owner", "Admin")
def post_purchase():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        created = create_purchase(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"purchase": created}), 201
    except PurchaseValidationError as exc:
        return _json_error(400, str(exc))
    except PurchaseNotFoundError as exc:
        return _json_error(404, str(exc))
    except PurchaseConflictError as exc:
        return _json_error(409, str(exc))
