from flask import Blueprint, jsonify, request

from app.services.returns_service import (
    ReturnConflictError,
    ReturnNotFoundError,
    ReturnValidationError,
    create_invoice_return,
    list_invoice_returns,
    list_returns,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

returns_bp = Blueprint("returns", __name__, url_prefix="/api")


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
        raise ReturnValidationError(f"Query parameter '{name}' must be an integer.") from exc


@returns_bp.get("/returns")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def get_returns():
    auth = get_current_auth()
    try:
        result = list_returns(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            invoice_id=_parse_int_query("invoice_id", None),
            return_type=request.args.get("return_type", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            q=request.args.get("q", ""),
        )
        return jsonify(result), 200
    except ReturnValidationError as exc:
        return _json_error(400, str(exc))


@returns_bp.get("/invoices/<int:invoice_id>/returns")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def get_invoice_returns(invoice_id: int):
    auth = get_current_auth()
    try:
        return jsonify(list_invoice_returns(shop_id=auth.shop_id, invoice_id=invoice_id)), 200
    except ReturnNotFoundError as exc:
        return _json_error(404, str(exc))


@returns_bp.post("/invoices/<int:invoice_id>/returns")
@require_auth
@require_roles("Shop Owner", "Admin")
def post_invoice_return(invoice_id: int):
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        result = create_invoice_return(
            shop_id=auth.shop_id,
            invoice_id=invoice_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify(result), 201
    except ReturnValidationError as exc:
        return _json_error(400, str(exc))
    except ReturnNotFoundError as exc:
        return _json_error(404, str(exc))
    except ReturnConflictError as exc:
        return _json_error(409, str(exc))
