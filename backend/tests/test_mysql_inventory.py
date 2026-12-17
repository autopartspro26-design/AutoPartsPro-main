from concurrent.futures import ThreadPoolExecutor
import threading
import uuid

import pytest
from sqlalchemy import delete, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, AuthActionToken, Product, Shop, ShopStaff, StockMovement, User
from app.services import (
    InventoryConflictError,
    adjust_inventory_stock,
    create_product,
    get_test_outbox,
    register_shop_owner,
    verify_email_otp,
)


def _cleanup_shop_by_email(app, email: str) -> None:
    with app.app_context():
        user = db.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            return
        shop_ids = db.session.execute(select(Shop.id).where(Shop.owner_user_id == user.id)).scalars().all()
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
def mysql_inv_app():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    yield app


def test_mysql_concurrent_stock_reductions_prevent_negative_stock_and_lost_updates(mysql_inv_app):
    tag = uuid.uuid4().hex[:8]
    email = f"inv_{tag}@autoparts.local"
    try:
        with mysql_inv_app.app_context():
            get_test_outbox(mysql_inv_app).clear()
            register_shop_owner(
                shop_name=f"__INV_SHOP_{tag}__",
                full_name="Inventory Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_inv_app)[-1]["token"])
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == user.id)).scalar_one()
            prod = create_product(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={
                    "name": f"Concurrent Part {tag}",
                    "sku": f"CON-{tag}",
                    "barcode": f"888{tag}",
                    "stock": 5,
                },
            )
            shop_id, user_id, product_id = shop.id, user.id, prod["id"]

        barrier = threading.Barrier(10)

        def _reduce_one(_idx: int):
            with mysql_inv_app.app_context():
                barrier.wait(timeout=10)
                try:
                    adjust_inventory_stock(
                        shop_id=shop_id,
                        actor_user_id=user_id,
                        actor_role="Shop Owner",
                        payload={"product_id": product_id, "quantity": -1, "reason": "Concurrent deduction"},
                    )
                    return "ok"
                except InventoryConflictError:
                    return "conflict"

        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(_reduce_one, range(10)))

        assert results.count("ok") == 5
        assert results.count("conflict") == 5

        with mysql_inv_app.app_context():
            final_prod = db.session.get(Product, product_id)
            assert final_prod.stock == 0
            movements = (
                db.session.execute(
                    select(StockMovement).where(
                        StockMovement.shop_id == shop_id,
                        StockMovement.product_id == product_id,
                    )
                )
                .scalars()
                .all()
            )
            # 1 initial(+5) + 5 adjustment_out(-1)
            assert len(movements) == 6
            assert sum(m.quantity for m in movements) == 0
    finally:
        _cleanup_shop_by_email(mysql_inv_app, email)
