from datetime import datetime
from decimal import Decimal
import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import AuditLog, Invoice, InvoiceReturn, Product, Purchase, Shop, StockMovement, Supplier, User
from app.services import create_access_token, get_test_outbox


@pytest.fixture()
def api_app():
    app = create_app(
        "testing",
        config_overrides={
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
            "SECRET_KEY": "test-app-secret-key-at-least-32-bytes-long",
        },
    )
    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _fk(conn, _rec):
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def test_half_open_date_boundaries_across_all_list_endpoints(api_app):
    client = api_app.test_client()
    assert client.post(
        "/api/auth/register",
        json={
            "shop_name": "Boundary Shop",
            "full_name": "Shop Owner",
            "email": "boundary@shop.local",
            "password": "StrongPassword#2026",
        },
    ).status_code == 202
    raw_verify = get_test_outbox(api_app)[-1]["token"]
    assert client.post("/api/auth/verify-email", json={"email": "boundary@shop.local", "otp": raw_verify}).status_code == 200

    with api_app.app_context():
        owner = db.session.execute(select(User).where(User.email == "boundary@shop.local")).scalar_one()
        shop = db.session.execute(select(Shop).where(Shop.owner_user_id == owner.id)).scalar_one()
        tok = create_access_token(user_id=owner.id, shop_id=shop.id, token_version=owner.token_version)
        headers = {"Authorization": f"Bearer {tok}"}

        t_start = datetime(2026, 12, 10, 0, 0, 0, 0)
        t_end_ms = datetime(2026, 12, 11, 23, 59, 59, 999000)
        t_next_midnight = datetime(2026, 12, 12, 0, 0, 0, 0)

        product = Product(
            shop_id=shop.id,
            name="Boundary Pad",
            sku="BND-1",
            barcode="999000111",
            cost_price=Decimal("50.00"),
            selling_price=Decimal("80.00"),
            stock=10,
            min_stock=2,
            is_active=True,
        )
        supplier = Supplier(shop_id=shop.id, name="Boundary Supplier", phone="9000000001", is_active=True)
        db.session.add_all([product, supplier])
        db.session.flush()

        for idx, ts in enumerate([t_start, t_end_ms, t_next_midnight], start=1):
            db.session.add(
                AuditLog(
                    shop_id=shop.id,
                    event_type="boundary_probe",
                    entity_type="product",
                    entity_id=product.id,
                    entity_label=f"LOG-{idx}",
                    summary=f"Log {idx}",
                    occurred_at=ts,
                    user_id=owner.id,
                    actor_role="Shop Owner",
                )
            )
            db.session.add(
                StockMovement(
                    shop_id=shop.id,
                    movement_code=f"MOV-BND-{idx}",
                    product_id=product.id,
                    product_name_snapshot=product.name,
                    quantity=1,
                    movement_kind="restock",
                    reason=f"Move {idx}",
                    occurred_at=ts,
                    user_id=owner.id,
                    actor_role="Shop Owner",
                )
            )
            db.session.add(
                Purchase(
                    shop_id=shop.id,
                    purchase_number=f"PUR-BND-{idx}",
                    supplier_id=supplier.id,
                    supplier_name=supplier.name,
                    purchased_at=ts,
                    total_amount=Decimal("50.00"),
                    created_by_user_id=owner.id,
                )
            )
            inv = Invoice(
                shop_id=shop.id,
                invoice_number=f"INV-BND-{idx}",
                customer_name="Walk-in",
                issued_at=ts,
                subtotal=Decimal("80.00"),
                discount_amount=Decimal("0.00"),
                tax_amount=Decimal("14.00"),
                total_amount=Decimal("94.00"),
                paid_amount=Decimal("94.00"),
                payment_method="Cash",
                return_status="none",
                created_by_user_id=owner.id,
            )
            db.session.add(inv)
            db.session.flush()
            db.session.add(
                InvoiceReturn(
                    shop_id=shop.id,
                    invoice_id=inv.id,
                    return_type="full",
                    processed_by_user_id=owner.id,
                    returned_at=ts,
                    refund_amount=Decimal("94.00"),
                    balance_adjusted=Decimal("0.00"),
                )
            )
        db.session.commit()

    query = "date_from=2026-12-10&date_to=2026-12-11"
    reversed_query = "date_from=2026-12-12&date_to=2026-12-10"

    endpoints = [
        "/api/activity-logs?event_type=boundary_probe&",
        "/api/stock-movements?movement_kind=restock&",
        "/api/purchases?",
        "/api/invoices?",
        "/api/returns?",
    ]
    for prefix in endpoints:
        ok = client.get(f"{prefix}{query}", headers=headers)
        assert ok.status_code == 200, f"Failed on {prefix}"
        assert ok.get_json()["pagination"]["total"] == 2, f"Expected 2 records (excluding next-day midnight) on {prefix}"

        bad = client.get(f"{prefix}{reversed_query}", headers=headers)
        assert bad.status_code == 400, f"Expected 400 for reversed range on {prefix}"
