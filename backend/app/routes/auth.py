from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import select

from app.extensions import db
from app.models import Shop, User
from app.utils.auth_middleware import get_current_auth, require_auth

from app.services.auth_login_service import (
    InvalidCredentialsError,
    PreAuthError,
    login_with_password,
    select_shop_for_login,
)
from app.services.auth_session_service import (
    RefreshAuthError,
    RefreshReuseDetectedError,
    SessionHandoffError,
    create_session_from_handoff,
    logout_all_sessions,
    logout_current_session,
    rotate_refresh_session,
    validate_request_origin,
)
from app.services.auth_registration_service import (
    RateLimitExceededError,
    RegistrationValidationError,
    VerificationTokenError,
    register_shop_owner,
    resend_verification_email,
    verify_email_otp,
)
from app.services.email_service import EmailDeliveryError

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

FORBIDDEN_CLIENT_FIELDS = {"shop_id", "user_id", "role", "owner_user_id", "is_verified", "is_active"}


def _json_error(code: int, message: str):
    return jsonify({"error": {"code": code, "message": message}}), code


def _require_json_object() -> dict | None:
    if not request.is_json:
        return None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None
    return payload


@auth_bp.post("/register")
def register():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    if any(field in payload for field in FORBIDDEN_CLIENT_FIELDS):
        return _json_error(400, "Unexpected privileged fields in registration request.")

    try:
        result = register_shop_owner(
            shop_name=payload.get("shop_name"),
            full_name=payload.get("full_name"),
            email=payload.get("email"),
            password=payload.get("password"),
        )
        return jsonify(result), 202
    except RegistrationValidationError as exc:
        return _json_error(400, str(exc))
    except EmailDeliveryError:
        return _json_error(503, "Unable to send verification email at this time.")


@auth_bp.post("/verify-email")
def verify_email():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    try:
        result = verify_email_otp(
            email=payload.get("email"),
            otp=payload.get("otp"),
            client_ip=request.remote_addr or "unknown",
        )
        return jsonify(result), 200
    except (VerificationTokenError, RegistrationValidationError) as exc:
        return _json_error(400, str(exc))
    except RateLimitExceededError as exc:
        return _json_error(429, str(exc))


@auth_bp.post("/resend-verification")
def resend_verification():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    try:
        result = resend_verification_email(
            email=payload.get("email"),
            client_ip=request.remote_addr or "unknown",
        )
        return jsonify(result), 200
    except RegistrationValidationError as exc:
        return _json_error(400, str(exc))
    except RateLimitExceededError as exc:
        return _json_error(429, str(exc))
    except EmailDeliveryError:
        return _json_error(503, "Unable to send verification email at this time.")


@auth_bp.post("/login")
def login():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    if any(field in payload for field in FORBIDDEN_CLIENT_FIELDS):
        return _json_error(400, "Unexpected privileged fields in login request.")

    try:
        result = login_with_password(
            email=payload.get("email"),
            password=payload.get("password"),
            client_ip=request.remote_addr or "unknown",
        )
        return jsonify(result), 200
    except InvalidCredentialsError as exc:
        return _json_error(401, str(exc))
    except RateLimitExceededError as exc:
        return _json_error(429, str(exc))


@auth_bp.post("/select-shop")
def select_shop():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    raw_shop_id = payload.get("shop_id")
    if isinstance(raw_shop_id, bool) or not isinstance(raw_shop_id, int) or raw_shop_id <= 0:
        return _json_error(400, "Valid shop_id integer is required.")

    try:
        result = select_shop_for_login(
            raw_pre_auth_token=payload.get("pre_auth_token"),
            shop_id=raw_shop_id,
        )
        return jsonify(result), 200
    except PreAuthError as exc:
        return _json_error(401, str(exc))


def _set_auth_cookies(response, *, raw_refresh: str, csrf_token: str, max_age: int) -> None:
    samesite = str(current_app.config.get("AUTH_COOKIE_SAMESITE", "Lax"))
    secure = bool(current_app.config.get("AUTH_COOKIE_SECURE", False))
    response.set_cookie(
        "refresh_token",
        raw_refresh,
        max_age=max_age,
        path="/api/auth",
        httponly=True,
        secure=secure,
        samesite=samesite,
    )
    response.set_cookie(
        "csrf_token",
        csrf_token,
        max_age=max_age,
        path="/",
        httponly=False,
        secure=secure,
        samesite=samesite,
    )


def _clear_auth_cookies(response) -> None:
    samesite = str(current_app.config.get("AUTH_COOKIE_SAMESITE", "Lax"))
    secure = bool(current_app.config.get("AUTH_COOKIE_SECURE", False))
    response.set_cookie(
        "refresh_token",
        "",
        max_age=0,
        expires=0,
        path="/api/auth",
        httponly=True,
        secure=secure,
        samesite=samesite,
    )
    response.set_cookie(
        "csrf_token",
        "",
        max_age=0,
        expires=0,
        path="/",
        httponly=False,
        secure=secure,
        samesite=samesite,
    )


@auth_bp.post("/session")
def create_session():
    payload = _require_json_object()
    if payload is None:
        return _json_error(400, "Request body must be a valid JSON object.")

    if any(field in payload for field in FORBIDDEN_CLIENT_FIELDS):
        return _json_error(400, "Unexpected privileged fields in session request.")

    try:
        result, raw_refresh, max_age = create_session_from_handoff(
            raw_handoff_token=payload.get("handoff_token"),
            user_agent=request.headers.get("User-Agent"),
            client_ip=request.remote_addr,
        )
    except SessionHandoffError as exc:
        return _json_error(401, str(exc))

    response = jsonify(result)
    _set_auth_cookies(
        response,
        raw_refresh=raw_refresh,
        csrf_token=result["csrf_token"],
        max_age=max_age,
    )
    return response, 200


@auth_bp.post("/refresh")
def refresh_session():
    if not validate_request_origin(
        origin=request.headers.get("Origin"),
        referer=request.headers.get("Referer"),
        allowed_origins=current_app.config.get("FRONTEND_ORIGINS", []),
    ):
        return _json_error(403, "Origin validation failed.")

    if request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict) and any(field in payload for field in FORBIDDEN_CLIENT_FIELDS):
            return _json_error(400, "Unexpected privileged fields in refresh request.")

    try:
        result, new_refresh, max_age = rotate_refresh_session(
            raw_refresh_token=request.cookies.get("refresh_token"),
            csrf_cookie=request.cookies.get("csrf_token"),
            csrf_header=request.headers.get("X-CSRF-Token"),
            user_agent=request.headers.get("User-Agent"),
            client_ip=request.remote_addr,
        )
    except RefreshReuseDetectedError as exc:
        response, status = _json_error(401, str(exc))
        _clear_auth_cookies(response)
        return response, status
    except RefreshAuthError as exc:
        return _json_error(401, str(exc))

    response = jsonify(result)
    _set_auth_cookies(
        response,
        raw_refresh=new_refresh,
        csrf_token=result["csrf_token"],
        max_age=max_age,
    )
    return response, 200


@auth_bp.post("/logout")
def logout():
    if not validate_request_origin(
        origin=request.headers.get("Origin"),
        referer=request.headers.get("Referer"),
        allowed_origins=current_app.config.get("FRONTEND_ORIGINS", []),
    ):
        return _json_error(403, "Origin validation failed.")

    if request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict) and any(field in payload for field in FORBIDDEN_CLIENT_FIELDS):
            return _json_error(400, "Unexpected privileged fields in logout request.")

    try:
        result = logout_current_session(
            raw_refresh_token=request.cookies.get("refresh_token"),
            csrf_cookie=request.cookies.get("csrf_token"),
            csrf_header=request.headers.get("X-CSRF-Token"),
        )
    except RefreshAuthError as exc:
        return _json_error(401, str(exc))

    response = jsonify(result)
    _clear_auth_cookies(response)
    return response, 200


@auth_bp.post("/logout-all")
def logout_all():
    if not validate_request_origin(
        origin=request.headers.get("Origin"),
        referer=request.headers.get("Referer"),
        allowed_origins=current_app.config.get("FRONTEND_ORIGINS", []),
    ):
        return _json_error(403, "Origin validation failed.")

    if request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict) and any(field in payload for field in FORBIDDEN_CLIENT_FIELDS):
            return _json_error(400, "Unexpected privileged fields in logout-all request.")

    try:
        result = logout_all_sessions(
            raw_refresh_token=request.cookies.get("refresh_token"),
            csrf_cookie=request.cookies.get("csrf_token"),
            csrf_header=request.headers.get("X-CSRF-Token"),
        )
    except RefreshAuthError as exc:
        return _json_error(401, str(exc))

    response = jsonify(result)
    _clear_auth_cookies(response)
    return response, 200


@auth_bp.get("/me")
@require_auth
def get_me():
    auth = get_current_auth()
    user = db.session.execute(select(User).where(User.id == auth.user_id)).scalar_one()
    shop = db.session.execute(select(Shop).where(Shop.id == auth.shop_id)).scalar_one()
    return (
        jsonify(
            {
                "user": {
                    "id": user.id,
                    "full_name": user.full_name,
                    "email": user.email,
                },
                "shop": {
                    "id": shop.id,
                    "name": shop.name,
                },
                "role": auth.role,
            }
        ),
        200,
    )
