from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import threading
import uuid

import pytest
from sqlalchemy import delete, select

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    AuthActionToken,
    Product,
    Purchase,
    PurchaseItem,
    Shop,
    ShopStaff,
    StockMovement,
    Supplier,
    User,
)
from app.services import (
    create_product,
    create_purchase,
    create_supplier,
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
            db.session.execute(delete(PurchaseItem).where(PurchaseItem.shop_id.in_(shop_ids)))
            db.session.execute(delete(Purchase).where(Purchase.shop_id.in_(shop_ids)))
            db.session.execute(delete(StockMovement).where(StockMovement.shop_id.in_(shop_ids)))
            db.session.execute(delete(Product).where(Product.shop_id.in_(shop_ids)))
            db.session.execute(delete(Supplier).where(Supplier.shop_id.in_(shop_ids)))
            db.session.execute(delete(AuditLog).where(AuditLog.shop_id.in_(shop_ids)))
        db.session.execute(delete(AuthActionToken).where(AuthActionToken.user_id == user.id))
        if shop_ids:
            db.session.execute(delete(ShopStaff).where(ShopStaff.shop_id.in_(shop_ids)))
            db.session.execute(delete(Shop).where(Shop.id.in_(shop_ids)))
        db.session.execute(delete(User).where(User.id == user.id))
        db.session.commit()


@pytest.fixture()
def mysql_pur_app():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    yield app


def test_mysql_concurrent_purchases_unique_numbers_exact_stock_and_supplier_balance(mysql_pur_app):
    tag = uuid.uuid4().hex[:8]
    email = f"pur_{tag}@autoparts.local"
    try:
        with mysql_pur_app.app_context():
            get_test_outbox(mysql_pur_app).clear()
            register_shop_owner(
                shop_name=f"__PUR_SHOP_{tag}__",
                full_name="Purchase Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_pur_app)[-1]["token"])
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == user.id)).scalar_one()

            sup = create_supplier(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={"name": f"MySQL Vendor {tag}", "phone": "9876500001"},
            )
            p1 = create_product(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={
                    "name": f"Part One {tag}",
                    "sku": f"P1-{tag}",
                    "barcode": f"911{tag}",
                    "cost_price": "25.00",
                    "stock": 1,
                },
            )
            p2 = create_product(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={
                    "name": f"Part Two {tag}",
                    "sku": f"P2-{tag}",
                    "barcode": f"922{tag}",
                    "cost_price": "40.00",
                    "stock": 2,
                },
            )
            shop_id, user_id, sup_id, p1_id, p2_id = shop.id, user.id, sup["id"], p1["id"], p2["id"]

        barrier = threading.Barrier(8)

        def _create_one(idx: int):
            # Alternate item order to exercise deterministic ascending ID locking
            items = (
                [{"product_id": p1_id, "quantity": 2}, {"product_id": p2_id, "quantity": 1}]
                if idx % 2 == 0
                else [{"product_id": p2_id, "quantity": 1}, {"product_id": p1_id, "quantity": 2}]
            )
            with mysql_pur_app.app_context():
                barrier.wait(timeout=10)
                return create_purchase(
                    shop_id=shop_id,
                    actor_user_id=user_id,
                    actor_role="Shop Owner",
                    payload={"supplier_id": sup_id, "items": items},
                )

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_create_one, range(8)))

        purchase_numbers = [r["purchase_number"] for r in results]
        assert len(set(purchase_numbers)) == 8
        assert all(r["total_amount"] == "90.00" for r in results)  # 2*25 + 1*40 = 90.00

        with mysql_pur_app.app_context():
            assert db.session.get(Product, p1_id).stock == 1 + (8 * 2)
            assert db.session.get(Product, p2_id).stock == 2 + (8 * 1)
            assert db.session.get(Supplier, sup_id).balance == Decimal("720.00")
            movs = (
                db.session.execute(
                    select(StockMovement).where(
                        StockMovement.shop_id == shop_id,
                        StockMovement.movement_kind == "purchase",
                    )
                )
                .scalars()
                .all()
            )
            assert len(movs) == 16
    finally:
        _cleanup_shop_by_email(mysql_pur_app, email)
