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
    Invoice,
    InvoiceItem,
    InvoiceReturn,
    InvoiceReturnItem,
    Product,
    Shop,
    ShopStaff,
    StockMovement,
    User,
)
from app.services import (
    create_access_token,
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
            db.session.execute(delete(InvoiceReturnItem).where(InvoiceReturnItem.shop_id.in_(shop_ids)))
            db.session.execute(delete(InvoiceReturn).where(InvoiceReturn.shop_id.in_(shop_ids)))
            db.session.execute(delete(InvoiceItem).where(InvoiceItem.shop_id.in_(shop_ids)))
            db.session.execute(delete(Invoice).where(Invoice.shop_id.in_(shop_ids)))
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
def mysql_ret_app():
    app = create_app("development", config_overrides={"SMTP_HOST": ""})
    assert app.config["DATABASE_CONFIGURED"] is True
    yield app


def test_mysql_concurrent_partial_returns_prevent_over_return_and_reconcile_exactly(mysql_ret_app):
    tag = uuid.uuid4().hex[:8]
    email = f"ret_{tag}@autoparts.local"
    try:
        with mysql_ret_app.app_context():
            get_test_outbox(mysql_ret_app).clear()
            register_shop_owner(
                shop_name=f"__RET_SHOP_{tag}__",
                full_name="Return Owner",
                email=email,
                password="StrongPassword#2026",
            )
            verify_email_otp(email=email, otp=get_test_outbox(mysql_ret_app)[-1]["token"])
            user = db.session.execute(select(User).where(User.email == email)).scalar_one()
            shop = db.session.execute(select(Shop).where(Shop.owner_user_id == user.id)).scalar_one()

            prod = create_product(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={
                    "name": f"Returnable Part {tag}",
                    "sku": f"RP-{tag}",
                    "barcode": f"R{tag}",
                    "selling_price": "100.00",
                    "stock": 10,
                },
            )
            inv = create_invoice(
                shop_id=shop.id,
                actor_user_id=user.id,
                actor_role="Shop Owner",
                payload={
                    "payment_method": "Cash",
                    "items": [{"product_id": prod["id"], "quantity": 3}],
                },
            )
            tok = create_access_token(user_id=user.id, shop_id=shop.id, token_version=user.token_version)
            shop_id, prod_id, inv_id = shop.id, prod["id"], inv["id"]
            ii_id = inv["items"][0]["id"]
            orig_total = Decimal(inv["total_amount"])

        barrier = threading.Barrier(6)

        def _return_one(_idx: int):
            with mysql_ret_app.app_context():
                client = mysql_ret_app.test_client()
                barrier.wait(timeout=10)
                res = client.post(
                    f"/api/invoices/{inv_id}/returns",
                    headers={"Authorization": f"Bearer {tok}"},
                    json={"items": [{"invoice_item_id": ii_id, "quantity": 1}], "restock": True},
                )
                return res.status_code

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(_return_one, range(6)))

        assert statuses.count(201) == 3
        assert statuses.count(409) == 3

        with mysql_ret_app.app_context():
            inv_db = db.session.get(Invoice, inv_id)
            assert inv_db.return_status == "full"
            ret_items = (
                db.session.execute(
                    select(InvoiceReturnItem).where(
                        InvoiceReturnItem.shop_id == shop_id,
                        InvoiceReturnItem.invoice_id == inv_id,
                    )
                )
                .scalars()
                .all()
            )
            assert sum(ri.quantity for ri in ret_items) == 3
            rets = (
                db.session.execute(
                    select(InvoiceReturn).where(
                        InvoiceReturn.shop_id == shop_id,
                        InvoiceReturn.invoice_id == inv_id,
                    )
                )
                .scalars()
                .all()
            )
            assert sum((Decimal(r.refund_amount) for r in rets), Decimal("0.00")) == orig_total
            # Product started at 10, sold 3 -> 7, returned 3 -> 10
            assert db.session.get(Product, prod_id).stock == 10
    finally:
        _cleanup_shop_by_email(mysql_ret_app, email)
