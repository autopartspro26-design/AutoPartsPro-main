from flask import Blueprint, jsonify, request

from app.services.contacts_service import (
    ContactNotFoundError,
    ContactValidationError,
    create_customer,
    create_supplier,
    deactivate_customer,
    deactivate_supplier,
    get_customer,
    get_supplier,
    list_customers,
    list_suppliers,
    update_customer,
    update_supplier,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

contacts_bp = Blueprint("contacts", __name__, url_prefix="/api")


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
        raise ContactValidationError(f"Query parameter '{name}' must be an integer.") from exc


def _parse_include_inactive() -> bool:
    raw = request.args.get("include_inactive")
    if raw is None or raw == "":
        return False
    norm = raw.strip().lower()
    if norm in {"1", "true", "yes"}:
        return True
    if norm in {"0", "false", "no"}:
        return False
    raise ContactValidationError("Query parameter 'include_inactive' must be a boolean.")


@contacts_bp.get("/customers")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def get_customers():
    auth = get_current_auth()
    try:
        result = list_customers(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            q=request.args.get("q", ""),
            include_inactive=_parse_include_inactive(),
        )
        return jsonify(result), 200
    except ContactValidationError as exc:
        return _json_error(400, str(exc))


@contacts_bp.get("/customers/<int:customer_id>")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def get_customer_detail(customer_id: int):
    auth = get_current_auth()
    try:
        return jsonify({"customer": get_customer(shop_id=auth.shop_id, customer_id=customer_id)}), 200
    except ContactNotFoundError as exc:
        return _json_error(404, str(exc))


@contacts_bp.post("/customers")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def post_customer():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        created = create_customer(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"customer": created}), 201
    except ContactValidationError as exc:
        return _json_error(400, str(exc))


@contacts_bp.patch("/customers/<int:customer_id>")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def patch_customer(customer_id: int):
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        updated = update_customer(
            shop_id=auth.shop_id,
            customer_id=customer_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"customer": updated}), 200
    except ContactValidationError as exc:
        return _json_error(400, str(exc))
    except ContactNotFoundError as exc:
        return _json_error(404, str(exc))


@contacts_bp.delete("/customers/<int:customer_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def delete_customer(customer_id: int):
    auth = get_current_auth()
    try:
        deactivated = deactivate_customer(
            shop_id=auth.shop_id,
            customer_id=customer_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
        )
        return jsonify({"customer": deactivated}), 200
    except ContactNotFoundError as exc:
        return _json_error(404, str(exc))


@contacts_bp.get("/suppliers")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_suppliers():
    auth = get_current_auth()
    try:
        result = list_suppliers(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            q=request.args.get("q", ""),
            include_inactive=_parse_include_inactive(),
        )
        return jsonify(result), 200
    except ContactValidationError as exc:
        return _json_error(400, str(exc))


@contacts_bp.get("/suppliers/<int:supplier_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_supplier_detail(supplier_id: int):
    auth = get_current_auth()
    try:
        return jsonify({"supplier": get_supplier(shop_id=auth.shop_id, supplier_id=supplier_id)}), 200
    except ContactNotFoundError as exc:
        return _json_error(404, str(exc))


@contacts_bp.post("/suppliers")
@require_auth
@require_roles("Shop Owner", "Admin")
def post_supplier():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        created = create_supplier(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"supplier": created}), 201
    except ContactValidationError as exc:
        return _json_error(400, str(exc))


@contacts_bp.patch("/suppliers/<int:supplier_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def patch_supplier(supplier_id: int):
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        updated = update_supplier(
            shop_id=auth.shop_id,
            supplier_id=supplier_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"supplier": updated}), 200
    except ContactValidationError as exc:
        return _json_error(400, str(exc))
    except ContactNotFoundError as exc:
        return _json_error(404, str(exc))


@contacts_bp.delete("/suppliers/<int:supplier_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def delete_supplier(supplier_id: int):
    auth = get_current_auth()
    try:
        deactivated = deactivate_supplier(
            shop_id=auth.shop_id,
            supplier_id=supplier_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
        )
        return jsonify({"supplier": deactivated}), 200
    except ContactNotFoundError as exc:
        return _json_error(404, str(exc))
