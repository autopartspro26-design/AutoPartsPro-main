from flask import Blueprint, jsonify, request

from app.services.invoices_service import (
    InvoiceConflictError,
    InvoiceNotFoundError,
    InvoicePermissionError,
    InvoiceValidationError,
    combined_checkout,
    create_invoice,
    get_invoice,
    list_invoices,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

invoices_bp = Blueprint("invoices", __name__, url_prefix="/api/invoices")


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
        raise InvoiceValidationError(f"Query parameter '{name}' must be an integer.") from exc


@invoices_bp.get("")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def get_invoices():
    auth = get_current_auth()
    try:
        result = list_invoices(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            customer_id=_parse_int_query("customer_id", None),
            payment_status=request.args.get("payment_status", ""),
            return_status=request.args.get("return_status", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            q=request.args.get("q", ""),
            include_cost=(auth.role != "Billing Staff"),
        )
        return jsonify(result), 200
    except InvoiceValidationError as exc:
        return _json_error(400, str(exc))


@invoices_bp.get("/<int:invoice_id>")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def get_invoice_detail(invoice_id: int):
    auth = get_current_auth()
    try:
        return (
            jsonify(
                {
                    "invoice": get_invoice(
                        shop_id=auth.shop_id,
                        invoice_id=invoice_id,
                        include_cost=(auth.role != "Billing Staff"),
                    )
                }
            ),
            200,
        )
    except InvoiceNotFoundError as exc:
        return _json_error(404, str(exc))


@invoices_bp.post("")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def post_invoice():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    try:
        created = create_invoice(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify({"invoice": created}), 201
    except InvoiceValidationError as exc:
        return _json_error(400, str(exc))
    except InvoicePermissionError as exc:
        return _json_error(403, str(exc))
    except InvoiceNotFoundError as exc:
        return _json_error(404, str(exc))
    except InvoiceConflictError as exc:
        return _json_error(409, str(exc))


@invoices_bp.post("/combined-checkout")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def post_combined_checkout():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    idem_key = request.headers.get("Idempotency-Key")
    try:
        result = combined_checkout(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
            idempotency_key=idem_key,
        )
        is_replay = bool(result.pop("idempotent_replay", False))
        return jsonify(result), (200 if is_replay else 201)
    except InvoiceValidationError as exc:
        return _json_error(400, str(exc))
    except InvoicePermissionError as exc:
        return _json_error(403, str(exc))
    except InvoiceNotFoundError as exc:
        return _json_error(404, str(exc))
    except InvoiceConflictError as exc:
        return _json_error(409, str(exc))
