from flask import Blueprint, jsonify, request

from app.services.dashboard_service import DashboardValidationError, get_dashboard_summary
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


@dashboard_bp.get("")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def get_dashboard():
    auth = get_current_auth()
    try:
        summary = get_dashboard_summary(
            shop_id=auth.shop_id,
            period=request.args.get("period", "today"),
        )
        return jsonify(summary), 200
    except DashboardValidationError as exc:
        return _json_error(400, str(exc))
