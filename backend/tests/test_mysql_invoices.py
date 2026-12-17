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
    Customer,
    Invoice,
    InvoiceItem,
    Product,
    Shop,
    ShopStaff,
    StockMovement,
    User,
)
from app.services import (
    InvoiceConflictError,
    create_customer,
    create_invoice,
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
            db.session.execute(delete(InvoiceItem).where(InvoiceItem.shop_id.in_(shop_ids)))
            db.session.execute(delete(Invoice).where(Invoice.shop_id.in_(shop_ids)))
            db.session.execute(delete(StockMovement).where(StockMovement.shop_id.in_(shop_ids)))
            db.session.execute(delete(Product).where(Product.shop_id.in_(shop_ids)))
            db.session.execute(delete(Customer).where(Customer.shop_id.in_(shop_ids)))
            db.session.execute(delete(AuditLog).where(AuditLog.shop_id.in_(shop_ids)))
        db.session.execute(delete(AuthActionToken).where(AuthActionToken.user_id == user.id))
        if shop_ids:
            db.session.execute(delete(ShopStaff).where(ShopStaff.shop_id.in_(shop_ids)))
            db.session.execute(delete(Shop).where(Shop.id.in_(shop_ids)))
        db.session.execute(delete(User).where(User.id == user.id))
        db.session.commit()


@pytest.fixture()
def mysql_inv_create_app():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    yield app


def test_mysql_competing_invoices_limited_stock_and_concurrent_multi_product_balances(mysql_inv_create_app):
    tag = uuid.uuid4().hex[:8]
    email = f"invc_{tag}@autoparts.local"
    try:
        with mysql_inv_create_app.app_context():
            get_test_outbox(mysql_inv_create_app).clear()
            register_shop_owner(
                shop_name=f"__INVC_SHOP_{tag}__",
                full_name="Invoice Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_inv_create_app)[-1]["token"])
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == user.id)).scalar_one()

            cust = create_customer(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={"name": f"Credit Fleet {tag}", "phone": "9876511111"},
            )
            p_lim = create_product(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={"name": f"Limited {tag}", "sku": f"LIM-{tag}", "barcode": f"L{tag}", "selling_price": "100.00", "stock": 3},
            )
            p_a = create_product(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={"name": f"Multi A {tag}", "sku": f"MA-{tag}", "barcode": f"A{tag}", "selling_price": "50.00", "stock": 20},
            )
            p_b = create_product(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={"name": f"Multi B {tag}", "sku": f"MB-{tag}", "barcode": f"B{tag}", "selling_price": "50.00", "stock": 20},
            )
            shop_id, user_id, cust_id = shop.id, user.id, cust["id"]
            p_lim_id, p_a_id, p_b_id = p_lim["id"], p_a["id"], p_b["id"]

        # Part 1: 8 competing invoices for 3 units of limited stock
        b1 = threading.Barrier(8)

        def _compete_limited(_idx: int):
            with mysql_inv_create_app.app_context():
                b1.wait(timeout=10)
                try:
                    inv = create_invoice(
                        shop_id=shop_id,
                        actor_user_id=user_id,
                        actor_role="Shop Owner",
                        payload={"payment_method": "Cash", "items": [{"product_id": p_lim_id, "quantity": 1}]},
                    )
                    return ("ok", inv["invoice_number"])
                except InvoiceConflictError:
                    return ("conflict", None)

        with ThreadPoolExecutor(max_workers=8) as pool:
            res1 = list(pool.map(_compete_limited, range(8)))

        ok1 = [r[1] for r in res1 if r[0] == "ok"]
        assert len(ok1) == 3
        assert len(set(ok1)) == 3
        assert sum(1 for r in res1 if r[0] == "conflict") == 5

        # Part 2: 6 concurrent multi-product Credit invoices with alternating item orderings
        b2 = threading.Barrier(6)

        def _multi_credit(idx: int):
            items = (
                [{"product_id": p_a_id, "quantity": 1}, {"product_id": p_b_id, "quantity": 1}]
                if idx % 2 == 0
                else [{"product_id": p_b_id, "quantity": 1}, {"product_id": p_a_id, "quantity": 1}]
            )
            with mysql_inv_create_app.app_context():
                b2.wait(timeout=10)
                return create_invoice(
                    shop_id=shop_id,
                    actor_user_id=user_id,
                    actor_role="Shop Owner",
                    payload={"customer_id": cust_id, "payment_method": "Credit", "items": items},
                )

        with ThreadPoolExecutor(max_workers=6) as pool:
            res2 = list(pool.map(_multi_credit, range(6)))

        # Each invoice: subtotal 100.00 + 18% GST 18.00 = 118.00; 6 * 118.00 = 708.00
        assert len({r["invoice_number"] for r in res2}) == 6
        assert all(r["total_amount"] == "118.00" for r in res2)

        with mysql_inv_create_app.app_context():
            assert db.session.get(Product, p_lim_id).stock == 0
            assert db.session.get(Product, p_a_id).stock == 14
            assert db.session.get(Product, p_b_id).stock == 14
            assert db.session.get(Customer, cust_id).balance == Decimal("708.00")
            sale_movs = (
                db.session.execute(
                    select(StockMovement).where(
                        StockMovement.shop_id == shop_id,
                        StockMovement.movement_kind == "sale",
                    )
                )
                .scalars()
                .all()
            )
            assert len(sale_movs) == 3 + 12
    finally:
        _cleanup_shop_by_email(mysql_inv_create_app, email)
