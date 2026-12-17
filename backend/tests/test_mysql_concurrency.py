from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import uuid

import pytest
from sqlalchemy import delete, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, AuthActionToken, RefreshToken, Shop, ShopStaff, User
from app.models.base import utc_now
from app.services import (
    PreAuthError,
    RefreshAuthError,
    RefreshReuseDetectedError,
    SessionHandoffError,
    VerificationTokenError,
    create_session_from_handoff,
    get_test_outbox,
    login_with_password,
    logout_all_sessions,
    logout_current_session,
    register_shop_owner,
    resend_verification_email,
    rotate_refresh_session,
    select_shop_for_login,
    verify_email_otp,
)


def _cleanup_test_account(app, email: str) -> None:
    with app.app_context():
        user = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            return
        shop_ids = db.session.execute(
            select(Shop.id).where(Shop.owner_user_id == user.id)
        ).scalars().all()
        if shop_ids:
            db.session.execute(delete(AuditLog).where(AuditLog.shop_id.in_(shop_ids)))
        db.session.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
        db.session.execute(delete(AuthActionToken).where(AuthActionToken.user_id == user.id))
        if shop_ids:
            db.session.execute(delete(ShopStaff).where(ShopStaff.shop_id.in_(shop_ids)))
            db.session.execute(delete(Shop).where(Shop.id.in_(shop_ids)))
        db.session.execute(delete(User).where(User.id == user.id))
        db.session.commit()


@pytest.fixture()
def mysql_app():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    yield app


def test_mysql_concurrent_resend_only_issues_one_email(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_resend_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_SHOP_{tag}__",
                full_name="Conc Owner",
                email=email,
                password="StrongPassword#2026",
            )
            tok = db.session.execute(
                select(AuthActionToken).join(User).where(User.email == email)
            ).scalar_one()
            tok.created_at = utc_now() - timedelta(seconds=120)
            db.session.commit()
            get_test_outbox(mysql_app).clear()

        barrier = threading.Barrier(2)

        def _worker(idx: int):
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                return resend_verification_email(email=email, client_ip=f"127.0.0.{idx + 10}")

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker, 1)
            f2 = pool.submit(_worker, 2)
            r1 = f1.result(timeout=10)
            r2 = f2.result(timeout=10)

        assert r1["status"] == "ok" and r2["status"] == "ok"
        with mysql_app.app_context():
            assert len(get_test_outbox(mysql_app)) == 1
            unused = db.session.execute(
                select(AuthActionToken)
                .join(User)
                .where(User.email == email, AuthActionToken.used_at.is_(None))
            ).scalars().all()
            assert len(unused) == 1
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_pre_auth_selection_only_succeeds_once(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_preauth_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_PSHOP_{tag}__",
                full_name="PreAuth Owner",
                email=email,
                password="StrongPassword#2026",
            )
            raw_verify = get_test_outbox(mysql_app)[-1]["token"]
            verify_email_otp(email=email, otp=raw_verify)
            login_res = login_with_password(
                email=email,
                password="StrongPassword#2026",
                client_ip="127.0.0.88",
            )
            pre_auth_tok = login_res["pre_auth_token"]
            shop_id = login_res["shops"][0]["id"]

        barrier = threading.Barrier(2)

        def _worker():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    return ("ok", select_shop_for_login(raw_pre_auth_token=pre_auth_tok, shop_id=shop_id))
                except PreAuthError as exc:
                    return ("err", str(exc))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker)
            f2 = pool.submit(_worker)
            outcomes = [f1.result(timeout=10), f2.result(timeout=10)]

        assert sorted(o[0] for o in outcomes) == ["err", "ok"]
        with mysql_app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            handoffs = db.session.execute(
                select(AuthActionToken).where(
                    AuthActionToken.user_id == user.id,
                    AuthActionToken.purpose == "session_handoff",
                )
            ).scalars().all()
            audits = db.session.execute(
                select(AuditLog).where(
                    AuditLog.user_id == user.id,
                    AuditLog.event_type == "shop_selected",
                )
            ).scalars().all()
            assert len(handoffs) == 1
            assert handoffs[0].shop_id == shop_id
            assert len(audits) == 1
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_session_handoff_only_succeeds_once(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_sess_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_SSHOP_{tag}__",
                full_name="Session Owner",
                email=email,
                password="StrongPassword#2026",
            )
            raw_verify = get_test_outbox(mysql_app)[-1]["token"]
            verify_email_otp(email=email, otp=raw_verify)
            login_res = login_with_password(
                email=email,
                password="StrongPassword#2026",
                client_ip="127.0.0.77",
            )
            shop_id = login_res["shops"][0]["id"]
            sel_res = select_shop_for_login(
                raw_pre_auth_token=login_res["pre_auth_token"],
                shop_id=shop_id,
            )
            handoff_tok = sel_res["handoff_token"]

        barrier = threading.Barrier(2)

        def _worker():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    payload, _raw_rt, _max_age = create_session_from_handoff(
                        raw_handoff_token=handoff_tok,
                        user_agent="ConcurrentTester/1.0",
                        client_ip="127.0.0.77",
                    )
                    return ("ok", payload)
                except SessionHandoffError as exc:
                    return ("err", str(exc))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker)
            f2 = pool.submit(_worker)
            outcomes = [f1.result(timeout=10), f2.result(timeout=10)]

        assert sorted(o[0] for o in outcomes) == ["err", "ok"]
        with mysql_app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            rts = db.session.execute(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            ).scalars().all()
            audits = db.session.execute(
                select(AuditLog).where(
                    AuditLog.user_id == user.id,
                    AuditLog.event_type == "session_created",
                )
            ).scalars().all()
            assert len(rts) == 1
            assert rts[0].shop_id == shop_id
            assert len(audits) == 1
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_refresh_triggers_reuse_detection_and_revokes_family(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_refresh_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_RSHOP_{tag}__",
                full_name="Refresh Owner",
                email=email,
                password="StrongPassword#2026",
            )
            raw_verify = get_test_outbox(mysql_app)[-1]["token"]
            verify_email_otp(email=email, otp=raw_verify)
            login_res = login_with_password(
                email=email,
                password="StrongPassword#2026",
                client_ip="127.0.0.66",
            )
            shop_id = login_res["shops"][0]["id"]
            handoff_tok = select_shop_for_login(
                raw_pre_auth_token=login_res["pre_auth_token"],
                shop_id=shop_id,
            )["handoff_token"]
            sess_payload, raw_rt, _ = create_session_from_handoff(
                raw_handoff_token=handoff_tok,
                user_agent="ConcurrentRefresh/1.0",
                client_ip="127.0.0.66",
            )
            csrf_tok = sess_payload["csrf_token"]

        barrier = threading.Barrier(2)

        def _worker():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    payload, _new_rt, _ = rotate_refresh_session(
                        raw_refresh_token=raw_rt,
                        csrf_cookie=csrf_tok,
                        csrf_header=csrf_tok,
                        user_agent="ConcurrentRefresh/1.0",
                        client_ip="127.0.0.66",
                    )
                    return ("ok", payload)
                except RefreshReuseDetectedError as exc:
                    return ("reuse", str(exc))
                except RefreshAuthError as exc:
                    return ("err", str(exc))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker)
            f2 = pool.submit(_worker)
            outcomes = [f1.result(timeout=10), f2.result(timeout=10)]

        assert sorted(o[0] for o in outcomes) == ["ok", "reuse"]
        with mysql_app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            rts = db.session.execute(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            ).scalars().all()
            # Initial + 1 replacement = 2 rows, and BOTH must be revoked (0 active)
            assert len(rts) == 2
            assert all(rt.revoked_at is not None for rt in rts)
            audits = db.session.execute(
                select(AuditLog).where(
                    AuditLog.user_id == user.id,
                    AuditLog.event_type == "refresh_token_reuse_detected",
                )
            ).scalars().all()
            assert len(audits) == 1
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_logout_vs_refresh_leaves_zero_active_tokens(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_logout_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_LSHOP_{tag}__",
                full_name="Logout Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_app)[-1]["token"])
            login_res = login_with_password(
                email=email,
                password="StrongPassword#2026",
                client_ip="127.0.0.44",
            )
            shop_id = login_res["shops"][0]["id"]
            handoff_tok = select_shop_for_login(
                raw_pre_auth_token=login_res["pre_auth_token"],
                shop_id=shop_id,
            )["handoff_token"]
            sess_payload, raw_rt, _ = create_session_from_handoff(
                raw_handoff_token=handoff_tok,
                user_agent="ConcurrentLogout/1.0",
                client_ip="127.0.0.44",
            )
            csrf_tok = sess_payload["csrf_token"]

        barrier = threading.Barrier(2)

        def _logout():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                return logout_current_session(
                    raw_refresh_token=raw_rt,
                    csrf_cookie=csrf_tok,
                    csrf_header=csrf_tok,
                )

        def _refresh():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    rotate_refresh_session(
                        raw_refresh_token=raw_rt,
                        csrf_cookie=csrf_tok,
                        csrf_header=csrf_tok,
                        user_agent="ConcurrentLogout/1.0",
                        client_ip="127.0.0.44",
                    )
                    return "refreshed"
                except RefreshAuthError:
                    return "rejected"

        with ThreadPoolExecutor(max_workers=2) as pool:
            fl = pool.submit(_logout)
            fr = pool.submit(_refresh)
            l_res = fl.result(timeout=10)
            r_res = fr.result(timeout=10)

        assert l_res == {"status": "logged_out"}
        assert r_res in {"refreshed", "rejected"}
        with mysql_app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            rts = db.session.execute(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            ).scalars().all()
            assert len(rts) >= 1
            assert all(rt.revoked_at is not None for rt in rts)
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_logout_all_vs_refresh_revokes_all_and_bumps_token_version(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_logoutall_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_LASHOP1_{tag}__",
                full_name="LogoutAll Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_app)[-1]["token"])
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            orig_tv = user.token_version

            shop2 = Shop(name=f"__CONC_LASHOP2_{tag}__", is_active=True, owner_user_id=user.id)
            db.session.add(shop2)
            db.session.flush()
            db.session.add(
                ShopStaff(
                    shop_id=shop2.id,
                    user_id=user.id,
                    display_name=user.full_name,
                    role="Shop Owner",
                    is_active=True,
                )
            )
            db.session.commit()

            login1 = login_with_password(email=email, password="StrongPassword#2026", client_ip="127.0.0.45")
            shop1_id = login1["shops"][0]["id"]
            ho1 = select_shop_for_login(raw_pre_auth_token=login1["pre_auth_token"], shop_id=shop1_id)["handoff_token"]
            s1_payload, raw_rt1, _ = create_session_from_handoff(raw_handoff_token=ho1, client_ip="127.0.0.45")
            csrf1 = s1_payload["csrf_token"]

            login2 = login_with_password(email=email, password="StrongPassword#2026", client_ip="127.0.0.46")
            ho2 = select_shop_for_login(raw_pre_auth_token=login2["pre_auth_token"], shop_id=shop2.id)["handoff_token"]
            s2_payload, raw_rt2, _ = create_session_from_handoff(raw_handoff_token=ho2, client_ip="127.0.0.46")
            csrf2 = s2_payload["csrf_token"]

        barrier = threading.Barrier(2)

        def _logout_all():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    return logout_all_sessions(
                        raw_refresh_token=raw_rt1,
                        csrf_cookie=csrf1,
                        csrf_header=csrf1,
                    )
                except RefreshAuthError:
                    return "rejected"

        def _refresh_other_shop():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    rotate_refresh_session(
                        raw_refresh_token=raw_rt2,
                        csrf_cookie=csrf2,
                        csrf_header=csrf2,
                        client_ip="127.0.0.46",
                    )
                    return "refreshed"
                except RefreshAuthError:
                    return "rejected"

        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(_logout_all)
            fr = pool.submit(_refresh_other_shop)
            a_res = fa.result(timeout=10)
            r_res = fr.result(timeout=10)

        assert a_res == {"status": "logged_out_all"}
        assert r_res in {"refreshed", "rejected"}
        with mysql_app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            assert user.token_version == orig_tv + 1
            rts = db.session.execute(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            ).scalars().all()
            assert len(rts) >= 2
            assert all(rt.revoked_at is not None for rt in rts)
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_logout_all_invalidates_jwt_immediately(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_jwt_rev_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_JSHOP_{tag}__",
                full_name="JWT Revoke Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_app)[-1]["token"])
            login_res = login_with_password(
                email=email,
                password="StrongPassword#2026",
                client_ip="127.0.0.91",
            )
            shop_id = login_res["shops"][0]["id"]
            ho = select_shop_for_login(
                raw_pre_auth_token=login_res["pre_auth_token"],
                shop_id=shop_id,
            )["handoff_token"]
            sess_payload, raw_rt, _ = create_session_from_handoff(
                raw_handoff_token=ho,
                client_ip="127.0.0.91",
            )
            access_jwt = sess_payload["access_token"]
            csrf_tok = sess_payload["csrf_token"]

        barrier = threading.Barrier(2)

        def _logout_all():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                return logout_all_sessions(
                    raw_refresh_token=raw_rt,
                    csrf_cookie=csrf_tok,
                    csrf_header=csrf_tok,
                )

        def _call_me():
            barrier.wait(timeout=5)
            client = mysql_app.test_client()
            return client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_jwt}"}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            fl = pool.submit(_logout_all)
            fm = pool.submit(_call_me)
            assert fl.result(timeout=10) == {"status": "logged_out_all"}
            assert fm.result(timeout=10) in {200, 401}

        # Every subsequent request with the old JWT must be rejected immediately
        check_client = mysql_app.test_client()
        assert check_client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_jwt}"}).status_code == 401
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_requests_isolate_auth_context(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email1 = f"conc_iso1_{tag}@autoparts.local"
    email2 = f"conc_iso2_{tag}@autoparts.local"
    try:
        tokens = []
        with mysql_app.app_context():
            for idx, em in enumerate((email1, email2), start=1):
                get_test_outbox(mysql_app).clear()
                register_shop_owner(
                    shop_name=f"__CONC_ISOSHOP{idx}_{tag}__",
                    full_name=f"Iso Owner {idx}",
                    email=em,
                    password="StrongPassword#2026",
                )
                verify_email_otp(email=em, otp=get_test_outbox(mysql_app)[-1]["token"])
                lr = login_with_password(email=em, password="StrongPassword#2026", client_ip="127.0.0.92")
                sid = lr["shops"][0]["id"]
                ho = select_shop_for_login(raw_pre_auth_token=lr["pre_auth_token"], shop_id=sid)["handoff_token"]
                sp, _, _ = create_session_from_handoff(raw_handoff_token=ho, client_ip="127.0.0.92")
                tokens.append((em, sid, sp["access_token"]))

        barrier = threading.Barrier(2)

        def _fetch(tok):
            barrier.wait(timeout=5)
            client = mysql_app.test_client()
            res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
            return res.status_code, res.get_json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_fetch, tokens[0][2])
            f2 = pool.submit(_fetch, tokens[1][2])
            s1, b1 = f1.result(timeout=10)
            s2, b2 = f2.result(timeout=10)

        assert s1 == 200 and s2 == 200
        assert b1["user"]["email"] == email1 and b1["shop"]["id"] == tokens[0][1]
        assert b2["user"]["email"] == email2 and b2["shop"]["id"] == tokens[1][1]
    finally:
        _cleanup_test_account(mysql_app, email1)
        _cleanup_test_account(mysql_app, email2)


def test_mysql_concurrent_verification_only_succeeds_once(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_verify_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_VSHOP_{tag}__",
                full_name="Verify Owner",
                email=email,
                password="StrongPassword#2026",
            )
            raw_token = get_test_outbox(mysql_app)[-1]["token"]

        barrier = threading.Barrier(2)

        def _worker():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    return ("ok", verify_email_otp(email=email, otp=raw_token))
                except VerificationTokenError as exc:
                    return ("err", str(exc))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker)
            f2 = pool.submit(_worker)
            outcomes = [f1.result(timeout=10), f2.result(timeout=10)]

        statuses = sorted(o[0] for o in outcomes)
        assert statuses == ["err", "ok"]

        with mysql_app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            assert user.is_verified is True
            audits = db.session.execute(
                select(AuditLog).where(AuditLog.user_id == user.id, AuditLog.event_type == "email_verified")
            ).scalars().all()
            assert len(audits) == 1
    finally:
        _cleanup_test_account(mysql_app, email)


def test_mysql_concurrent_resend_vs_verification_remains_consistent(mysql_app):
    tag = uuid.uuid4().hex[:8]
    email = f"conc_mix_{tag}@autoparts.local"
    try:
        with mysql_app.app_context():
            get_test_outbox(mysql_app).clear()
            register_shop_owner(
                shop_name=f"__CONC_MSHOP_{tag}__",
                full_name="Mix Owner",
                email=email,
                password="StrongPassword#2026",
            )
            raw_token = get_test_outbox(mysql_app)[-1]["token"]
            tok = db.session.execute(
                select(AuthActionToken).join(User).where(User.email == email)
            ).scalar_one()
            tok.created_at = utc_now() - timedelta(seconds=120)
            db.session.commit()
            get_test_outbox(mysql_app).clear()

        barrier = threading.Barrier(2)

        def _verify():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                try:
                    verify_email_otp(email=email, otp=raw_token)
                    return "verified"
                except VerificationTokenError:
                    return "rejected"

        def _resend():
            barrier.wait(timeout=5)
            with mysql_app.app_context():
                resend_verification_email(email=email, client_ip="127.0.0.55")
                return "resent"

        with ThreadPoolExecutor(max_workers=2) as pool:
            fv = pool.submit(_verify)
            fr = pool.submit(_resend)
            v_res = fv.result(timeout=10)
            r_res = fr.result(timeout=10)

        assert r_res == "resent"
        with mysql_app.app_context():
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            unused = db.session.execute(
                select(AuthActionToken).where(
                    AuthActionToken.user_id == user.id,
                    AuthActionToken.used_at.is_(None),
                )
            ).scalars().all()
            if v_res == "verified":
                assert user.is_verified is True
                assert len(unused) == 0
                assert len(get_test_outbox(mysql_app)) == 0
            else:
                assert user.is_verified is False
                assert len(unused) == 1
                assert len(get_test_outbox(mysql_app)) == 1
    finally:
        _cleanup_test_account(mysql_app, email)
