from flask import Blueprint, jsonify, request

from app.services.catalogue_service import (
    ProductConflictError,
    ProductNotFoundError,
    ProductValidationError,
    create_product,
    deactivate_product,
    get_product,
    list_products,
    lookup_product_by_code,
    update_product,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

catalogue_bp = Blueprint("catalogue", __name__, url_prefix="/api/products")


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


def _require_json_object() -> dict | None:
    if not request.is_json:
        return None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None
    return payload


def _parse_int_query(name: str, default: int) -> int:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ProductValidationError(f"Query parameter '{name}' must be an integer.") from exc


@catalogue_bp.get("")
@require_auth
def get_products():
    auth = get_current_auth()
    try:
        page = _parse_int_query("page", 1)
        per_page = _parse_int_query("per_page", 20)
        include_inactive = request.args.get("include_inactive", "").strip().lower() in {"1", "true", "yes"}
        result = list_products(
            shop_id=auth.shop_id,
            page=page,
            per_page=per_page,
            q=request.args.get("q", ""),
            category=request.args.get("category", ""),
            stock_status=request.args.get("stock_status", ""),
            vehicle_make=request.args.get("vehicle_make", ""),
            vehicle_model=request.args.get("vehicle_model", ""),
            include_inactive=include_inactive,
            include_cost=(auth.role != "Billing Staff"),
        )
        return jsonify(result), 200
    except ProductValidationError as exc:
        return _json_error(400, str(exc))


@catalogue_bp.get("/lookup")
@require_auth
def lookup_product():
    auth = get_current_auth()
    try:
        product = lookup_product_by_code(
            shop_id=auth.shop_id,
            code=request.args.get("code", ""),
            include_cost=(auth.role != "Billing Staff"),
        )
        return jsonify({"product": product}), 200
    except ProductValidationError as exc:
        return _json_error(400, str(exc))
    except ProductNotFoundError as exc:
        return _json_error(404, str(exc))


@catalogue_bp.get("/<int:product_id>")
@require_auth
def get_product_detail(product_id: int):
    auth = get_current_auth()
    try:
        return jsonify({
            "product": get_product(
                shop_id=auth.shop_id,
                product_id=product_id,
                include_cost=(auth.role != "Billing Staff"),
            )
        }), 200
    except ProductNotFoundError as exc:
        return _json_error(404, str(exc))


@catalogue_bp.post("")
@require_auth
@require_roles("Shop Owner", "Admin")
def post_product():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        created = create_product(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"product": created}), 201
    except ProductValidationError as exc:
        return _json_error(400, str(exc))
    except ProductConflictError as exc:
        return _json_error(409, str(exc))


@catalogue_bp.patch("/<int:product_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def patch_product(product_id: int):
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        updated = update_product(
            shop_id=auth.shop_id,
            product_id=product_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"product": updated}), 200
    except ProductValidationError as exc:
        return _json_error(400, str(exc))
    except ProductConflictError as exc:
        return _json_error(409, str(exc))
    except ProductNotFoundError as exc:
        return _json_error(404, str(exc))


@catalogue_bp.delete("/<int:product_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def delete_product(product_id: int):
    auth = get_current_auth()
    try:
        deactivated = deactivate_product(
            shop_id=auth.shop_id,
            product_id=product_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
        )
        return jsonify({"product": deactivated}), 200
    except ProductNotFoundError as exc:
        return _json_error(404, str(exc))
