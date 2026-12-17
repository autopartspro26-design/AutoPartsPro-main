from flask import Blueprint, jsonify, request

from app.services.payments_service import (
    PaymentConflictError,
    PaymentNotFoundError,
    PaymentValidationError,
    list_customer_payments,
    record_customer_payment,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

payments_bp = Blueprint("payments", __name__, url_prefix="/api")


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
        raise PaymentValidationError(f"Query parameter '{name}' must be an integer.") from exc


@payments_bp.get("/customers/<int:customer_id>/payments")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def get_customer_payments(customer_id: int):
    auth = get_current_auth()
    try:
        result = list_customer_payments(
            shop_id=auth.shop_id,
            customer_id=customer_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
        )
        return jsonify(result), 200
    except PaymentValidationError as exc:
        return _json_error(400, str(exc))
    except PaymentNotFoundError as exc:
        return _json_error(404, str(exc))


@payments_bp.post("/customers/<int:customer_id>/payments")
@require_auth
@require_roles("Shop Owner", "Admin", "Billing Staff")
def post_customer_payment(customer_id: int):
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    auth = get_current_auth()
    header_idem = request.headers.get("Idempotency-Key")
    try:
        result = record_customer_payment(
            shop_id=auth.shop_id,
            customer_id=customer_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
            idempotency_key=header_idem,
        )
        return jsonify(result), 201
    except PaymentValidationError as exc:
        return _json_error(400, str(exc))
    except PaymentNotFoundError as exc:
        return _json_error(404, str(exc))
    except PaymentConflictError as exc:
        return _json_error(409, str(exc))
