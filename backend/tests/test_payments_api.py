from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import threading

import pytest
from sqlalchemy import event, select

from app import create_app
from app.extensions import db
from app.models import Customer, CustomerPayment, CustomerPaymentAllocation, Invoice, Shop, ShopStaff, User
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


def _seed_shop(app, *, tag="s1"):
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


def _create_product(client, headers, *, sku="SKU-1", barcode="BC-1", price="1000.00", stock=50):
    res = client.post(
        "/api/products",
        headers=headers,
        json={
            "name": f"Part {sku}",
            "sku": sku,
            "barcode": barcode,
            "cost_price": "400.00",
            "selling_price": price,
            "stock": stock,
        },
    )
    assert res.status_code == 201
    return res.get_json()["product"]


def _create_customer(client, headers, *, name="Cust A", phone="9000000001"):
    res = client.post("/api/customers", headers=headers, json={"name": name, "phone": phone})
    assert res.status_code == 201
    return res.get_json()["customer"]


def test_scenarios_a_b_c_d_l_m_and_permissions(api_app):
    client = api_app.test_client()
    s1 = _seed_shop(api_app, tag="a")

    # 1000.00 price with 100% discount? No, GST is 18% on net, so price 1000 => 1180 total.
    # Use price 1000.00 (no GST? Backend adds 18% GST: 1000 * 1.18 = 1180, or price 847.46 => 1000.00!)
    # Let's check: 847.46 * 0.18 = 152.5428 -> rounded to 153 -> 1000.46.
    # Or price 847.00 * 1 = 847 + round(152.46)=152 -> 999.00; price 848.00 -> 848 + round(152.64)=153 -> 1001.00.
    # Use 2 units of 423.73? 847.46. Let's just use price "847.46" -> wait: 847.46 + 153 = 1000.46.
    # Actually 500.00 + 18% = 590.00; 1000.00 + 18% = 1180.00. What about 847.45? 847.45 + 153 = 1000.45.
    # Wait: 847.00? Doesn't matter—test Scenario A with exact invoice total, or price 1000 / 847.46!
    # Even simpler: 1000.00 with 15.254% discount -> wait. Let's use price "847.46" or price "500.00" (total 590.00) or test exact arithmetic!
    p1 = _create_product(client, s1["owner_h"], sku="P1", barcode="B1", price="500.00", stock=50)
    # 2 units * 500 = 1000 subtotal + 180 GST = 1180.00 total; or 1 unit * 500 = 590.00 total.
    # Wait: 1000.00 total can be achieved with 1 unit of 847.50? 847.50 * 0.18 = 152.55 -> round = 153 -> 1000.50.
    # 847.00 + 152 = 999.00. That's because GST is rounded to nearest integer!
    # So we'll verify exact numbers: e.g. 2 units @ 500 => 1180.00, paid 780.00, outstanding 400.00!
    c1 = _create_customer(client, s1["owner_h"], name="Ramesh Motors", phone="9111111111")

    # Scenario A & L: Invoice 1180.00, initially paid 780.00, outstanding 400.00
    r_inv1 = client.post(
        "/api/invoices",
        headers=s1["billing_h"],
        json={
            "customer_id": c1["id"],
            "payment_method": "Cash",
            "paid_amount": "780.00",
            "items": [{"product_id": p1["id"], "quantity": 2}],
        },
    )
    assert r_inv1.status_code == 201
    inv1 = r_inv1.get_json()["invoice"]
    assert inv1["total_amount"] == "1180.00"
    assert inv1["paid_amount"] == "780.00"
    assert inv1["balance_due"] == "400.00"
    assert inv1["payment_status"] == "partial"

    # L: Exactly 1 initial CustomerPayment + 1 allocation created, and balance is 400.00 (not double-adjusted)
    assert client.get(f"/api/customers/{c1['id']}", headers=s1["billing_h"]).get_json()["customer"]["balance"] == "400.00"
    hist_init = client.get(f"/api/customers/{c1['id']}/payments", headers=s1["billing_h"])
    assert hist_init.status_code == 200
    assert hist_init.get_json()["pagination"]["total"] == 1
    assert hist_init.get_json()["items"][0]["amount"] == "780.00"
    assert hist_init.get_json()["items"][0]["allocations"][0]["invoice_id"] == inv1["id"]

    # L (walk-in + Credit): Walk-in Cash creates 1 payment; Credit (0 paid) creates 0 payments
    r_walkin = client.post(
        "/api/invoices",
        headers=s1["billing_h"],
        json={"payment_method": "UPI", "items": [{"product_id": p1["id"], "quantity": 1}]},
    )
    assert r_walkin.status_code == 201
    r_cred = client.post(
        "/api/invoices",
        headers=s1["billing_h"],
        json={"customer_id": c1["id"], "payment_method": "Credit", "items": [{"product_id": p1["id"], "quantity": 1}]},
    )
    assert r_cred.status_code == 201
    inv2 = r_cred.get_json()["invoice"]  # 590.00 unpaid
    with api_app.app_context():
        assert db.session.query(CustomerPayment).filter_by(customer_id=None).count() == 1
        assert db.session.query(CustomerPaymentAllocation).filter_by(invoice_id=inv2["id"]).count() == 0

    # Customer balance is now 400.00 + 590.00 = 990.00
    assert client.get(f"/api/customers/{c1['id']}", headers=s1["billing_h"]).get_json()["customer"]["balance"] == "990.00"

    # Scenario C-partial / Scenario D: Pay 250.00 towards inv1 (400.00 due) -> 150.00 remaining on inv1
    r_p250 = client.post(
        f"/api/customers/{c1['id']}/payments",
        headers=s1["billing_h"],
        json={
            "amount": "250.00",
            "payment_method": "UPI",
            "notes": "Partial settlement",
            "allocations": [{"invoice_id": inv1["id"], "allocated_amount": "250.00"}],
        },
    )
    assert r_p250.status_code == 201
    assert r_p250.get_json()["customer_balance"] == "740.00"
    assert r_p250.get_json()["updated_invoices"][0]["paid_amount"] == "1030.00"
    assert r_p250.get_json()["updated_invoices"][0]["payment_status"] == "partial"

    # Scenario B & D (multi-invoice allocation): Pay 550.00 -> 150.00 settles inv1, 400.00 partially pays inv2
    r_multi = client.post(
        f"/api/customers/{c1['id']}/payments",
        headers=s1["admin_h"],
        json={
            "amount": "550.00",
            "payment_method": "Card",
            "allocations": [
                {"invoice_id": inv1["id"], "allocated_amount": "150.00"},
                {"invoice_id": inv2["id"], "allocated_amount": "400.00"},
            ],
        },
    )
    assert r_multi.status_code == 201
    assert r_multi.get_json()["customer_balance"] == "190.00"
    upd = {u["id"]: u for u in r_multi.get_json()["updated_invoices"]}
    assert upd[inv1["id"]]["payment_status"] == "paid"
    assert upd[inv1["id"]]["paid_amount"] == "1180.00"
    assert upd[inv2["id"]]["payment_status"] == "partial"
    assert upd[inv2["id"]]["paid_amount"] == "400.00"

    # Finish remaining 190.00 on inv2 -> Customer.balance becomes 0.00
    r_final = client.post(
        f"/api/customers/{c1['id']}/payments",
        headers=s1["owner_h"],
        json={
            "amount": "190.00",
            "payment_method": "Cash",
            "allocations": [{"invoice_id": inv2["id"], "allocated_amount": "190.00"}],
        },
    )
    assert r_final.status_code == 201
    assert r_final.get_json()["customer_balance"] == "0.00"
    assert r_final.get_json()["updated_invoices"][0]["payment_status"] == "paid"

    # Permissions: Viewer denied 403 on GET and POST
    assert client.get(f"/api/customers/{c1['id']}/payments", headers=s1["viewer_h"]).status_code == 403
    assert (
        client.post(
            f"/api/customers/{c1['id']}/payments",
            headers=s1["viewer_h"],
            json={"amount": "10.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv2["id"], "allocated_amount": "10.00"}]},
        ).status_code
        == 403
    )

    # Payment history returns all 4 payments for c1 (780 + 250 + 550 + 190)
    hist_final = client.get(f"/api/customers/{c1['id']}/payments?page=1&per_page=10", headers=s1["owner_h"])
    assert hist_final.status_code == 200
    assert hist_final.get_json()["pagination"]["total"] == 4


def test_rejections_cross_customer_cross_shop_idempotency_and_returns(api_app):
    client = api_app.test_client()
    s1 = _seed_shop(api_app, tag="r1")
    s2 = _seed_shop(api_app, tag="r2")

    p1 = _create_product(client, s1["owner_h"], sku="PR1", barcode="BR1", price="500.00", stock=50)
    p2 = _create_product(client, s2["owner_h"], sku="PR2", barcode="BR2", price="500.00", stock=50)

    c1 = _create_customer(client, s1["owner_h"], name="Cust 1", phone="9100000001")
    c2 = _create_customer(client, s1["owner_h"], name="Cust 2", phone="9100000002")
    c_s2 = _create_customer(client, s2["owner_h"], name="Cust S2", phone="9200000001")

    inv_c1 = client.post(
        "/api/invoices",
        headers=s1["owner_h"],
        json={"customer_id": c1["id"], "payment_method": "Credit", "items": [{"product_id": p1["id"], "quantity": 2}]},
    ).get_json()["invoice"]  # 1180.00 unpaid

    inv_c2 = client.post(
        "/api/invoices",
        headers=s1["owner_h"],
        json={"customer_id": c2["id"], "payment_method": "Credit", "items": [{"product_id": p1["id"], "quantity": 1}]},
    ).get_json()["invoice"]  # 590.00 unpaid

    inv_s2 = client.post(
        "/api/invoices",
        headers=s2["owner_h"],
        json={"customer_id": c_s2["id"], "payment_method": "Credit", "items": [{"product_id": p2["id"], "quantity": 1}]},
    ).get_json()["invoice"]

    # E: Reject payment greater than outstanding
    assert (
        client.post(
            f"/api/customers/{c1['id']}/payments",
            headers=s1["owner_h"],
            json={"amount": "1180.01", "payment_method": "Cash", "allocations": [{"invoice_id": inv_c1["id"], "allocated_amount": "1180.01"}]},
        ).status_code
        == 409
    )

    # F: Reject invoice belonging to another customer in same shop
    assert (
        client.post(
            f"/api/customers/{c1['id']}/payments",
            headers=s1["owner_h"],
            json={"amount": "100.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_c2["id"], "allocated_amount": "100.00"}]},
        ).status_code
        == 400
    )

    # G: Reject invoice belonging to another shop (404)
    assert (
        client.post(
            f"/api/customers/{c1['id']}/payments",
            headers=s1["owner_h"],
            json={"amount": "100.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_s2["id"], "allocated_amount": "100.00"}]},
        ).status_code
        == 404
    )

    # I: Reject allocations sum != payment amount
    assert (
        client.post(
            f"/api/customers/{c1['id']}/payments",
            headers=s1["owner_h"],
            json={"amount": "200.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_c1["id"], "allocated_amount": "150.00"}]},
        ).status_code
        == 400
    )

    # H: Reject duplicate submission via Idempotency-Key
    r_idem1 = client.post(
        f"/api/customers/{c1['id']}/payments",
        headers={**s1["owner_h"], "Idempotency-Key": "pay-req-123"},
        json={"amount": "180.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_c1["id"], "allocated_amount": "180.00"}]},
    )
    assert r_idem1.status_code == 201
    r_idem2 = client.post(
        f"/api/customers/{c1['id']}/payments",
        headers={**s1["owner_h"], "Idempotency-Key": "pay-req-123"},
        json={"amount": "180.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_c1["id"], "allocated_amount": "180.00"}]},
    )
    assert r_idem2.status_code == 409
    # Balance is 1180 - 180 = 1000.00 (not 820.00)
    assert client.get(f"/api/customers/{c1['id']}", headers=s1["owner_h"]).get_json()["customer"]["balance"] == "1000.00"

    # J: Return-aware collectible balance
    # Return 1 of the 2 items on inv_c1 (refund 590.00) -> remaining collectible becomes 1000 - 590 = 410.00
    inv1_item_id = inv_c1["items"][0]["id"]
    r_ret = client.post(
        f"/api/invoices/{inv_c1['id']}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": inv1_item_id, "quantity": 1}], "restock": True},
    )
    assert r_ret.status_code == 201
    assert client.get(f"/api/customers/{c1['id']}", headers=s1["owner_h"]).get_json()["customer"]["balance"] == "410.00"

    # Attempting to pay 500.00 (> 410.00 return-adjusted due) is rejected 409
    assert (
        client.post(
            f"/api/customers/{c1['id']}/payments",
            headers=s1["owner_h"],
            json={"amount": "500.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_c1["id"], "allocated_amount": "500.00"}]},
        ).status_code
        == 409
    )

    # Paying exact remaining 410.00 succeeds and settles balance to 0.00
    r_settle = client.post(
        f"/api/customers/{c1['id']}/payments",
        headers=s1["owner_h"],
        json={"amount": "410.00", "payment_method": "UPI", "allocations": [{"invoice_id": inv_c1["id"], "allocated_amount": "410.00"}]},
    )
    assert r_settle.status_code == 201
    assert r_settle.get_json()["customer_balance"] == "0.00"


def test_concurrent_payment_attempts_cannot_overpay(tmp_path):
    db_file = tmp_path / "concurrent_payments.db"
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
        s = _seed_shop(app, tag="conc")
        client = app.test_client()
        p = _create_product(client, s["owner_h"], sku="CONC-1", barcode="BC-C1", price="500.00", stock=10)
        c = _create_customer(client, s["owner_h"], name="Conc Cust", phone="9333333333")
        inv = client.post(
            "/api/invoices",
            headers=s["owner_h"],
            json={"customer_id": c["id"], "payment_method": "Credit", "items": [{"product_id": p["id"], "quantity": 1}]},
        ).get_json()["invoice"]  # 590.00 due
        owner_h = s["owner_h"]
        cust_id = c["id"]
        inv_id = inv["id"]
        db.session.remove()

    barrier = threading.Barrier(2)

    def _worker():
        barrier.wait()
        local_client = app.test_client()
        res = local_client.post(
            f"/api/customers/{cust_id}/payments",
            headers=owner_h,
            json={"amount": "590.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_id, "allocated_amount": "590.00"}]},
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: _worker(), range(2)))

    assert sorted(statuses) == [201, 409]
    with app.app_context():
        assert db.session.get(Customer, cust_id).balance == Decimal("0.00")
        assert db.session.get(Invoice, inv_id).paid_amount == Decimal("590.00")
        db.session.remove()
        db.drop_all()


def test_return_aware_invoice_status_and_balance_due_scenarios(api_app):
    from app.models import InvoiceItem

    client = api_app.test_client()
    s1 = _seed_shop(api_app, tag="ret_stat")
    p = _create_product(client, s1["owner_h"], sku="RS-1", barcode="BC-RS1", price="100.00", stock=100)
    c = _create_customer(client, s1["owner_h"], name="Status Cust", phone="9444444444")

    def _seed_exact_1000_invoice(*, inv_num: str, paid: Decimal) -> tuple[int, int]:
        with api_app.app_context():
            cust = db.session.get(Customer, c["id"])
            cust.balance = (Decimal(cust.balance) + (Decimal("1000.00") - paid)).quantize(Decimal("0.01"))
            inv = Invoice(
                shop_id=s1["shop"].id,
                invoice_number=inv_num,
                customer_id=cust.id,
                customer_name=cust.name,
                customer_phone=cust.phone,
                subtotal=Decimal("1000.00"),
                discount_amount=Decimal("0.00"),
                tax_amount=Decimal("0.00"),
                total_amount=Decimal("1000.00"),
                paid_amount=paid,
                payment_method="Cash" if paid > 0 else "Credit",
                return_status="none",
            )
            db.session.add(inv)
            db.session.flush()
            ii = InvoiceItem(
                shop_id=s1["shop"].id,
                invoice_id=inv.id,
                product_id=p["id"],
                product_name_snapshot="Part RS-1",
                sku_snapshot="RS-1",
                unit_price=Decimal("100.00"),
                cost_price_snapshot=Decimal("40.00"),
                quantity=10,
                line_total=Decimal("1000.00"),
            )
            db.session.add(ii)
            db.session.commit()
            return inv.id, ii.id

    # A & D: Invoice 1000, paid 0, return 300 -> collectible 700, unpaid; then pay 700 -> paid & balance_due 0
    inv_a_id, ii_a_id = _seed_exact_1000_invoice(inv_num="INV-EX-A", paid=Decimal("0.00"))
    assert client.post(
        f"/api/invoices/{inv_a_id}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": ii_a_id, "quantity": 3}], "restock": True},
    ).status_code == 201
    inv_a_after_ret = client.get(f"/api/invoices/{inv_a_id}", headers=s1["owner_h"]).get_json()["invoice"]
    assert inv_a_after_ret["balance_due"] == "700.00"
    assert inv_a_after_ret["payment_status"] == "unpaid"

    r_pay_a = client.post(
        f"/api/customers/{c['id']}/payments",
        headers=s1["owner_h"],
        json={"amount": "700.00", "payment_method": "Cash", "allocations": [{"invoice_id": inv_a_id, "allocated_amount": "700.00"}]},
    )
    assert r_pay_a.status_code == 201
    assert r_pay_a.get_json()["updated_invoices"][0]["balance_due"] == "0.00"
    assert r_pay_a.get_json()["updated_invoices"][0]["payment_status"] == "paid"
    inv_a_settled = client.get(f"/api/invoices/{inv_a_id}", headers=s1["owner_h"]).get_json()["invoice"]
    assert inv_a_settled["balance_due"] == "0.00"
    assert inv_a_settled["payment_status"] == "paid"

    # B: Invoice 1000, paid 600, return 300 -> collectible 100, partial
    inv_b_id, ii_b_id = _seed_exact_1000_invoice(inv_num="INV-EX-B", paid=Decimal("600.00"))
    assert client.post(
        f"/api/invoices/{inv_b_id}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": ii_b_id, "quantity": 3}], "restock": True},
    ).status_code == 201
    inv_b = client.get(f"/api/invoices/{inv_b_id}", headers=s1["owner_h"]).get_json()["invoice"]
    assert inv_b["balance_due"] == "100.00"
    assert inv_b["payment_status"] == "partial"

    # C: Invoice 1000, paid 600, return 700 -> collectible 0, paid
    inv_c_id, ii_c_id = _seed_exact_1000_invoice(inv_num="INV-EX-C", paid=Decimal("600.00"))
    assert client.post(
        f"/api/invoices/{inv_c_id}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": ii_c_id, "quantity": 7}], "restock": True},
    ).status_code == 201
    inv_c = client.get(f"/api/invoices/{inv_c_id}", headers=s1["owner_h"]).get_json()["invoice"]
    assert inv_c["balance_due"] == "0.00"
    assert inv_c["payment_status"] == "paid"

    # E: Multiple partial returns (200 + 200) on Invoice 1000, paid 600 -> collectible 0, paid (no double-subtraction)
    inv_e_id, ii_e_id = _seed_exact_1000_invoice(inv_num="INV-EX-E", paid=Decimal("600.00"))
    assert client.post(
        f"/api/invoices/{inv_e_id}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": ii_e_id, "quantity": 2}], "restock": True},
    ).status_code == 201
    inv_e_mid = client.get(f"/api/invoices/{inv_e_id}", headers=s1["owner_h"]).get_json()["invoice"]
    assert inv_e_mid["balance_due"] == "200.00"
    assert inv_e_mid["payment_status"] == "partial"

    assert client.post(
        f"/api/invoices/{inv_e_id}/returns",
        headers=s1["owner_h"],
        json={"items": [{"invoice_item_id": ii_e_id, "quantity": 2}], "restock": True},
    ).status_code == 201
    inv_e_end = client.get(f"/api/invoices/{inv_e_id}", headers=s1["owner_h"]).get_json()["invoice"]
    assert inv_e_end["balance_due"] == "0.00"
    assert inv_e_end["payment_status"] == "paid"
