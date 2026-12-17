from datetime import datetime
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.extensions import db
from app.models import (
    Customer,
    CustomerPayment,
    CustomerPaymentAllocation,
    Invoice,
    Shop,
    User,
)


@pytest.fixture()
def payment_app():
    app = create_app("testing")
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


def test_customer_payment_models_constraints_and_cross_shop_isolation(payment_app):
    u = User(full_name="Owner", email="payowner@shop.local", password_hash="h", is_active=True, is_verified=True)
    db.session.add(u)
    db.session.flush()

    s1 = Shop(name="Shop One", owner_user_id=u.id)
    s2 = Shop(name="Shop Two", owner_user_id=u.id)
    db.session.add_all([s1, s2])
    db.session.flush()

    c1 = Customer(shop_id=s1.id, name="Cust 1", phone="9000000001", balance=Decimal("400.00"))
    c2 = Customer(shop_id=s2.id, name="Cust 2", phone="9000000002", balance=Decimal("500.00"))
    db.session.add_all([c1, c2])
    db.session.flush()

    inv1 = Invoice(
        shop_id=s1.id,
        invoice_number="INV-S1-1",
        customer_id=c1.id,
        customer_name=c1.name,
        customer_phone=c1.phone,
        subtotal=Decimal("1000.00"),
        total_amount=Decimal("1000.00"),
        paid_amount=Decimal("600.00"),
        payment_method="Cash",
        created_by_user_id=u.id,
    )
    inv2 = Invoice(
        shop_id=s2.id,
        invoice_number="INV-S2-1",
        customer_id=c2.id,
        customer_name=c2.name,
        customer_phone=c2.phone,
        subtotal=Decimal("500.00"),
        total_amount=Decimal("500.00"),
        paid_amount=Decimal("0.00"),
        payment_method="Credit",
        created_by_user_id=u.id,
    )
    db.session.add_all([inv1, inv2])
    db.session.flush()

    # Valid payment & allocation
    p1 = CustomerPayment(
        shop_id=s1.id,
        payment_number="PAY-001",
        customer_id=c1.id,
        amount=Decimal("400.00"),
        payment_method="UPI",
        notes="Settled balance",
        created_by_user_id=u.id,
    )
    db.session.add(p1)
    db.session.flush()

    a1 = CustomerPaymentAllocation(
        shop_id=s1.id,
        payment_id=p1.id,
        invoice_id=inv1.id,
        allocated_amount=Decimal("400.00"),
    )
    db.session.add(a1)
    db.session.commit()

    assert len(c1.payments) == 1
    assert len(p1.allocations) == 1
    assert len(inv1.payment_allocations) == 1

    # Same payment_number allowed in Shop 2
    p2_other_shop = CustomerPayment(
        shop_id=s2.id,
        payment_number="PAY-001",
        customer_id=c2.id,
        amount=Decimal("200.00"),
        payment_method="Cash",
    )
    db.session.add(p2_other_shop)
    db.session.commit()

    # Duplicate payment_number within Shop 1 rejected
    db.session.add(
        CustomerPayment(
            shop_id=s1.id,
            payment_number="PAY-001",
            customer_id=c1.id,
            amount=Decimal("10.00"),
            payment_method="Cash",
        )
    )
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()

    # Zero/negative payment amount rejected
    for bad_amt in (Decimal("0.00"), Decimal("-5.00")):
        db.session.add(
            CustomerPayment(
                shop_id=s1.id,
                payment_number=f"PAY-BAD-{bad_amt}",
                customer_id=c1.id,
                amount=bad_amt,
                payment_method="Cash",
            )
        )
        with pytest.raises(IntegrityError):
            db.session.flush()
        db.session.rollback()

    # Zero/negative allocated_amount rejected
    for bad_alloc in (Decimal("0.00"), Decimal("-1.00")):
        db.session.add(
            CustomerPaymentAllocation(
                shop_id=s1.id,
                payment_id=p1.id,
                invoice_id=inv1.id,
                allocated_amount=bad_alloc,
            )
        )
        with pytest.raises(IntegrityError):
            db.session.flush()
        db.session.rollback()

    # Cross-shop customer FK rejected
    db.session.add(
        CustomerPayment(
            shop_id=s1.id,
            payment_number="PAY-XSHOP",
            customer_id=c2.id,
            amount=Decimal("50.00"),
            payment_method="Cash",
        )
    )
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()

    # Cross-shop invoice allocation FK rejected
    db.session.add(
        CustomerPaymentAllocation(
            shop_id=s1.id,
            payment_id=p1.id,
            invoice_id=inv2.id,
            allocated_amount=Decimal("50.00"),
        )
    )
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()

    # Duplicate (shop_id, payment_id, invoice_id) allocation rejected
    db.session.add(
        CustomerPaymentAllocation(
            shop_id=s1.id,
            payment_id=p1.id,
            invoice_id=inv1.id,
            allocated_amount=Decimal("10.00"),
        )
    )
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()


def test_payment_ledger_migration_backfill_and_safe_downgrade(tmp_path):
    db_file = tmp_path / "isolated_payment_mig.db"
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "migrations" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    mig_app = create_app(
        "testing",
        config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"},
    )
    with mig_app.app_context():
        # Upgrade to parent revision e4f5a6b7c8d9 and seed historical invoices
        command.upgrade(alembic_cfg, "e4f5a6b7c8d9")
        eng = create_engine(f"sqlite:///{db_file}")

        issued_partial = datetime(2026, 11, 10, 10, 30, 0)
        issued_walkin = datetime(2026, 11, 12, 14, 15, 0)
        issued_credit = datetime(2026, 11, 14, 16, 0, 0)

        with eng.begin() as conn:
            conn.execute(text("INSERT INTO shops (id, name, is_active) VALUES (1, 'Hist Shop', 1)"))
            conn.execute(
                text(
                    "INSERT INTO customers (id, shop_id, name, phone, email, address, gstin, balance, is_active) "
                    "VALUES (10, 1, 'Ramesh Auto', '9999999999', '', '', '', 900.00, 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO invoices (id, shop_id, invoice_number, customer_id, customer_name, customer_phone, "
                    "issued_at, subtotal, discount_amount, tax_amount, total_amount, paid_amount, payment_method, return_status, created_at) "
                    "VALUES "
                    "(101, 1, 'INV-H1', 10, 'Ramesh Auto', '9999999999', :dt1, 1000.00, 0.00, 0.00, 1000.00, 600.00, 'UPI', 'none', :dt1), "
                    "(102, 1, 'INV-H2', NULL, 'Walk-in Customer', '', :dt2, 250.00, 0.00, 0.00, 250.00, 250.00, 'Cash', 'none', :dt2), "
                    "(103, 1, 'INV-H3', 10, 'Ramesh Auto', '9999999999', :dt3, 500.00, 0.00, 0.00, 500.00, 0.00, 'Credit', 'none', :dt3)"
                ),
                {"dt1": issued_partial, "dt2": issued_walkin, "dt3": issued_credit},
            )

        # Upgrade to f5a6b7c8d9e0
        command.upgrade(alembic_cfg, "f5a6b7c8d9e0")

        insp = inspect(eng)
        assert "customer_payments" in insp.get_table_names()
        assert "customer_payment_allocations" in insp.get_table_names()

        with eng.connect() as conn:
            payments = conn.execute(
                text("SELECT id, shop_id, payment_number, customer_id, amount, payment_method, paid_at FROM customer_payments ORDER BY id ASC")
            ).mappings().all()
            allocs = conn.execute(
                text("SELECT shop_id, payment_id, invoice_id, allocated_amount FROM customer_payment_allocations ORDER BY id ASC")
            ).mappings().all()
            bal = conn.execute(text("SELECT balance FROM customers WHERE id = 10")).scalar()
            inv_paid = conn.execute(text("SELECT paid_amount FROM invoices ORDER BY id ASC")).scalars().all()

        # Only the 2 invoices with paid_amount > 0 were backfilled; historical data untouched
        assert len(payments) == 2
        assert len(allocs) == 2
        assert payments[0]["payment_number"] == "PAY-HIST-101"
        assert Decimal(str(payments[0]["amount"])) == Decimal("600.00")
        assert payments[0]["payment_method"] == "UPI"
        assert str(payments[0]["paid_at"]).startswith("2026-11-10")
        assert payments[1]["payment_number"] == "PAY-HIST-102"
        assert payments[1]["customer_id"] is None
        assert Decimal(str(payments[1]["amount"])) == Decimal("250.00")
        assert allocs[0]["invoice_id"] == 101
        assert Decimal(str(allocs[0]["allocated_amount"])) == Decimal("600.00")
        assert allocs[1]["invoice_id"] == 102
        assert Decimal(str(allocs[1]["allocated_amount"])) == Decimal("250.00")
        assert Decimal(str(bal)) == Decimal("900.00")
        assert [Decimal(str(x)) for x in inv_paid] == [Decimal("600.00"), Decimal("250.00"), Decimal("0.00")]

        # Downgrade aborts safely while payment rows exist
        with pytest.raises(RuntimeError, match="Unsafe downgrade aborted"):
            command.downgrade(alembic_cfg, "e4f5a6b7c8d9")

        # Downgrade succeeds once tables are empty
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM customer_payment_allocations"))
            conn.execute(text("DELETE FROM customer_payments"))
        command.downgrade(alembic_cfg, "e4f5a6b7c8d9")
        insp_after = inspect(eng)
        assert "customer_payments" not in insp_after.get_table_names()
        assert "customer_payment_allocations" not in insp_after.get_table_names()
        eng.dispose()
