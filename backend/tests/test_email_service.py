import logging
import smtplib
import ssl
import pytest

from app import create_app
from app.config import get_config
from app.services.email_service import (
    EmailDeliveryError,
    get_test_outbox,
    send_password_reset_email,
    send_staff_invitation_email,
    send_verification_email,
)


def test_gmail_smtp_verification_invitation_and_password_reset_delivery(monkeypatch):
    sent_messages = []
    calls = []

    class _FakeSMTP:
        def __init__(self, host, port, timeout=10):
            calls.append(("init", host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            calls.append(("ehlo",))

        def starttls(self, context=None):
            calls.append(("starttls", isinstance(context, ssl.SSLContext)))

        def login(self, user, password):
            calls.append(("login", user, password))

        def send_message(self, msg):
            sent_messages.append(msg)

    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    app = create_app(
        "development",
        config_overrides={
            "SMTP_HOST": "smtp.gmail.com",
            "SMTP_PORT": 587,
            "SMTP_USERNAME": "autopartspro26@gmail.com",
            "SMTP_PASSWORD": "app-password-secret",
            "SMTP_USE_TLS": True,
            "EMAIL_FROM": "autopartspro26@gmail.com",
            "FRONTEND_APP_URL": "http://localhost:8443",
        },
    )

    with app.app_context():
        send_verification_email(to_email="owner@example.com", raw_token="verify-tok-1", shop_name="Apex Auto")
        send_staff_invitation_email(to_email="staff@example.com", raw_token="invite-tok-2", shop_name="Apex Auto", role="Admin")
        send_password_reset_email(to_email="owner@example.com", raw_token="reset-tok-3", shop_name="Apex Auto")

    assert len(sent_messages) == 3
    assert ("init", "smtp.gmail.com", 587, 10) in calls
    assert ("starttls", True) in calls
    assert ("login", "autopartspro26@gmail.com", "app-password-secret") in calls
    assert sent_messages[0]["From"] == "AutoParts Pro <autopartspro26@gmail.com>"
    assert "verify-tok-1" in sent_messages[0].get_content()
    assert "5 minutes" in sent_messages[0].get_content()
    assert "http://localhost:8443/accept-invitation?token=invite-tok-2" in sent_messages[1].get_content()
    assert "http://localhost:8443/reset-password?token=reset-tok-3" in sent_messages[2].get_content()


def test_testing_mode_uses_outbox_even_when_smtp_env_is_set(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    cfg = get_config("testing")
    assert cfg["SMTP_HOST"] == ""

    app = create_app("testing", config_overrides={"SMTP_HOST": "smtp.gmail.com"})
    with app.app_context():
        send_verification_email(to_email="t@example.com", raw_token="tok-outbox", shop_name="Test Shop")
        outbox = get_test_outbox(app)
        assert len(outbox) == 1
        assert outbox[0]["token"] == "tok-outbox"


def test_smtp_failure_raises_without_logging_password_or_token(monkeypatch, caplog):
    class _FailSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            pass

        def starttls(self):
            pass

        def login(self, user, password):
            raise smtplib.SMTPAuthenticationError(535, b"Bad credentials")

        def send_message(self, msg):
            pass

    monkeypatch.setattr(smtplib, "SMTP", _FailSMTP)

    app = create_app(
        "development",
        config_overrides={
            "SMTP_HOST": "smtp.gmail.com",
            "SMTP_PORT": 587,
            "SMTP_USERNAME": "autopartspro26@gmail.com",
            "SMTP_PASSWORD": "SecretAppPassword16",
            "SMTP_USE_TLS": True,
            "EMAIL_FROM": "autopartspro26@gmail.com",
        },
    )

    with caplog.at_level(logging.ERROR):
        with app.app_context():
            with pytest.raises(EmailDeliveryError, match="Failed to deliver verification email"):
                send_verification_email(to_email="owner@example.com", raw_token="RawTokenSecret99", shop_name="Apex")

    assert "SecretAppPassword16" not in caplog.text
    assert "RawTokenSecret99" not in caplog.text
