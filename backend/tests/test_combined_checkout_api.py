from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import threading

import pytest
from sqlalchemy import event, func, select

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Customer,
    CustomerPayment,
    CustomerPaymentAllocation,
    Invoice,
    Product,
    Shop,
    ShopStaff,
    StockMovement,
    User,
)
from app.services import create_access_token


@pytest.fixture()
def api_app():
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


def _seed_shop(app, *, tag="cc1"):
    u_owner = User(full_name=f"Owner {tag}", email=f"owner_{tag}@shop.local", password_hash="h", is_active=True, is_verified=True)
    u_admin = User(full_name=f"Admin {tag}", email=f"admin_{tag}@shop.local", password_hash="h", is_active=True, is_verified=True)
    u_bill = User(full_name=f"Biller {tag}", email=f"bill_{tag}@shop.local", password_hash="h", is_active=True, is_verified=True)
    u_view = User(full_name=f"Viewer {tag}", email=f"view_{tag}@shop.local", password_hash="h", is_active=True, is_verified=True)
    db.session.add_all([u_owner, u_admin, u_bill, u_view])
    db.session.flush()

    shop = Shop(name=f"Shop {tag}", owner_user_id=u_owner.id)
    db.session.add(shop)
    db.session.flush()

    db.session.add_all([
        ShopStaff(shop_id=shop.id, user_id=u_owner.id, display_name=u_owner.full_name, role="Shop Owner", is_active=True),
        ShopStaff(shop_id=shop.id, user_id=u_admin.id, display_name=u_admin.full_name, role="Admin", is_active=True),
        ShopStaff(shop_id=shop.id, user_id=u_bill.id, display_name=u_bill.full_name, role="Billing Staff", is_active=True),
        ShopStaff(shop_id=shop.id, user_id=u_view.id, display_name=u_view.full_name, role="Viewer", is_active=True),
    ])
    db.session.commit()

    def _hdr(u):
        tok = create_access_token(user_id=u.id, shop_id=shop.id, token_version=u.token_version)
        return {"Authorization": f"Bearer {tok}"}

    return {
        "shop": shop,
        "owner_h": _hdr(u_owner),
        "admin_h": _hdr(u_admin),
        "billing_h": _hdr(u_bill),
        "viewer_h": _hdr(u_view),
    }


def _create_product(client, headers, *, sku="SKU-CC-1", barcode="BC-CC-1", price="500.00", stock=20):
    res = client.post(
        "/api/products",
        headers=headers,
        json={
            "name": f"Part {sku}",
            "sku": sku,
            "barcode": barcode,
            "cost_price": "250.00",
            "selling_price": price,
            "stock": stock,
        },
    )
    assert res.status_code == 201
    return res.get_json()["product"]


def _create_customer(client, headers, *, name="Buyer One", phone="9000012345"):
    res = client.post("/api/customers", headers=headers, json={"name": name, "phone": phone})
    assert res.status_code == 201
    return res.get_json()["customer"]


def _create_credit_invoice(client, headers, *, customer_id: int, product_id: int, qty: int = 1):
    res = client.post(
        "/api/invoices",
        headers=headers,
        json={
            "customer_id": customer_id,
            "payment_method": "Credit",
            "items": [{"product_id": product_id, "quantity": qty}],
        },
    )
    assert res.status_code == 201
    return res.get_json()["invoice"]


def test_combined_checkout_full_partial_multi_invoice_methods_and_single_payment(api_app):
    client = api_app.test_client()
    s1 = _seed_shop(api_app, tag="cc_main")
    cust = _create_customer(client, s1["owner_h"])

    # Price 338.98 -> +18% GST (61) = 399.98; let's use price 100.00 -> 118.00, and price 500.00 -> 590.00
    p100 = _create_product(client, s1["owner_h"], sku="CC-100", barcode="BC-100", price="100.00", stock=30)
    p500 = _create_product(client, s1["owner_h"], sku="CC-500", barcode="BC-500", price="500.00", stock=30)

    # Create two old Credit invoices: old1 = 118.00, old2 = 236.00 (total old due = 354.00)
    old1 = _create_credit_invoice(client, s1["owner_h"], customer_id=cust["id"], product_id=p100["id"], qty=1)
    old2 = _create_credit_invoice(client, s1["owner_h"], customer_id=cust["id"], product_id=p100["id"], qty=2)
    assert old1["total_amount"] == "118.00"
    assert old2["total_amount"] == "236.00"

    # 1. Partial combined settlement (Cash): settle old1 (118.00) + partial old2 (100.00) + partial new p500 (200.00 of 590.00) = 418.00
    res_partial = client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["billing_h"], "Idempotency-Key": "cc-partial-1"},
        json={
            "customer_id": cust["id"],
            "payment_method": "Cash",
            "total_tendered": "418.00",
            "notes": "Partial combined Cash",
            "items": [{"product_id": p500["id"], "quantity": 1}],
            "old_invoice_allocations": [
                {"invoice_id": old1["id"], "allocated_amount": "118.00"},
                {"invoice_id": old2["id"], "allocated_amount": "100.00"},
            ],
            "new_invoice_allocated_amount": "200.00",
        },
    )
    assert res_partial.status_code == 201
    data_p = res_partial.get_json()
    assert data_p["invoice"]["total_amount"] == "590.00"
    assert data_p["invoice"]["paid_amount"] == "200.00"
    assert data_p["invoice"]["balance_due"] == "390.00"
    assert data_p["invoice"]["payment_status"] == "partial"
    assert "cost_price_snapshot" not in data_p["invoice"]["items"][0]  # Billing Staff omission

    # Confirm EXACTLY ONE CustomerPayment created for 418.00 with 3 allocations (old1, old2, new)
    assert data_p["payment"]["amount"] == "418.00"
    assert data_p["payment"]["payment_method"] == "Cash"
    assert len(data_p["payment"]["allocations"]) == 3
    # Remaining balance: 354.00 + 590.00 - 418.00 = 526.00 (136.00 on old2 + 390.00 on new)
    assert data_p["customer_balance"] == "526.00"

    # 2. Full combined settlement (UPI): settle remaining old2 (136.00) + remaining partial new (390.00) + brand new p100 (118.00) = 644.00
    res_full = client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["admin_h"], "Idempotency-Key": "cc-full-2"},
        json={
            "customer_id": cust["id"],
            "payment_method": "UPI",
            "total_tendered": "644.00",
            "items": [{"product_id": p100["id"], "quantity": 1}],
            "old_invoice_allocations": [
                {"invoice_id": old2["id"], "allocated_amount": "136.00"},
                {"invoice_id": data_p["invoice"]["id"], "allocated_amount": "390.00"},
            ],
            "new_invoice_allocated_amount": "118.00",
        },
    )
    assert res_full.status_code == 201
    data_f = res_full.get_json()
    assert data_f["customer_balance"] == "0.00"
    assert data_f["invoice"]["payment_status"] == "paid"
    assert data_f["payment"]["payment_method"] == "UPI"
    assert len(data_f["payment"]["allocations"]) == 3

    # 3. Card payment with 0.00 allocated to old invoices and full new invoice
    res_card = client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "cc-card-3"},
        json={
            "customer_id": cust["id"],
            "payment_method": "Card",
            "total_tendered": "118.00",
            "items": [{"product_id": p100["id"], "quantity": 1}],
            "old_invoice_allocations": [],
            "new_invoice_allocated_amount": "118.00",
        },
    )
    assert res_card.status_code == 201
    assert res_card.get_json()["payment"]["payment_method"] == "Card"
    assert res_card.get_json()["customer_balance"] == "0.00"

    # Confirm total CustomerPayment rows == 3 (one per combined checkout)
    with api_app.app_context():
        pay_count = db.session.execute(
            select(func.count(CustomerPayment.id)).where(CustomerPayment.customer_id == cust["id"])
        ).scalar_one()
        assert pay_count == 3
        p100_row = db.session.get(Product, p100["id"])
        p500_row = db.session.get(Product, p500["id"])
        assert p100_row.stock == 25  # 30 - 1 - 2 - 1 - 1
        assert p500_row.stock == 29  # 30 - 1


def test_combined_checkout_return_aware_and_validation_permissions_isolation(api_app):
    client = api_app.test_client()
    s1 = _seed_shop(api_app, tag="cc_val1")
    s2 = _seed_shop(api_app, tag="cc_val2")

    cust1 = _create_customer(client, s1["owner_h"], name="Cust 1", phone="9111111111")
    cust2 = _create_customer(client, s1["owner_h"], name="Cust 2", phone="9222222222")
    cust_s2 = _create_customer(client, s2["owner_h"], name="Cust S2", phone="9333333333")

    p1 = _create_product(client, s1["owner_h"], sku="V-1", barcode="BV-1", price="100.00", stock=10)
    p2 = _create_product(client, s2["owner_h"], sku="V-2", barcode="BV-2", price="100.00", stock=10)

    # Create Credit invoice for cust1 with qty 2 (236.00) and return 1 unit (118.00) -> collectible = 118.00
    old_partial_ret = _create_credit_invoice(client, s1["owner_h"], customer_id=cust1["id"], product_id=p1["id"], qty=2)
    r_ret = client.post(
        f"/api/invoices/{old_partial_ret['id']}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": old_partial_ret["items"][0]["id"], "quantity": 1}], "restock": True},
    )
    assert r_ret.status_code == 201

    # Fully returned Credit invoice for cust1
    old_full_ret = _create_credit_invoice(client, s1["owner_h"], customer_id=cust1["id"], product_id=p1["id"], qty=1)
    assert client.post(
        f"/api/invoices/{old_full_ret['id']}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": old_full_ret["items"][0]["id"], "quantity": 1}], "restock": True},
    ).status_code == 201

    # Credit invoice for cust2 and Shop 2
    old_cust2 = _create_credit_invoice(client, s1["owner_h"], customer_id=cust2["id"], product_id=p1["id"], qty=1)
    old_s2 = _create_credit_invoice(client, s2["owner_h"], customer_id=cust_s2["id"], product_id=p2["id"], qty=1)

    # Missing Idempotency-Key -> 400
    assert client.post(
        "/api/invoices/combined-checkout",
        headers=s1["owner_h"],
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "118.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [],
            "new_invoice_allocated_amount": "118.00",
        },
    ).status_code == 400

    # Credit payment method rejected -> 400
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-credit"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Credit",
            "total_tendered": "118.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [],
            "new_invoice_allocated_amount": "118.00",
        },
    ).status_code == 400

    # Invalid allocation sum != total_tendered -> 400
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-sum"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "200.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old_partial_ret["id"], "allocated_amount": "100.00"}],
            "new_invoice_allocated_amount": "50.00",
        },
    ).status_code == 400

    # Old invoice over-allocation (exceeds return-aware 118.00 collectible) -> 409
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-old-over"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "200.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old_partial_ret["id"], "allocated_amount": "150.00"}],
            "new_invoice_allocated_amount": "50.00",
        },
    ).status_code == 409

    # Fully returned old invoice -> 409
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-full-ret"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "118.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old_full_ret["id"], "allocated_amount": "50.00"}],
            "new_invoice_allocated_amount": "68.00",
        },
    ).status_code == 409

    # New invoice over-allocation -> 400
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-new-over"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "200.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [],
            "new_invoice_allocated_amount": "200.00",
        },
    ).status_code == 400

    # Insufficient stock -> 409
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-stock"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "10.00",
            "items": [{"product_id": p1["id"], "quantity": 999}],
            "old_invoice_allocations": [],
            "new_invoice_allocated_amount": "10.00",
        },
    ).status_code == 409

    # Viewer denied -> 403
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["viewer_h"], "Idempotency-Key": "err-viewer"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "118.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [],
            "new_invoice_allocated_amount": "118.00",
        },
    ).status_code == 403

    # Billing Staff discount > 15% default cap -> 403
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["billing_h"], "Idempotency-Key": "err-disc"},
        json={
            "customer_id": cust1["id"],
            "discount_percent": 20,
            "payment_method": "Cash",
            "total_tendered": "94.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [],
            "new_invoice_allocated_amount": "94.00",
        },
    ).status_code == 403

    # Cross-customer old invoice -> 400
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-cross-cust"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "118.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old_cust2["id"], "allocated_amount": "50.00"}],
            "new_invoice_allocated_amount": "68.00",
        },
    ).status_code == 400

    # Cross-shop old invoice -> 404
    assert client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "err-cross-shop"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "118.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old_s2["id"], "allocated_amount": "50.00"}],
            "new_invoice_allocated_amount": "68.00",
        },
    ).status_code == 404

    # Valid return-aware combined checkout settling exact 118.00 on partially returned invoice + 118.00 new -> 201
    ok = client.post(
        "/api/invoices/combined-checkout",
        headers={**s1["owner_h"], "Idempotency-Key": "ok-ret-aware"},
        json={
            "customer_id": cust1["id"],
            "payment_method": "Cash",
            "total_tendered": "236.00",
            "items": [{"product_id": p1["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old_partial_ret["id"], "allocated_amount": "118.00"}],
            "new_invoice_allocated_amount": "118.00",
        },
    )
    assert ok.status_code == 201
    assert ok.get_json()["customer_balance"] == "0.00"


def test_combined_checkout_idempotency_replay_conflict_and_concurrent(tmp_path):
    db_file = tmp_path / "cc_concurrent.sqlite"
    app = create_app("testing", config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    with app.app_context():
        db.create_all()
        s = _seed_shop(app, tag="cc_conc")
        owner_h = s["owner_h"]
        client = app.test_client()
        cust = _create_customer(client, owner_h)
        prod = _create_product(client, owner_h, sku="CONC-1", barcode="BC-CONC-1", price="100.00", stock=10)
        old_inv = _create_credit_invoice(client, owner_h, customer_id=cust["id"], product_id=prod["id"], qty=1)

        payload = {
            "customer_id": cust["id"],
            "payment_method": "Cash",
            "total_tendered": "236.00",
            "items": [{"product_id": prod["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old_inv["id"], "allocated_amount": "118.00"}],
            "new_invoice_allocated_amount": "118.00",
        }

        # Concurrent submissions with the same Idempotency-Key
        barrier = threading.Barrier(2)

        def _worker():
            c = app.test_client()
            barrier.wait()
            return c.post(
                "/api/invoices/combined-checkout",
                headers={**owner_h, "Idempotency-Key": "race-idem-1"},
                json=payload,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            r1, r2 = list(pool.map(lambda _: _worker(), range(2)))

        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses in ([200, 201], [201, 409])

        # Identical replay returns 200 with same invoice and payment
        replay = client.post(
            "/api/invoices/combined-checkout",
            headers={**owner_h, "Idempotency-Key": "race-idem-1"},
            json=payload,
        )
        assert replay.status_code == 200
        assert replay.get_json()["payment"]["payment_number"].startswith("PAY-IDEM-")

        # Same key with DIFFERENT payload -> 409 Conflict
        diff_payload = {
            **payload,
            "payment_method": "UPI",
        }
        conflict = client.post(
            "/api/invoices/combined-checkout",
            headers={**owner_h, "Idempotency-Key": "race-idem-1"},
            json=diff_payload,
        )
        assert conflict.status_code == 409

        # Confirm stock deducted only once for combined checkout (10 - 1 old - 1 combined = 8) and only 1 CustomerPayment
        db.session.remove()
        prod_row = db.session.get(Product, prod["id"])
        assert prod_row.stock == 8
        pay_count = db.session.execute(
            select(func.count(CustomerPayment.id)).where(CustomerPayment.customer_id == cust["id"])
        ).scalar_one()
        assert pay_count == 1


@pytest.mark.parametrize("fail_stage", ["invoice", "stock_movement", "allocation"])
def test_combined_checkout_atomic_rollback_on_mid_transaction_failures(api_app, monkeypatch, fail_stage):
    client = api_app.test_client()
    s = _seed_shop(api_app, tag=f"rb_{fail_stage}")
    cust = _create_customer(client, s["owner_h"])
    prod = _create_product(client, s["owner_h"], sku=f"RB-{fail_stage}", barcode=f"BRB-{fail_stage}", price="100.00", stock=10)
    old_inv = _create_credit_invoice(client, s["owner_h"], customer_id=cust["id"], product_id=prod["id"], qty=1)

    with api_app.app_context():
        before_stock = db.session.get(Product, prod["id"]).stock
        before_balance = db.session.get(Customer, cust["id"]).balance
        before_invoices = db.session.execute(select(func.count(Invoice.id))).scalar_one()
        before_payments = db.session.execute(select(func.count(CustomerPayment.id))).scalar_one()
        before_allocs = db.session.execute(select(func.count(CustomerPaymentAllocation.id))).scalar_one()
        before_moves = db.session.execute(select(func.count(StockMovement.id))).scalar_one()
        before_audits = db.session.execute(select(func.count(AuditLog.id))).scalar_one()

    def _on_before_flush(session, _flush_context, _instances):
        for obj in list(session.new):
            if fail_stage == "invoice" and isinstance(obj, Invoice):
                raise RuntimeError("Simulated invoice flush failure")
            if fail_stage == "stock_movement" and isinstance(obj, StockMovement):
                raise RuntimeError("Simulated stock movement flush failure")
            if fail_stage == "allocation" and isinstance(obj, CustomerPaymentAllocation):
                raise RuntimeError("Simulated allocation flush failure")

    event.listen(db.session, "before_flush", _on_before_flush)
    try:
        resp = client.post(
            "/api/invoices/combined-checkout",
            headers={**s["owner_h"], "Idempotency-Key": f"rb-key-{fail_stage}"},
            json={
                "customer_id": cust["id"],
                "payment_method": "Cash",
                "total_tendered": "236.00",
                "items": [{"product_id": prod["id"], "quantity": 1}],
                "old_invoice_allocations": [{"invoice_id": old_inv["id"], "allocated_amount": "118.00"}],
                "new_invoice_allocated_amount": "118.00",
            },
        )
        assert resp.status_code == 500
    finally:
        event.remove(db.session, "before_flush", _on_before_flush)

    monkeypatch.undo()
    with api_app.app_context():
        assert db.session.get(Product, prod["id"]).stock == before_stock
        assert db.session.get(Customer, cust["id"]).balance == before_balance
        assert db.session.execute(select(func.count(Invoice.id))).scalar_one() == before_invoices
        assert db.session.execute(select(func.count(CustomerPayment.id))).scalar_one() == before_payments
        assert db.session.execute(select(func.count(CustomerPaymentAllocation.id))).scalar_one() == before_allocs
        assert db.session.execute(select(func.count(StockMovement.id))).scalar_one() == before_moves
        assert db.session.execute(select(func.count(AuditLog.id))).scalar_one() == before_audits


def test_combined_checkout_idempotency_fingerprint_variants_and_replay_snapshot(api_app):
    client = api_app.test_client()
    s = _seed_shop(api_app, tag="cc_fp")
    cust = _create_customer(client, s["owner_h"])
    prod = _create_product(client, s["owner_h"], sku="FP-1", barcode="BC-FP-1", price="200.00", stock=20)
    old1 = _create_credit_invoice(client, s["owner_h"], customer_id=cust["id"], product_id=prod["id"], qty=1)  # 236.00
    old2 = _create_credit_invoice(client, s["owner_h"], customer_id=cust["id"], product_id=prod["id"], qty=1)  # 236.00

    base_payload = {
        "customer_id": cust["id"],
        "discount_percent": 0,
        "payment_method": "Cash",
        "total_tendered": "300.00",
        "items": [{"product_id": prod["id"], "quantity": 1}],
        "old_invoice_allocations": [{"invoice_id": old1["id"], "allocated_amount": "200.00"}],
        "new_invoice_allocated_amount": "100.00",
    }

    first = client.post(
        "/api/invoices/combined-checkout",
        headers={**s["owner_h"], "Idempotency-Key": "fp-key-1"},
        json=base_payload,
    )
    assert first.status_code == 201
    first_json = first.get_json()
    # Balance: 472.00 + 236.00 - 300.00 = 408.00
    assert first_json["customer_balance"] == "408.00"

    with api_app.app_context():
        snap_inv_count = db.session.execute(select(func.count(Invoice.id))).scalar_one()
        snap_pay_count = db.session.execute(select(func.count(CustomerPayment.id))).scalar_one()
        snap_alloc_count = db.session.execute(select(func.count(CustomerPaymentAllocation.id))).scalar_one()
        snap_stock = db.session.get(Product, prod["id"]).stock
        snap_balance = db.session.get(Customer, cust["id"]).balance
        snap_old1_paid = db.session.get(Invoice, old1["id"]).paid_amount

    # 1. Same key, changed discount_percent -> 409
    r_disc = client.post(
        "/api/invoices/combined-checkout",
        headers={**s["owner_h"], "Idempotency-Key": "fp-key-1"},
        json={**base_payload, "discount_percent": 10},
    )
    assert r_disc.status_code == 409

    # 2. Same key, changed product quantity -> 409
    r_qty = client.post(
        "/api/invoices/combined-checkout",
        headers={**s["owner_h"], "Idempotency-Key": "fp-key-1"},
        json={**base_payload, "items": [{"product_id": prod["id"], "quantity": 2}]},
    )
    assert r_qty.status_code == 409

    # 3. Same key, changed old-invoice allocation (different old invoice, same total) -> 409
    r_old_alloc = client.post(
        "/api/invoices/combined-checkout",
        headers={**s["owner_h"], "Idempotency-Key": "fp-key-1"},
        json={
            **base_payload,
            "old_invoice_allocations": [{"invoice_id": old2["id"], "allocated_amount": "200.00"}],
        },
    )
    assert r_old_alloc.status_code == 409

    # 4. Same key, changed old/new allocation split (same total_tendered) -> 409
    r_new_alloc = client.post(
        "/api/invoices/combined-checkout",
        headers={**s["owner_h"], "Idempotency-Key": "fp-key-1"},
        json={
            **base_payload,
            "old_invoice_allocations": [{"invoice_id": old1["id"], "allocated_amount": "150.00"}],
            "new_invoice_allocated_amount": "150.00",
        },
    )
    assert r_new_alloc.status_code == 409

    # Verify rejected retries left all counts, stock, and balances completely untouched
    with api_app.app_context():
        assert db.session.execute(select(func.count(Invoice.id))).scalar_one() == snap_inv_count
        assert db.session.execute(select(func.count(CustomerPayment.id))).scalar_one() == snap_pay_count
        assert db.session.execute(select(func.count(CustomerPaymentAllocation.id))).scalar_one() == snap_alloc_count
        assert db.session.get(Product, prod["id"]).stock == snap_stock
        assert db.session.get(Customer, cust["id"]).balance == snap_balance
        assert db.session.get(Invoice, old1["id"]).paid_amount == snap_old1_paid

    # 5. Different key -> 201 independent checkout (balance becomes 408 + 236 - 236 = 408, or let's pay 100 on old2)
    diff_key_res = client.post(
        "/api/invoices/combined-checkout",
        headers={**s["owner_h"], "Idempotency-Key": "fp-key-2"},
        json={
            "customer_id": cust["id"],
            "discount_percent": 0,
            "payment_method": "UPI",
            "total_tendered": "336.00",
            "items": [{"product_id": prod["id"], "quantity": 1}],
            "old_invoice_allocations": [{"invoice_id": old2["id"], "allocated_amount": "100.00"}],
            "new_invoice_allocated_amount": "236.00",
        },
    )
    assert diff_key_res.status_code == 201
    assert diff_key_res.get_json()["customer_balance"] == "308.00"

    # 6. Identical replay of fp-key-1 returns 200 with ORIGINAL snapshot customer_balance (408.00) and no extra stock deduction
    replay = client.post(
        "/api/invoices/combined-checkout",
        headers={**s["owner_h"], "Idempotency-Key": "fp-key-1"},
        json=base_payload,
    )
    assert replay.status_code == 200
    replay_json = replay.get_json()
    assert replay_json["invoice"]["id"] == first_json["invoice"]["id"]
    assert replay_json["payment"]["id"] == first_json["payment"]["id"]
    assert replay_json["customer_balance"] == "408.00"
    assert replay_json["updated_invoices"] == first_json["updated_invoices"]
    with api_app.app_context():
        assert db.session.get(Product, prod["id"]).stock == snap_stock - 1


def _make_immediate_sqlite_app(db_file):
    app = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"timeout": 30, "check_same_thread": False}},
        },
    )
    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _sqlite_pragma(conn, _rec):
            conn.isolation_level = None
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

        @event.listens_for(db.engine, "begin")
        def _sqlite_begin_immediate(conn):
            conn.exec_driver_sql("BEGIN IMMEDIATE")

        db.create_all()
    return app


def test_concurrent_standalone_payment_and_combined_checkout(tmp_path):
    # Note: SQLite with BEGIN IMMEDIATE serializes concurrent writes at the DB-file level
    # rather than MySQL InnoDB row-level FOR UPDATE locks.
    db_file = tmp_path / "cc_vs_pay.sqlite"
    app = _make_immediate_sqlite_app(db_file)
    with app.app_context():
        s = _seed_shop(app, tag="cc_pay")
        owner_h = s["owner_h"]
        client = app.test_client()
        cust = _create_customer(client, owner_h)
        prod = _create_product(client, owner_h, sku="CP-1", barcode="BC-CP-1", price="100.00", stock=10)
        old_inv = _create_credit_invoice(client, owner_h, customer_id=cust["id"], product_id=prod["id"], qty=1)  # 118.00
        cust_id = cust["id"]
        old_inv_id = old_inv["id"]
        prod_id = prod["id"]
        db.session.remove()

    barrier = threading.Barrier(2)

    def _run_standalone():
        c = app.test_client()
        barrier.wait()
        return c.post(
            f"/api/customers/{cust_id}/payments",
            headers={**owner_h, "Idempotency-Key": "standalone-race"},
            json={
                "amount": "118.00",
                "payment_method": "Cash",
                "allocations": [{"invoice_id": old_inv_id, "allocated_amount": "118.00"}],
            },
        )

    def _run_combined():
        c = app.test_client()
        barrier.wait()
        return c.post(
            "/api/invoices/combined-checkout",
            headers={**owner_h, "Idempotency-Key": "combined-race"},
            json={
                "customer_id": cust_id,
                "payment_method": "UPI",
                "total_tendered": "236.00",
                "items": [{"product_id": prod_id, "quantity": 1}],
                "old_invoice_allocations": [{"invoice_id": old_inv_id, "allocated_amount": "118.00"}],
                "new_invoice_allocated_amount": "118.00",
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_pay = pool.submit(_run_standalone)
        f_comb = pool.submit(_run_combined)
        r_pay, r_comb = f_pay.result(), f_comb.result()

    # Exactly one succeeds on old_inv (118.00); the other must reject with 409 (over-allocation)
    assert sorted([r_pay.status_code, r_comb.status_code]) == [201, 409]

    with app.app_context():
        old_row = db.session.get(Invoice, old_inv_id)
        cust_row = db.session.get(Customer, cust_id)
        assert Decimal(old_row.paid_amount) == Decimal("118.00")
        assert Decimal(cust_row.balance) == Decimal("0.00")
        db.session.remove()
        db.drop_all()


def test_concurrent_invoice_return_and_combined_checkout(tmp_path):
    # Note: SQLite with BEGIN IMMEDIATE serializes concurrent writes at the DB-file level
    # rather than MySQL InnoDB row-level FOR UPDATE locks.
    db_file = tmp_path / "cc_vs_ret.sqlite"
    app = _make_immediate_sqlite_app(db_file)
    with app.app_context():
        s = _seed_shop(app, tag="cc_ret")
        owner_h = s["owner_h"]
        client = app.test_client()
        cust = _create_customer(client, owner_h)
        prod = _create_product(client, owner_h, sku="CR-1", barcode="BC-CR-1", price="100.00", stock=10)
        old_inv = _create_credit_invoice(client, owner_h, customer_id=cust["id"], product_id=prod["id"], qty=2)  # 236.00
        cust_id = cust["id"]
        old_inv_id = old_inv["id"]
        old_inv_item_id = old_inv["items"][0]["id"]
        prod_id = prod["id"]
        db.session.remove()

    barrier = threading.Barrier(2)

    def _run_return():
        c = app.test_client()
        barrier.wait()
        return c.post(
            f"/api/invoices/{old_inv_id}/returns",
            headers=owner_h,
            json={"items": [{"invoice_item_id": old_inv_item_id, "quantity": 1}], "restock": True},
        )

    def _run_combined():
        c = app.test_client()
        barrier.wait()
        return c.post(
            "/api/invoices/combined-checkout",
            headers={**owner_h, "Idempotency-Key": "combined-ret-race"},
            json={
                "customer_id": cust_id,
                "payment_method": "Cash",
                "total_tendered": "354.00",
                "items": [{"product_id": prod_id, "quantity": 1}],
                "old_invoice_allocations": [{"invoice_id": old_inv_id, "allocated_amount": "236.00"}],
                "new_invoice_allocated_amount": "118.00",
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_ret = pool.submit(_run_return)
        f_comb = pool.submit(_run_combined)
        r_ret, r_comb = f_ret.result(), f_comb.result()

    # Either: return runs first (201, collectible drops to 118.00) -> combined fails 409;
    # OR combined runs first (201, settles 236.00) -> return runs second (201, refunds 118.00).
    assert r_ret.status_code == 201
    assert r_comb.status_code in (201, 409)

    with app.app_context():
        cust_row = db.session.get(Customer, cust_id)
        assert Decimal(cust_row.balance) >= Decimal("0.00")
        if r_comb.status_code == 409:
            assert Decimal(cust_row.balance) == Decimal("118.00")
        else:
            assert Decimal(cust_row.balance) == Decimal("0.00")
        db.session.remove()
        db.drop_all()
