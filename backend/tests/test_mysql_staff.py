from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
import threading
import uuid

import pytest
from sqlalchemy import delete, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, AuthActionToken, Shop, ShopStaff, StaffInvitation, User
from app.models.base import utc_now
from app.services import (
    RateLimitExceededError,
    StaffValidationError,
    accept_staff_invitation,
    create_staff_invitation,
    get_test_outbox,
    register_shop_owner,
    resend_staff_invitation,
    verify_email_otp,
)


def _cleanup_staff_test(app, emails: list[str]) -> None:
    with app.app_context():
        users = db.session.execute(select(User).where(User.email.in_(emails))).scalars().all()
        uids = [u.id for u in users]
        shop_ids = (
            db.session.execute(select(Shop.id).where(Shop.owner_user_id.in_(uids))).scalars().all()
            if uids
            else []
        )
        if shop_ids:
            db.session.execute(delete(StaffInvitation).where(StaffInvitation.shop_id.in_(shop_ids)))
            db.session.execute(delete(AuditLog).where(AuditLog.shop_id.in_(shop_ids)))
        if uids:
            db.session.execute(delete(AuthActionToken).where(AuthActionToken.user_id.in_(uids)))
        if shop_ids:
            db.session.execute(delete(ShopStaff).where(ShopStaff.shop_id.in_(shop_ids)))
            db.session.execute(delete(Shop).where(Shop.id.in_(shop_ids)))
        if uids:
            db.session.execute(delete(User).where(User.id.in_(uids)))
        db.session.commit()


@pytest.fixture()
def mysql_staff_app():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    yield app


def test_mysql_concurrent_invitation_acceptance_only_succeeds_once(mysql_staff_app):
    tag = uuid.uuid4().hex[:8]
    owner_email = f"st_owner_{tag}@autoparts.local"
    invitee_email = f"st_invitee_{tag}@autoparts.local"
    try:
        with mysql_staff_app.app_context():
            get_test_outbox(mysql_staff_app).clear()
            register_shop_owner(
                shop_name=f"__STAFF_CONC_{tag}__",
                full_name="Staff Conc Owner",
                email=owner_email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=owner_email, otp=get_test_outbox(mysql_staff_app)[-1]["token"])
            owner = db.session.execute(select(User).where(User.email == owner_email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == owner.id)).scalar_one()
            shop_id = shop.id

            get_test_outbox(mysql_staff_app).clear()
            create_staff_invitation(
                shop_id=shop_id,
                actor_user_id=owner.id,
                actor_role="Shop Owner",
                payload={"email": invitee_email, "name": "Invitee Conc", "role": "Billing Staff"},
            )
            raw_invite_tok = get_test_outbox(mysql_staff_app)[-1]["token"]

        barrier = threading.Barrier(2)

        def _accept(idx: int):
            barrier.wait(timeout=5)
            with mysql_staff_app.app_context():
                try:
                    res = accept_staff_invitation(
                        raw_token=raw_invite_tok,
                        email=invitee_email,
                        full_name="Invitee Conc",
                        password="StrongPassword#2026",
                        client_ip=f"127.0.0.{20 + idx}",
                    )
                    return ("ok", res["staff"]["id"])
                except StaffValidationError as exc:
                    return ("err", str(exc))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_accept, 1)
            f2 = pool.submit(_accept, 2)
            outcomes = [f1.result(timeout=10), f2.result(timeout=10)]

        assert sorted(o[0] for o in outcomes) == ["err", "ok"]
        with mysql_staff_app.app_context():
            invitee = db.session.execute(select(User).where(User.email == invitee_email)).scalar_one()
            memberships = db.session.execute(
                select(ShopStaff).where(ShopStaff.shop_id == shop_id, ShopStaff.user_id == invitee.id)
            ).scalars().all()
            audits = db.session.execute(
                select(AuditLog).where(
                    AuditLog.shop_id == shop_id,
                    AuditLog.event_type == "staff_invitation_accepted",
                )
            ).scalars().all()
            assert len(memberships) == 1
            assert len(audits) == 1
    finally:
        _cleanup_staff_test(mysql_staff_app, [owner_email, invitee_email])


def test_mysql_concurrent_resend_respects_cooldown(mysql_staff_app):
    tag = uuid.uuid4().hex[:8]
    owner_email = f"rs_owner_{tag}@autoparts.local"
    invitee_email = f"rs_invitee_{tag}@autoparts.local"
    try:
        with mysql_staff_app.app_context():
            get_test_outbox(mysql_staff_app).clear()
            register_shop_owner(
                shop_name=f"__RESEND_CONC_{tag}__",
                full_name="Resend Owner",
                email=owner_email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=owner_email, otp=get_test_outbox(mysql_staff_app)[-1]["token"])
            owner = db.session.execute(select(User).where(User.email == owner_email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == owner.id)).scalar_one()
            shop_id = shop.id
            owner_id = owner.id

            inv = create_staff_invitation(
                shop_id=shop_id,
                actor_user_id=owner_id,
                actor_role="Shop Owner",
                payload={"email": invitee_email, "name": "Resend Invitee", "role": "Viewer"},
            )
            inv_id = inv["id"]
            inv_row = db.session.get(StaffInvitation, inv_id)
            inv_row.last_sent_at = utc_now() - timedelta(seconds=65)
            db.session.commit()
            get_test_outbox(mysql_staff_app).clear()

        barrier = threading.Barrier(2)

        def _resend():
            barrier.wait(timeout=5)
            with mysql_staff_app.app_context():
                try:
                    resend_staff_invitation(
                        shop_id=shop_id,
                        invitation_id=inv_id,
                        actor_user_id=owner_id,
                        actor_role="Shop Owner",
                    )
                    return "ok"
                except RateLimitExceededError:
                    return "cooldown"

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_resend)
            f2 = pool.submit(_resend)
            outcomes = sorted([f1.result(timeout=10), f2.result(timeout=10)])

        assert outcomes == ["cooldown", "ok"]
        with mysql_staff_app.app_context():
            assert len(get_test_outbox(mysql_staff_app)) == 1
    finally:
        _cleanup_staff_test(mysql_staff_app, [owner_email, invitee_email])
