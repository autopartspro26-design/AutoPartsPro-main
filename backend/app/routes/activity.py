from flask import Blueprint, jsonify, request

from app.services.activity_service import (
    ActivityNotFoundError,
    ActivityValidationError,
    get_activity_log,
    list_activity_logs,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

activity_bp = Blueprint("activity", __name__, url_prefix="/api/activity-logs")


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


def _parse_int_query(name: str, default: int | None) -> int | None:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ActivityValidationError(f"Query parameter '{name}' must be an integer.") from exc


@activity_bp.get("")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_activity_logs():
    auth = get_current_auth()
    try:
        result = list_activity_logs(
            shop_id=auth.shop_id,
            page=_parse_int_query("page", 1),
            per_page=_parse_int_query("per_page", 20),
            event_type=request.args.get("event_type", ""),
            entity_type=request.args.get("entity_type", ""),
            actor_user_id=_parse_int_query("actor_user_id", None),
            actor_role=request.args.get("actor_role", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            q=request.args.get("q", ""),
        )
        return jsonify(result), 200
    except ActivityValidationError as exc:
        return _json_error(400, str(exc))


@activity_bp.get("/<int:log_id>")
@require_auth
@require_roles("Shop Owner", "Admin")
def get_activity_log_detail(log_id: int):
    auth = get_current_auth()
    try:
        return jsonify({"activity": get_activity_log(shop_id=auth.shop_id, log_id=log_id)}), 200
    except ActivityNotFoundError as exc:
        return _json_error(404, str(exc))
