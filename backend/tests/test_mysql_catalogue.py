from concurrent.futures import ThreadPoolExecutor
import threading
import uuid

import pytest
from sqlalchemy import delete, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, AuthActionToken, Product, Shop, ShopStaff, StockMovement, User
from app.services import (
    ProductConflictError,
    ProductNotFoundError,
    create_product,
    get_product,
    get_test_outbox,
    register_shop_owner,
    update_product,
    verify_email_otp,
)


def _cleanup_shop_by_email(app, email: str) -> None:
    with app.app_context():
        user = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            return
        shop_ids = db.session.execute(
            select(Shop.id).where(Shop.owner_user_id == user.id)
        ).scalars().all()
        if shop_ids:
            db.session.execute(delete(StockMovement).where(StockMovement.shop_id.in_(shop_ids)))
            db.session.execute(delete(Product).where(Product.shop_id.in_(shop_ids)))
            db.session.execute(delete(AuditLog).where(AuditLog.shop_id.in_(shop_ids)))
        db.session.execute(delete(AuthActionToken).where(AuthActionToken.user_id == user.id))
        if shop_ids:
            db.session.execute(delete(ShopStaff).where(ShopStaff.shop_id.in_(shop_ids)))
            db.session.execute(delete(Shop).where(Shop.id.in_(shop_ids)))
        db.session.execute(delete(User).where(User.id == user.id))
        db.session.commit()


@pytest.fixture()
def mysql_cat_app():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    yield app


def test_mysql_shop_isolation_barcode_uniqueness_and_atomic_initial_stock(mysql_cat_app):
    tag = uuid.uuid4().hex[:8]
    email1 = f"cat1_{tag}@autoparts.local"
    email2 = f"cat2_{tag}@autoparts.local"
    try:
        with mysql_cat_app.app_context():
            for idx, em in enumerate((email1, email2), start=1):
                get_test_outbox(mysql_cat_app).clear()
                register_shop_owner(
                    shop_name=f"__CAT_SHOP{idx}_{tag}__",
                    full_name=f"Cat Owner {idx}",
                    email=em,
                    password="StrongPassword#2026",
                )
                verify_email_otp(email=em, otp=get_test_outbox(mysql_cat_app)[-1]["token"])

            u1 = db.session.execute(select(User).where(User.email == email1)).scalar_one()
            u2 = db.session.execute(select(User).where(User.email == email2)).scalar_one()
            s1 = db.session.execute(select(Shop).where(Shop.owner_user_id == u1.id)).scalar_one()
            s2 = db.session.execute(select(Shop).where(Shop.owner_user_id == u2.id)).scalar_one()

            p1 = create_product(
                shop_id=s1.id,
                actor_user_id=u1.id,
                actor_role="Shop Owner",
                payload={
                    "name": "MySQL Brake Pad",
                    "sku": "MY-100",
                    "barcode": f"BC-{tag}",
                    "cost_price": "200.00",
                    "selling_price": "350.00",
                    "stock": 8,
                    "min_stock": 2,
                },
            )
            # Same barcode in Shop 2 allowed
            p2 = create_product(
                shop_id=s2.id,
                actor_user_id=u2.id,
                actor_role="Shop Owner",
                payload={
                    "name": "MySQL Brake Pad S2",
                    "sku": "MY-100",
                    "barcode": f"BC-{tag}",
                    "cost_price": "200.00",
                    "selling_price": "350.00",
                    "stock": 0,
                },
            )
            assert p1["id"] != p2["id"]
            with pytest.raises(ProductNotFoundError):
                get_product(shop_id=s1.id, product_id=p2["id"])

            movs = db.session.execute(
                select(StockMovement).where(StockMovement.product_id == p1["id"])
            ).scalars().all()
            assert len(movs) == 1 and movs[0].quantity == 8
    finally:
        _cleanup_shop_by_email(mysql_cat_app, email1)
        _cleanup_shop_by_email(mysql_cat_app, email2)


def test_mysql_concurrent_duplicate_barcode_and_concurrent_update(mysql_cat_app):
    tag = uuid.uuid4().hex[:8]
    email = f"cat_conc_{tag}@autoparts.local"
    try:
        with mysql_cat_app.app_context():
            get_test_outbox(mysql_cat_app).clear()
            register_shop_owner(
                shop_name=f"__CAT_CONC_{tag}__",
                full_name="Cat Conc Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_cat_app)[-1]["token"])
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == user.id)).scalar_one()
            user_id = user.id
            shop_id = shop.id

        # 1. Concurrent duplicate barcode creation -> only one succeeds, other gets ProductConflictError
        barrier = threading.Barrier(2)

        def _create_dup(idx: int):
            barrier.wait(timeout=5)
            with mysql_cat_app.app_context():
                try:
                    p = create_product(
                        shop_id=shop_id,
                        actor_user_id=user_id,
                        actor_role="Shop Owner",
                        payload={
                            "name": f"Concurrent Part {idx}",
                            "sku": f"CONC-{idx}",
                            "barcode": f"DUP-{tag}",
                            "cost_price": "100.00",
                            "selling_price": "180.00",
                            "stock": 5,
                        },
                    )
                    return ("ok", p["id"])
                except ProductConflictError:
                    return ("conflict", None)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_create_dup, 1)
            f2 = pool.submit(_create_dup, 2)
            outcomes = [f1.result(timeout=10), f2.result(timeout=10)]

        assert sorted(o[0] for o in outcomes) == ["conflict", "ok"]
        prod_id = next(o[1] for o in outcomes if o[0] == "ok")

        # 2. Concurrent product updates -> both serialize safely with 2 AuditLog entries
        barrier2 = threading.Barrier(2)

        def _upd(price: str):
            barrier2.wait(timeout=5)
            with mysql_cat_app.app_context():
                return update_product(
                    shop_id=shop_id,
                    product_id=prod_id,
                    actor_user_id=user_id,
                    actor_role="Shop Owner",
                    payload={"selling_price": price},
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            u1 = pool.submit(_upd, "195.00")
            u2 = pool.submit(_upd, "210.00")
            r1 = u1.result(timeout=10)
            r2 = u2.result(timeout=10)

        assert r1["selling_price"] in {"195.00", "210.00"}
        assert r2["selling_price"] in {"195.00", "210.00"}
        with mysql_cat_app.app_context():
            audits = db.session.execute(
                select(AuditLog).where(
                    AuditLog.shop_id == shop_id,
                    AuditLog.entity_id == prod_id,
                    AuditLog.event_type == "product_updated",
                )
            ).scalars().all()
            assert len(audits) == 2
    finally:
        _cleanup_shop_by_email(mysql_cat_app, email)
