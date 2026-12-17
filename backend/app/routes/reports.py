from flask import Blueprint, Response, jsonify, request

from app.services.reports_service import (
    ReportPermissionError,
    ReportValidationError,
    export_report_csv,
    get_period_report,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

reports_bp = Blueprint("reports", __name__, url_prefix="/api/reports")


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


@reports_bp.get("/period")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def get_period_report_route():
    auth = get_current_auth()
    try:
        page = request.args.get("page", default=1, type=int)
        per_page = request.args.get("per_page", default=50, type=int)
        if page is None or per_page is None:
            raise ReportValidationError("Query parameters 'page' and 'per_page' must be valid integers.")
        result = get_period_report(
            shop_id=auth.shop_id,
            scope=request.args.get("scope", "six_month"),
            key=request.args.get("key", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
            page=page,
            per_page=per_page,
        )
        return jsonify(result), 200
    except ReportValidationError as exc:
        return _json_error(400, str(exc))


@reports_bp.get("/export")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def export_report_csv_route():
    auth = get_current_auth()
    try:
        csv_bytes, filename = export_report_csv(
            shop_id=auth.shop_id,
            actor_role=auth.role,
            export_type=request.args.get("type", ""),
            scope=request.args.get("scope", "six_month"),
            key=request.args.get("key", ""),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
        )
        return Response(
            csv_bytes,
            status=200,
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )
    except ReportPermissionError as exc:
        return _json_error(403, str(exc))
    except ReportValidationError as exc:
        return _json_error(400, str(exc))
