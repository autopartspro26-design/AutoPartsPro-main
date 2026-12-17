from email.message import EmailMessage
from email.utils import formataddr
import logging
import smtplib
import ssl
from flask import current_app

logger = logging.getLogger(__name__)


class EmailDeliveryError(RuntimeError):
    """Raised when email delivery is misconfigured or fails in production."""


def get_test_outbox(app=None) -> list[dict]:
    """Return the development/testing email outbox; forbidden in production."""
    target = app or current_app
    env_name = str(target.config.get("ENV_NAME", "development")).lower()
    if env_name == "production" and not target.config.get("TESTING"):
        raise RuntimeError("Test email outbox is disabled in production.")
    return target.extensions.setdefault("mail_outbox", [])


def _format_sender_header(raw_from: str) -> str:
    clean = (raw_from or "").strip() or "autopartspro26@gmail.com"
    if "<" in clean and ">" in clean:
        return clean
    return formataddr(("AutoParts Pro", clean))


def _deliver_email(
    *,
    to_email: str,
    subject: str,
    body: str,
    raw_token: str,
    failure_message: str,
) -> None:
    """Deliver email via SMTP when configured, or dev/testing outbox otherwise."""
    env_name = str(current_app.config.get("ENV_NAME", "development")).lower()
    is_testing = bool(current_app.config.get("TESTING"))
    smtp_host = str(current_app.config.get("SMTP_HOST", "")).strip()
    from_addr = _format_sender_header(str(current_app.config.get("EMAIL_FROM", "autopartspro26@gmail.com")))

    if is_testing or not smtp_host:
        if env_name == "production" and not is_testing:
            current_app.logger.error(
                "SMTP failed (EmailDeliveryError): SMTP_HOST is not configured in production for recipient=%s",
                to_email,
            )
            raise EmailDeliveryError("Email delivery provider (SMTP_HOST) is not configured in production.")
        if not smtp_host or is_testing:
            current_app.logger.info(
                "Email delivery not attempted via SMTP (using %s outbox) for recipient=%s subject=%r",
                "testing" if is_testing else "development",
                to_email,
                subject,
            )
            outbox = get_test_outbox(current_app)
            outbox.append(
                {
                    "to": to_email,
                    "from": from_addr,
                    "subject": subject,
                    "body": body,
                    "token": raw_token,
                    "otp": raw_token,
                }
            )
            return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_email
    msg.set_content(body)

    smtp_port = int(current_app.config.get("SMTP_PORT", 587))
    smtp_user = str(
        current_app.config.get("SMTP_USERNAME") or current_app.config.get("SMTP_USER") or ""
    ).strip()
    smtp_password = str(current_app.config.get("SMTP_PASSWORD", ""))
    smtp_use_tls = bool(current_app.config.get("SMTP_USE_TLS", True))

    try:
        ssl_context = ssl.create_default_context()
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as client:
            client.ehlo()
            if smtp_use_tls:
                client.starttls(context=ssl_context)
                client.ehlo()
            if smtp_user:
                client.login(smtp_user, smtp_password)
            client.send_message(msg)
        current_app.logger.info(
            "SMTP accepted message for recipient=%s via host=%s port=%s tls=%s",
            to_email,
            smtp_host,
            smtp_port,
            smtp_use_tls,
        )
    except Exception as exc:
        current_app.logger.error(
            "SMTP failed (%s) for recipient=%s host=%s port=%s tls=%s",
            type(exc).__name__,
            to_email,
            smtp_host,
            smtp_port,
            smtp_use_tls,
        )
        raise EmailDeliveryError(failure_message) from exc


def send_verification_email(*, to_email: str, raw_token: str, shop_name: str) -> None:
    """Send a 6-digit email verification OTP via SMTP or dev/test outbox."""
    otp_minutes = int(current_app.config.get("EMAIL_VERIFICATION_OTP_EXPIRES_MINUTES", 5))

    subject = f"Your AutoParts Pro verification code for {shop_name}"
    body = (
        f"Welcome to AutoParts Pro.\n\n"
        f"Your 6-digit email verification code for shop '{shop_name}' is:\n\n"
        f"{raw_token}\n\n"
        f"This code expires in {otp_minutes} minutes and can only be used once.\n"
        f"If you did not create this account, you can safely ignore this email."
    )
    _deliver_email(
        to_email=to_email,
        subject=subject,
        body=body,
        raw_token=raw_token,
        failure_message="Failed to deliver verification email.",
    )


def send_staff_invitation_email(
    *,
    to_email: str,
    raw_token: str,
    shop_name: str,
    role: str,
) -> None:
    """Send a staff invitation email via SMTP or dev/test outbox."""
    app_url = str(current_app.config.get("FRONTEND_APP_URL", "http://localhost:8443")).rstrip("/")
    invite_url = f"{app_url}/accept-invitation?token={raw_token}"

    subject = f"You are invited to join {shop_name} on AutoParts Pro"
    body = (
        f"You have been invited to join shop '{shop_name}' as {role}.\n\n"
        f"Accept this invitation by opening:\n"
        f"{invite_url}\n\n"
        f"This invitation expires in 72 hours and can only be used once."
    )
    _deliver_email(
        to_email=to_email,
        subject=subject,
        body=body,
        raw_token=raw_token,
        failure_message="Failed to deliver staff invitation email.",
    )


def send_password_reset_email(
    *,
    to_email: str,
    raw_token: str,
    shop_name: str | None = None,
) -> None:
    """Send a password-reset email via SMTP or dev/test outbox."""
    app_url = str(current_app.config.get("FRONTEND_APP_URL", "http://localhost:8443")).rstrip("/")
    reset_url = f"{app_url}/reset-password?token={raw_token}"
    scope_label = f" for {shop_name}" if shop_name else ""

    subject = f"Reset your AutoParts Pro password{scope_label}"
    body = (
        f"A password reset was requested for your AutoParts Pro account{scope_label}.\n\n"
        f"Reset your password by opening:\n"
        f"{reset_url}\n\n"
        f"If you did not request this, you can safely ignore this email."
    )
    _deliver_email(
        to_email=to_email,
        subject=subject,
        body=body,
        raw_token=raw_token,
        failure_message="Failed to deliver password reset email.",
    )
