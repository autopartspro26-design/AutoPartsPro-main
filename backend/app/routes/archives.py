import json

from flask import Blueprint, Response, jsonify, request

from app.services.archives_service import (
    ArchiveConflictError,
    ArchiveNotFoundError,
    ArchiveValidationError,
    create_archive,
    get_archive,
    get_archive_backup,
    list_archives,
)
from app.utils.auth_middleware import get_current_auth, require_auth, require_roles

archives_bp = Blueprint("archives", __name__, url_prefix="/api/archives")


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


@archives_bp.get("")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def list_archives_route():
    auth = get_current_auth()
    try:
        page = request.args.get("page", default=1, type=int)
        per_page = request.args.get("per_page", default=20, type=int)
        if page is None or per_page is None:
            raise ArchiveValidationError("Query parameters 'page' and 'per_page' must be valid integers.")
        result = list_archives(
            shop_id=auth.shop_id,
            page=page,
            per_page=per_page,
            year=request.args.get("year", ""),
            q=request.args.get("q", ""),
            sort=request.args.get("sort", "newest"),
        )
        return jsonify(result), 200
    except ArchiveValidationError as exc:
        return _json_error(400, str(exc))


@archives_bp.get("/<int:archive_id>")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def get_archive_route(archive_id: int):
    auth = get_current_auth()
    try:
        return jsonify(get_archive(shop_id=auth.shop_id, archive_id=archive_id)), 200
    except ArchiveNotFoundError as exc:
        return _json_error(404, str(exc))


@archives_bp.post("")
@require_auth
@require_roles("Shop Owner", "Admin")
def create_archive_route():
    auth = get_current_auth()
    payload = request.get_json(silent=True)
    if payload is None:
        return _json_error(400, "Request body must be valid JSON.")
    try:
        result = create_archive(
            shop_id=auth.shop_id,
            actor_user_id=auth.user_id,
            actor_role=auth.role,
            payload=payload,
        )
        return jsonify(result), 201
    except ArchiveValidationError as exc:
        return _json_error(400, str(exc))
    except ArchiveNotFoundError as exc:
        return _json_error(404, str(exc))
    except ArchiveConflictError as exc:
        return _json_error(409, str(exc))


@archives_bp.get("/<int:archive_id>/backup")
@require_auth
@require_roles("Shop Owner", "Admin", "Viewer")
def download_archive_backup_route(archive_id: int):
    auth = get_current_auth()
    try:
        payload, filename = get_archive_backup(shop_id=auth.shop_id, archive_id=archive_id)
        return Response(
            json.dumps(payload, indent=2),
            status=200,
            mimetype="application/json; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )
    except ArchiveNotFoundError as exc:
        return _json_error(404, str(exc))
