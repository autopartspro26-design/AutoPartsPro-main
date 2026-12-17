from datetime import datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import DataError, IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app import create_app
from app.extensions import db
from app.models import AuthActionToken, RefreshToken, Shop, ShopStaff, User


@pytest.fixture()
def sqlite_ctx():
    app = create_app("testing")
    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _enable_fk(dbapi_conn, _rec):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def mysql_tx():
    """Run live MySQL 8.0.44 tests inside an outer transaction that always rolls back."""
    app = create_app("development")
    with app.app_context():
        conn = db.engine.connect()
        outer_tx = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
            outer_tx.rollback()
            conn.close()


def test_all_17_tables_registered_in_metadata(sqlite_ctx):
    tables = set(db.metadata.tables.keys())
    assert len(tables) == 20
    assert "refresh_tokens" in tables
    assert "auth_action_tokens" in tables
    assert "staff_invitations" in tables
    assert "customer_payments" in tables
    assert "customer_payment_allocations" in tables
    assert {"is_active", "owner_user_id"}.issubset(set(db.metadata.tables["shops"].c.keys()))
    assert {"is_verified", "verified_at", "token_version"}.issubset(set(db.metadata.tables["users"].c.keys()))
    assert "active_owner_shop_id" in db.metadata.tables["shop_staff"].c.keys()


def test_mysql_ownership_uniqueness_and_inactive_slot_release(mysql_tx):
    u1 = User(full_name="Owner One", email="o1@test.local")
    u2 = User(full_name="Owner Two", email="o2@test.local")
    s1 = Shop(name="__B41_SHOP_1__")
    s2 = Shop(name="__B41_SHOP_2__")
    mysql_tx.add_all([u1, u2, s1, s2])
    mysql_tx.flush()

    s1.owner_user_id = u1.id
    s2.owner_user_id = u2.id
    own1 = ShopStaff(shop_id=s1.id, user_id=u1.id, display_name="Owner One", role="Shop Owner", is_active=True)
    own2 = ShopStaff(shop_id=s2.id, user_id=u2.id, display_name="Owner Two", role="Shop Owner", is_active=True)
    mysql_tx.add_all([own1, own2])
    mysql_tx.flush()

    # Two active Shop Owners in the same shop rejected by MySQL generated-column UNIQUE
    sp = mysql_tx.begin_nested()
    mysql_tx.add(ShopStaff(shop_id=s1.id, user_id=u2.id, display_name="Second Owner", role="Shop Owner", is_active=True))
    with pytest.raises(IntegrityError):
        mysql_tx.flush()
    sp.rollback()

    # Inactive owner does NOT occupy active_owner_shop_id slot
    own1.is_active = False
    mysql_tx.flush()
    replacement = ShopStaff(shop_id=s1.id, user_id=u2.id, display_name="New Owner", role="Shop Owner", is_active=True)
    mysql_tx.add(replacement)
    mysql_tx.flush()
    assert replacement.active_owner_shop_id == s1.id


def test_mysql_tokens_constraints_and_relationships(mysql_tx):
    u = User(full_name="Token User", email="tok@test.local")
    shop = Shop(name="__B41_TOK_SHOP__")
    mysql_tx.add_all([u, shop])
    mysql_tx.flush()
    mysql_tx.add(ShopStaff(shop_id=shop.id, user_id=u.id, display_name="Token User", role="Billing Staff", is_active=True))
    mysql_tx.flush()

    now = datetime(2026, 12, 3, 12, 0, 0)
    rt1 = RefreshToken(
        user_id=u.id,
        shop_id=shop.id,
        token_hash="a" * 64,
        family_id="11111111-1111-1111-1111-111111111111",
        expires_at=now + timedelta(days=14),
    )
    mysql_tx.add(rt1)
    mysql_tx.flush()

    rt2 = RefreshToken(
        user_id=u.id,
        shop_id=shop.id,
        token_hash="b" * 64,
        family_id="11111111-1111-1111-1111-111111111111",
        expires_at=now + timedelta(days=14),
    )
    mysql_tx.add(rt2)
    mysql_tx.flush()
    rt1.replaced_by_id = rt2.id
    rt1.revoked_at = now
    mysql_tx.flush()
    assert rt1.replaced_by.id == rt2.id

    # Duplicate refresh token_hash rejected
    sp = mysql_tx.begin_nested()
    mysql_tx.add(RefreshToken(user_id=u.id, shop_id=shop.id, token_hash="a" * 64, family_id="2" * 36, expires_at=now))
    with pytest.raises(IntegrityError):
        mysql_tx.flush()
    sp.rollback()

    # AuthActionToken valid purposes & duplicate/invalid rejection
    at1 = AuthActionToken(user_id=u.id, purpose="email_verify", token_hash="c" * 64, expires_at=now + timedelta(hours=24))
    mysql_tx.add(at1)
    mysql_tx.flush()

    sp2 = mysql_tx.begin_nested()
    with pytest.raises((DataError, OperationalError, IntegrityError)):
        mysql_tx.execute(
            text("INSERT INTO auth_action_tokens (user_id, purpose, token_hash, expires_at) VALUES (:uid, 'invalid_purpose', :h, :exp)"),
            {"uid": u.id, "h": "d" * 64, "exp": now},
        )
        sp2.commit()
    sp2.rollback()


def test_migration_preserves_legacy_admin_and_blocks_unsafe_downgrade(tmp_path):
    db_file = tmp_path / "b41_mig.sqlite"
    app = create_app("testing", config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    mig_dir = Path(__file__).resolve().parents[1] / "migrations"

    with app.app_context():
        cfg = AlembicConfig(str(mig_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(mig_dir))

        # Upgrade only to cc4bd459077a (pre-B4.1) and insert legacy data
        command.upgrade(cfg, "cc4bd459077a")
        db.session.execute(text("INSERT INTO shops (id, name) VALUES (1, 'Legacy Shop')"))
        db.session.execute(
            text("INSERT INTO shop_staff (id, shop_id, user_id, display_name, role, is_active) VALUES (1, 1, NULL, 'Legacy Boss', 'Admin / Owner', 1)")
        )
        db.session.commit()

        # Upgrade to head (067fe2f387bd)
        command.upgrade(cfg, "head")
        row = db.session.execute(text("SELECT user_id, role FROM shop_staff WHERE id = 1")).fetchone()
        owner_id = db.session.execute(text("SELECT owner_user_id FROM shops WHERE id = 1")).scalar()
        assert row == (None, "Admin")
        assert owner_id is None

        # Safe downgrade succeeds when no Shop Owner or owner_user_id exists
        command.downgrade(cfg, "cc4bd459077a")
        restored = db.session.execute(text("SELECT role FROM shop_staff WHERE id = 1")).scalar()
        assert restored == "Admin / Owner"

        # Re-upgrade and assign a Shop Owner -> downgrade must abort safely
        command.upgrade(cfg, "head")
        db.session.execute(text("INSERT INTO users (id, full_name, email) VALUES (10, 'Real Owner', 'real@shop.local')"))
        db.session.execute(text("UPDATE shops SET owner_user_id = 10 WHERE id = 1"))
        db.session.execute(
            text("INSERT INTO shop_staff (id, shop_id, user_id, display_name, role, is_active) VALUES (2, 1, 10, 'Real Owner', 'Shop Owner', 1)")
        )
        db.session.commit()

        with pytest.raises(RuntimeError, match="Unsafe downgrade aborted"):
            command.downgrade(cfg, "cc4bd459077a")


def test_mysql_refresh_token_requires_shop_staff_membership(mysql_tx):
    u1 = User(full_name="Member U1", email="m1@test.local")
    u2 = User(full_name="Other U2", email="m2@test.local")
    u3 = User(full_name="NoShop U3", email="m3@test.local")
    s1 = Shop(name="__RT_SHOP_1__")
    s2 = Shop(name="__RT_SHOP_2__")
    mysql_tx.add_all([u1, u2, u3, s1, s2])
    mysql_tx.flush()

    m1 = ShopStaff(shop_id=s1.id, user_id=u1.id, display_name="Member U1", role="Billing Staff", is_active=True)
    m2 = ShopStaff(shop_id=s2.id, user_id=u2.id, display_name="Other U2", role="Billing Staff", is_active=True)
    mysql_tx.add_all([m1, m2])
    mysql_tx.flush()

    exp = datetime(2026, 12, 17, 12, 0, 0)

    # 1. Valid same-shop membership accepted
    rt_ok = RefreshToken(user_id=u1.id, shop_id=s1.id, token_hash="1" * 64, family_id="a" * 36, expires_at=exp)
    mysql_tx.add(rt_ok)
    mysql_tx.flush()
    assert rt_ok.id is not None

    # 2. User from another shop rejected
    sp1 = mysql_tx.begin_nested()
    mysql_tx.add(RefreshToken(user_id=u2.id, shop_id=s1.id, token_hash="2" * 64, family_id="b" * 36, expires_at=exp))
    with pytest.raises(IntegrityError):
        mysql_tx.flush()
    sp1.rollback()

    # 3. User with no membership at all rejected
    sp2 = mysql_tx.begin_nested()
    mysql_tx.add(RefreshToken(user_id=u3.id, shop_id=s1.id, token_hash="3" * 64, family_id="c" * 36, expires_at=exp))
    with pytest.raises(IntegrityError):
        mysql_tx.flush()
    sp2.rollback()

    # 4. Deleting referenced ShopStaff membership rejected (ON DELETE RESTRICT)
    sp3 = mysql_tx.begin_nested()
    with pytest.raises(IntegrityError):
        mysql_tx.execute(text("DELETE FROM shop_staff WHERE id = :id"), {"id": m1.id})
        sp3.commit()
    sp3.rollback()


def test_mysql_session_handoff_token_and_composite_fk(mysql_tx):
    u1 = User(full_name="Handoff U1", email="ho1@test.local")
    u2 = User(full_name="Handoff U2", email="ho2@test.local")
    s1 = Shop(name="__HO_SHOP_1__")
    s2 = Shop(name="__HO_SHOP_2__")
    mysql_tx.add_all([u1, u2, s1, s2])
    mysql_tx.flush()

    m1 = ShopStaff(shop_id=s1.id, user_id=u1.id, display_name="Handoff U1", role="Billing Staff", is_active=True)
    m2 = ShopStaff(shop_id=s2.id, user_id=u2.id, display_name="Handoff U2", role="Billing Staff", is_active=True)
    mysql_tx.add_all([m1, m2])
    mysql_tx.flush()

    exp = datetime(2026, 12, 17, 12, 0, 0)

    # email_verify and pre_auth with shop_id=None remain valid
    ev = AuthActionToken(user_id=u1.id, shop_id=None, purpose="email_verify", token_hash="e" * 64, expires_at=exp)
    pa = AuthActionToken(user_id=u1.id, shop_id=None, purpose="pre_auth", token_hash="f" * 64, expires_at=exp)
    # session_handoff with valid (shop_id, user_id) accepted
    ho = AuthActionToken(user_id=u1.id, shop_id=s1.id, purpose="session_handoff", token_hash="g" * 64, expires_at=exp)
    mysql_tx.add_all([ev, pa, ho])
    mysql_tx.flush()
    assert ho.id is not None

    # Mismatched user/shop membership rejected by MySQL composite FK
    sp1 = mysql_tx.begin_nested()
    mysql_tx.add(AuthActionToken(user_id=u2.id, shop_id=s1.id, purpose="session_handoff", token_hash="h" * 64, expires_at=exp))
    with pytest.raises(IntegrityError):
        mysql_tx.flush()
    sp1.rollback()

    # Nonexistent shop rejected
    sp2 = mysql_tx.begin_nested()
    mysql_tx.add(AuthActionToken(user_id=u1.id, shop_id=99999999, purpose="session_handoff", token_hash="i" * 64, expires_at=exp))
    with pytest.raises(IntegrityError):
        mysql_tx.flush()
    sp2.rollback()


def test_session_handoff_migration_downgrade_safety(tmp_path):
    db_file = tmp_path / "ho_mig.sqlite"
    app = create_app("testing", config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    mig_dir = Path(__file__).resolve().parents[1] / "migrations"

    with app.app_context():
        cfg = AlembicConfig(str(mig_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(mig_dir))

        command.upgrade(cfg, "head")
        db.session.execute(text("INSERT INTO users (id, full_name, email) VALUES (1, 'U1', 'u1@local')"))
        db.session.execute(text("INSERT INTO shops (id, name) VALUES (1, 'S1')"))
        db.session.execute(text("INSERT INTO shop_staff (id, shop_id, user_id, display_name, role, is_active) VALUES (1, 1, 1, 'U1', 'Admin', 1)"))
        db.session.execute(
            text("INSERT INTO auth_action_tokens (id, user_id, shop_id, purpose, token_hash, expires_at) VALUES (1, 1, NULL, 'email_verify', :h, '2026-12-31 00:00:00')"),
            {"h": "a" * 64},
        )
        db.session.commit()

        # Safe downgrade when only NULL shop_id / email_verify tokens exist
        command.downgrade(cfg, "70bdcba0c928")

        # Re-upgrade and insert session_handoff -> downgrade must abort safely
        command.upgrade(cfg, "head")
        db.session.execute(
            text("INSERT INTO auth_action_tokens (id, user_id, shop_id, purpose, token_hash, expires_at) VALUES (2, 1, 1, 'session_handoff', :h, '2026-12-31 00:00:00')"),
            {"h": "b" * 64},
        )
        db.session.commit()

        with pytest.raises(RuntimeError, match="Unsafe downgrade aborted"):
            command.downgrade(cfg, "70bdcba0c928")
