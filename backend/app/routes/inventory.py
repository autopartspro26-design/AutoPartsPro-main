from flask import Blueprint, jsonify, request

from app.services.inventory_service import (
    InventoryConflictError,
    InventoryNotFoundError,
    InventoryValidationError,
    adjust_inventory_stock,
    get_product_stock_history,
    list_inventory,
    list_stock_movements,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

inventory_bp = Blueprint("inventory", __name__, url_prefix="/api")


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
        raise InventoryValidationError(f"Query parameter '{name}' must be an integer.") from exc


def _parse_include_inactive() -> bool:
    raw = request.args.get("include_inactive")
    if raw is None or raw == "":
        return False
    norm = raw.strip().lower()
    if norm in {"1", "true", "yes"}:
        return True
    if norm in {"0", "false", "no"}:
        return False
    raise InventoryValidationError("Query parameter 'include_inactive' must be a boolean.")


@inventory_bp.get("/inventory")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def get_inventory():
    auth = get_current_auth()
    try:
        result = list_inventory(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            q=request.args.get("q", ""),
            category=request.args.get("category", ""),
            stock_status=request.args.get("stock_status", ""),
            include_inactive=_parse_include_inactive(),
            include_cost=(auth.role != "Billing Staff"),
        )
        return jsonify(result), 200
    except InventoryValidationError as exc:
        return _json_error(400, str(exc))


@inventory_bp.get("/stock-movements")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def get_stock_movements():
    auth = get_current_auth()
    try:
        result = list_stock_movements(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            product_id=_parse_int_query("product_id", None),
            movement_kind=request.args.get("movement_kind", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            q=request.args.get("q", ""),
        )
        return jsonify(result), 200
    except InventoryValidationError as exc:
        return _json_error(400, str(exc))


@inventory_bp.get("/products/<int:product_id>/stock-history")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def get_product_history(product_id: int):
    auth = get_current_auth()
    try:
        result = get_product_stock_history(
            shop_id=auth.shop_id,
            product_id=product_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            movement_kind=request.args.get("movement_kind", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            include_cost=(auth.role != "Billing Staff"),
        )
        return jsonify(result), 200
    except InventoryValidationError as exc:
        return _json_error(400, str(exc))
    except InventoryNotFoundError as exc:
        return _json_error(404, str(exc))


@inventory_bp.post("/inventory/adjustments")
@require_auth
@require_roles("Shop Owner", "Admin")
def post_inventory_adjustment():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        result = adjust_inventory_stock(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify(result), 201
    except InventoryValidationError as exc:
        return _json_error(400, str(exc))
    except InventoryNotFoundError as exc:
        return _json_error(404, str(exc))
    except InventoryConflictError as exc:
        return _json_error(409, str(exc))
