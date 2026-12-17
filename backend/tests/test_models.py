from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import Numeric, event, inspect
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateTable

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Customer,
    Invoice,
    InvoiceItem,
    InvoiceReturn,
    InvoiceReturnItem,
    Product,
    Purchase,
    PurchaseItem,
    Shop,
    ShopStaff,
    SixMonthArchive,
    StockMovement,
    Supplier,
    User,
)

EXPECTED_TABLES = {
    "shops",
    "users",
    "shop_staff",
    "products",
    "customers",
    "suppliers",
    "invoices",
    "invoice_items",
    "invoice_returns",
    "invoice_return_items",
    "purchases",
    "purchase_items",
    "stock_movements",
    "audit_logs",
    "six_month_archives",
}


@pytest.fixture()
def app_ctx():
    app = create_app("testing")
    with app.app_context():
        @event.listens_for(db.engine, "connect")
        def _enable_sqlite_fk(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def test_all_15_models_registered_in_metadata(app_ctx):
    assert len(EXPECTED_TABLES) == 15
    assert EXPECTED_TABLES.issubset(set(db.metadata.tables.keys()))


def test_expected_columns_and_money_decimal_types(app_ctx):
    inspector = inspect(db.engine)
    assert EXPECTED_TABLES.issubset(set(inspector.get_table_names()))

    money_columns = {
        "products": ("cost_price", "selling_price"),
        "customers": ("balance",),
        "suppliers": ("balance",),
        "invoices": ("subtotal", "discount_amount", "tax_amount", "total_amount", "paid_amount"),
        "invoice_items": ("unit_price", "line_total"),
        "invoice_returns": ("refund_amount", "balance_adjusted"),
        "invoice_return_items": ("refund_amount",),
        "purchases": ("total_amount",),
        "purchase_items": ("unit_cost", "line_total"),
    }

    for table_name, cols in money_columns.items():
        table = db.metadata.tables[table_name]
        for col_name in cols:
            col_type = table.c[col_name].type
            assert isinstance(col_type, Numeric), f"{table_name}.{col_name} must be Numeric"
            assert col_type.precision == 12
            assert col_type.scale == 2


def test_audit_logs_and_stock_movements_are_distinct(app_ctx):
    assert StockMovement.__tablename__ == "stock_movements"
    assert AuditLog.__tablename__ == "audit_logs"
    assert StockMovement.__table__ is not AuditLog.__table__
    assert "quantity" in StockMovement.__table__.c
    assert "quantity" not in AuditLog.__table__.c


def test_nullable_staff_account_linking(app_ctx):
    shop = Shop(name="AutoParts Pro")
    db.session.add(shop)
    db.session.flush()

    staff_a = ShopStaff(shop_id=shop.id, user_id=None, display_name="Staff A", role="Billing Staff", is_active=True)
    staff_b = ShopStaff(shop_id=shop.id, user_id=None, display_name="Staff B", role="Viewer", is_active=True)
    db.session.add_all([staff_a, staff_b])
    db.session.commit()

    assert staff_a.user_id is None
    assert staff_b.user_id is None

    user = User(full_name="Staff A", username="staff_a", password_hash=None)
    db.session.add(user)
    db.session.flush()
    staff_a.user_id = user.id
    db.session.commit()

    assert staff_a.user.id == user.id


def test_sku_index_non_unique_and_barcode_unique_per_shop(app_ctx):
    products_table = db.metadata.tables["products"]
    sku_indexes = [idx for idx in products_table.indexes if idx.name == "ix_products_shop_sku"]
    assert len(sku_indexes) == 1
    assert sku_indexes[0].unique is False

    shop1 = Shop(name="Shop 1")
    shop2 = Shop(name="Shop 2")
    db.session.add_all([shop1, shop2])
    db.session.flush()

    # Same SKU allowed in same shop
    p1 = Product(shop_id=shop1.id, name="Pad 1", sku="DUP-SKU", barcode="BC-101")
    p2 = Product(shop_id=shop1.id, name="Pad 2", sku="DUP-SKU", barcode="BC-102")
    # Same barcode allowed in different shop
    p3 = Product(shop_id=shop2.id, name="Pad 3", sku="SKU-3", barcode="BC-101")
    db.session.add_all([p1, p2, p3])
    db.session.commit()

    # Duplicate barcode in same shop rejected
    dup = Product(shop_id=shop1.id, name="Pad Dup", sku="SKU-4", barcode="BC-101")
    db.session.add(dup)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_historical_product_references_use_restrict(app_ctx):
    for table_name in ("invoice_items", "purchase_items", "invoice_return_items", "stock_movements"):
        fks = [
            fk
            for fk in db.metadata.tables[table_name].foreign_keys
            if fk.column.table.name == "products"
        ]
        assert len(fks) == 2
        assert all(fk.ondelete == "RESTRICT" for fk in fks)

    shop = Shop(name="Shop 1")
    db.session.add(shop)
    db.session.flush()
    prod = Product(shop_id=shop.id, name="Filter", sku="SKU-F1", barcode="BC-F1", stock=10)
    db.session.add(prod)
    db.session.flush()

    inv = Invoice(
        shop_id=shop.id,
        invoice_number="INV-1",
        subtotal=Decimal("100.00"),
        total_amount=Decimal("118.00"),
        tax_amount=Decimal("18.00"),
        paid_amount=Decimal("118.00"),
    )
    db.session.add(inv)
    db.session.flush()
    db.session.add(
        InvoiceItem(
            shop_id=shop.id,
            invoice_id=inv.id,
            product_id=prod.id,
            product_name_snapshot=prod.name,
            sku_snapshot=prod.sku,
            unit_price=Decimal("100.00"),
            quantity=1,
            line_total=Decimal("100.00"),
        )
    )
    db.session.commit()

    db.session.delete(prod)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_multiple_returns_per_invoice_supported(app_ctx):
    shop = Shop(name="Shop 1")
    db.session.add(shop)
    db.session.flush()
    prod = Product(shop_id=shop.id, name="Plug", sku="SKU-P1", barcode="BC-P1", stock=10)
    db.session.add(prod)
    db.session.flush()

    inv = Invoice(
        shop_id=shop.id,
        invoice_number="INV-RET-1",
        subtotal=Decimal("200.00"),
        tax_amount=Decimal("36.00"),
        total_amount=Decimal("236.00"),
        paid_amount=Decimal("236.00"),
        return_status="partial",
    )
    db.session.add(inv)
    db.session.flush()
    item = InvoiceItem(
        shop_id=shop.id,
        invoice_id=inv.id,
        product_id=prod.id,
        product_name_snapshot=prod.name,
        sku_snapshot=prod.sku,
        unit_price=Decimal("100.00"),
        quantity=2,
        line_total=Decimal("200.00"),
    )
    db.session.add(item)
    db.session.flush()

    ret1 = InvoiceReturn(shop_id=shop.id, invoice_id=inv.id, return_type="partial", refund_amount=Decimal("118.00"))
    ret2 = InvoiceReturn(shop_id=shop.id, invoice_id=inv.id, return_type="partial", refund_amount=Decimal("118.00"))
    db.session.add_all([ret1, ret2])
    db.session.flush()
    db.session.add_all([
        InvoiceReturnItem(shop_id=shop.id, invoice_id=inv.id, return_id=ret1.id, invoice_item_id=item.id, product_id=prod.id, quantity=1, refund_amount=Decimal("118.00")),
        InvoiceReturnItem(shop_id=shop.id, invoice_id=inv.id, return_id=ret2.id, invoice_item_id=item.id, product_id=prod.id, quantity=1, refund_amount=Decimal("118.00")),
    ])
    db.session.commit()

    assert len(inv.returns) == 2


def test_stock_movement_non_zero_check_constraint(app_ctx):
    table = db.metadata.tables["stock_movements"]
    check_names = {c.name for c in table.constraints if hasattr(c, "sqltext")}
    assert "ck_stock_movements_qty_non_zero" in check_names

    shop = Shop(name="Shop 1")
    db.session.add(shop)
    db.session.flush()
    prod = Product(shop_id=shop.id, name="Belt", sku="SKU-B1", barcode="BC-B1", stock=5)
    db.session.add(prod)
    db.session.flush()

    zero_mov = StockMovement(
        shop_id=shop.id,
        movement_code="MOV-ZERO",
        product_id=prod.id,
        product_name_snapshot=prod.name,
        quantity=0,
        movement_kind="adjustment_in",
        reason="Invalid zero delta",
        actor_role="Admin / Owner",
    )
    db.session.add(zero_mov)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_migrations_are_discoverable():
    migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
    alembic_cfg = AlembicConfig(str(migrations_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(migrations_dir))
    script = ScriptDirectory.from_config(alembic_cfg)
    revisions = list(script.walk_revisions())
    assert len(revisions) >= 11
    assert script.get_current_head() == "f5a6b7c8d9e0"


def test_historical_line_items_cannot_be_cascade_deleted(app_ctx):
    shop = Shop(name="Shop 1")
    db.session.add(shop)
    db.session.flush()
    prod = Product(shop_id=shop.id, name="Spark Plug", sku="SKU-SP1", barcode="BC-SP1", stock=10)
    db.session.add(prod)
    db.session.flush()

    # 1. Invoice cannot be deleted when invoice_items exist
    inv = Invoice(
        shop_id=shop.id,
        invoice_number="INV-LOCK-1",
        subtotal=Decimal("100.00"),
        tax_amount=Decimal("18.00"),
        total_amount=Decimal("118.00"),
        paid_amount=Decimal("118.00"),
    )
    db.session.add(inv)
    db.session.flush()
    inv_item = InvoiceItem(
        shop_id=shop.id,
        invoice_id=inv.id,
        product_id=prod.id,
        product_name_snapshot=prod.name,
        sku_snapshot=prod.sku,
        unit_price=Decimal("100.00"),
        quantity=1,
        line_total=Decimal("100.00"),
    )
    db.session.add(inv_item)
    db.session.commit()

    db.session.delete(inv)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    # 2. Purchase cannot be deleted when purchase_items exist
    pur = Purchase(
        shop_id=shop.id,
        purchase_number="PUR-LOCK-1",
        supplier_name="Supplier A",
        total_amount=Decimal("500.00"),
    )
    db.session.add(pur)
    db.session.flush()
    pur_item = PurchaseItem(
        shop_id=shop.id,
        purchase_id=pur.id,
        product_id=prod.id,
        product_name_snapshot=prod.name,
        unit_cost=Decimal("50.00"),
        quantity=10,
        line_total=Decimal("500.00"),
    )
    db.session.add(pur_item)
    db.session.commit()

    db.session.delete(pur)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    # 3. InvoiceReturn cannot be deleted when invoice_return_items exist
    ret = InvoiceReturn(
        shop_id=shop.id,
        invoice_id=inv.id,
        return_type="full",
        refund_amount=Decimal("118.00"),
    )
    db.session.add(ret)
    db.session.flush()
    ret_item = InvoiceReturnItem(
        shop_id=shop.id,
        invoice_id=inv.id,
        return_id=ret.id,
        invoice_item_id=inv_item.id,
        product_id=prod.id,
        quantity=1,
        refund_amount=Decimal("118.00"),
    )
    db.session.add(ret_item)
    db.session.commit()

    db.session.delete(ret)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_mysql_server_defaults_compile_cleanly(app_ctx):
    dialect = mysql.dialect()

    shops_ddl = str(CreateTable(db.metadata.tables["shops"]).compile(dialect=dialect))
    assert "created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)" in shops_ddl
    assert "updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)" in shops_ddl

    staff_ddl = str(CreateTable(db.metadata.tables["shop_staff"]).compile(dialect=dialect))
    assert "`role` ENUM('Shop Owner','Admin','Billing Staff','Viewer') NOT NULL DEFAULT 'Viewer'" in staff_ddl
    assert "is_active BOOL NOT NULL DEFAULT true" in staff_ddl

    products_ddl = str(CreateTable(db.metadata.tables["products"]).compile(dialect=dialect))
    assert "stock INTEGER NOT NULL DEFAULT '0'" in products_ddl
    assert "min_stock INTEGER NOT NULL DEFAULT '0'" in products_ddl

    invoices_ddl = str(CreateTable(db.metadata.tables["invoices"]).compile(dialect=dialect))
    assert "return_status ENUM('none','partial','full') NOT NULL DEFAULT 'none'" in invoices_ddl


def test_required_financial_fields_have_no_defaults(app_ctx):
    required_money_cols = [
        ("invoices", "subtotal"),
        ("invoices", "total_amount"),
        ("invoice_items", "unit_price"),
        ("invoice_items", "line_total"),
        ("purchases", "total_amount"),
        ("purchase_items", "unit_cost"),
        ("purchase_items", "line_total"),
        ("invoice_returns", "refund_amount"),
        ("invoice_return_items", "refund_amount"),
    ]
    for table_name, col_name in required_money_cols:
        col = db.metadata.tables[table_name].c[col_name]
        assert col.default is None, f"{table_name}.{col_name} must not have an ORM default"
        assert col.server_default is None, f"{table_name}.{col_name} must not have a server_default"


def test_historical_timestamps_preserved_verbatim(app_ctx):
    shop = Shop(name="Shop 1")
    db.session.add(shop)
    db.session.flush()
    prod = Product(shop_id=shop.id, name="Oil Filter", sku="SKU-OF1", barcode="BC-OF1", stock=10)
    db.session.add(prod)
    db.session.flush()

    hist_dt = datetime(2024, 6, 15, 10, 30, 45)
    inv = Invoice(
        shop_id=shop.id,
        invoice_number="INV-HIST-1",
        issued_at=hist_dt,
        subtotal=Decimal("100.00"),
        tax_amount=Decimal("18.00"),
        total_amount=Decimal("118.00"),
        paid_amount=Decimal("118.00"),
    )
    pur = Purchase(
        shop_id=shop.id,
        purchase_number="PUR-HIST-1",
        supplier_name="Vendor X",
        purchased_at=hist_dt,
        total_amount=Decimal("200.00"),
    )
    mov = StockMovement(
        shop_id=shop.id,
        movement_code="MOV-HIST-1",
        product_id=prod.id,
        product_name_snapshot=prod.name,
        quantity=5,
        movement_kind="purchase",
        reason="Historical purchase",
        actor_role="Admin / Owner",
        occurred_at=hist_dt,
    )
    ret = InvoiceReturn(
        shop_id=shop.id,
        invoice_id=1,
        return_type="full",
        refund_amount=Decimal("118.00"),
        returned_at=hist_dt,
    )
    arch = SixMonthArchive(
        shop_id=shop.id,
        archive_code="ARC-2024-H1",
        period_key="2024-H1",
        period_label="Jan-Jun 2024",
        start_date=datetime(2024, 1, 1, 0, 0, 0),
        end_date=datetime(2024, 6, 30, 23, 59, 59),
        archived_at=hist_dt,
        archived_by_role="Admin / Owner",
        record_counts_json={},
        totals_json={},
        invoice_ids_json=[],
        purchase_ids_json=[],
        movement_ids_json=[],
        product_snapshot_json=[],
    )
    db.session.add(inv)
    db.session.flush()
    ret.invoice_id = inv.id
    db.session.add_all([pur, mov, ret, arch])
    db.session.commit()

    assert inv.issued_at == hist_dt
    assert pur.purchased_at == hist_dt
    assert mov.occurred_at == hist_dt
    assert ret.returned_at == hist_dt
    assert arch.archived_at == hist_dt


def test_cross_shop_references_rejected_by_database(app_ctx):
    s1 = Shop(name="Shop 1")
    s2 = Shop(name="Shop 2")
    db.session.add_all([s1, s2])
    db.session.flush()

    p1 = Product(shop_id=s1.id, name="S1 Part", sku="SK1", barcode="BC1", stock=10)
    p2 = Product(shop_id=s2.id, name="S2 Part", sku="SK2", barcode="BC2", stock=10)
    c1 = Customer(shop_id=s1.id, name="S1 Cust")
    sup1 = Supplier(shop_id=s1.id, name="S1 Sup")
    db.session.add_all([p1, p2, c1, sup1])
    db.session.flush()

    inv1 = Invoice(
        shop_id=s1.id,
        invoice_number="INV-S1",
        subtotal=Decimal("100.00"),
        tax_amount=Decimal("18.00"),
        total_amount=Decimal("118.00"),
        paid_amount=Decimal("118.00"),
    )
    inv2 = Invoice(
        shop_id=s2.id,
        invoice_number="INV-S2",
        subtotal=Decimal("100.00"),
        tax_amount=Decimal("18.00"),
        total_amount=Decimal("118.00"),
        paid_amount=Decimal("118.00"),
    )
    db.session.add_all([inv1, inv2])
    db.session.flush()

    ii1 = InvoiceItem(
        shop_id=s1.id,
        invoice_id=inv1.id,
        product_id=p1.id,
        product_name_snapshot="S1 Part",
        sku_snapshot="SK1",
        unit_price=Decimal("100.00"),
        quantity=1,
        line_total=Decimal("100.00"),
    )
    ret1 = InvoiceReturn(
        shop_id=s1.id,
        invoice_id=inv1.id,
        return_type="full",
        refund_amount=Decimal("118.00"),
    )
    pur2 = Purchase(
        shop_id=s2.id,
        purchase_number="PUR-S2",
        supplier_name="S2 Sup",
        total_amount=Decimal("50.00"),
    )
    db.session.add_all([ii1, ret1, pur2])
    db.session.commit()

    cross_cases = [
        # Invoice referencing another shop's customer
        Invoice(
            shop_id=s2.id,
            invoice_number="INV-X1",
            customer_id=c1.id,
            subtotal=Decimal("100.00"),
            tax_amount=Decimal("18.00"),
            total_amount=Decimal("118.00"),
            paid_amount=Decimal("118.00"),
        ),
        # InvoiceItem referencing another shop's invoice
        InvoiceItem(
            shop_id=s2.id,
            invoice_id=inv1.id,
            product_id=p2.id,
            product_name_snapshot="S2 Part",
            sku_snapshot="SK2",
            unit_price=Decimal("100.00"),
            quantity=1,
            line_total=Decimal("100.00"),
        ),
        # InvoiceItem referencing another shop's product
        InvoiceItem(
            shop_id=s2.id,
            invoice_id=inv2.id,
            product_id=p1.id,
            product_name_snapshot="S1 Part",
            sku_snapshot="SK1",
            unit_price=Decimal("100.00"),
            quantity=1,
            line_total=Decimal("100.00"),
        ),
        # InvoiceReturn referencing another shop's invoice
        InvoiceReturn(
            shop_id=s2.id,
            invoice_id=inv1.id,
            return_type="full",
            refund_amount=Decimal("118.00"),
        ),
        # InvoiceReturnItem referencing another shop's return
        InvoiceReturnItem(
            shop_id=s2.id,
            invoice_id=inv1.id,
            return_id=ret1.id,
            invoice_item_id=ii1.id,
            product_id=p2.id,
            quantity=1,
            refund_amount=Decimal("118.00"),
        ),
        # Purchase referencing another shop's supplier
        Purchase(
            shop_id=s2.id,
            purchase_number="PUR-X1",
            supplier_id=sup1.id,
            supplier_name="S1 Sup",
            total_amount=Decimal("50.00"),
        ),
        # PurchaseItem referencing another shop's product
        PurchaseItem(
            shop_id=s2.id,
            purchase_id=pur2.id,
            product_id=p1.id,
            product_name_snapshot="S1 Part",
            unit_cost=Decimal("50.00"),
            quantity=1,
            line_total=Decimal("50.00"),
        ),
        # StockMovement referencing another shop's product
        StockMovement(
            shop_id=s2.id,
            movement_code="MOV-X1",
            product_id=p1.id,
            product_name_snapshot="S1 Part",
            quantity=-1,
            movement_kind="sale",
            reason="Cross-shop test",
            actor_role="Admin / Owner",
        ),
    ]

    for bad_obj in cross_cases:
        db.session.add(bad_obj)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    # Return item referencing another shop's invoice_item (same-shop return, cross-shop invoice_item)
    ret2 = InvoiceReturn(
        shop_id=s2.id,
        invoice_id=inv2.id,
        return_type="full",
        refund_amount=Decimal("118.00"),
    )
    db.session.add(ret2)
    db.session.flush()
    bad_ret_item = InvoiceReturnItem(
        shop_id=s2.id,
        invoice_id=inv2.id,
        return_id=ret2.id,
        invoice_item_id=ii1.id,
        product_id=p2.id,
        quantity=1,
        refund_amount=Decimal("118.00"),
    )
    db.session.add(bad_ret_item)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_same_shop_and_nullable_contacts_work(app_ctx):
    shop = Shop(name="Shop Valid")
    db.session.add(shop)
    db.session.flush()
    prod = Product(shop_id=shop.id, name="Valid Part", sku="VP1", barcode="BC-VP1", stock=10)
    db.session.add(prod)
    db.session.flush()

    walkin_inv = Invoice(
        shop_id=shop.id,
        invoice_number="INV-WALKIN",
        customer_id=None,
        subtotal=Decimal("100.00"),
        tax_amount=Decimal("18.00"),
        total_amount=Decimal("118.00"),
        paid_amount=Decimal("118.00"),
    )
    unlinked_pur = Purchase(
        shop_id=shop.id,
        purchase_number="PUR-UNLINKED",
        supplier_id=None,
        supplier_name="Walk-in Vendor",
        total_amount=Decimal("50.00"),
    )
    db.session.add_all([walkin_inv, unlinked_pur])
    db.session.flush()

    ii = InvoiceItem(
        shop_id=shop.id,
        invoice_id=walkin_inv.id,
        product_id=prod.id,
        product_name_snapshot=prod.name,
        sku_snapshot=prod.sku,
        unit_price=Decimal("100.00"),
        quantity=1,
        line_total=Decimal("100.00"),
    )
    pi = PurchaseItem(
        shop_id=shop.id,
        purchase_id=unlinked_pur.id,
        product_id=prod.id,
        product_name_snapshot=prod.name,
        unit_cost=Decimal("50.00"),
        quantity=1,
        line_total=Decimal("50.00"),
    )
    db.session.add_all([ii, pi])
    db.session.commit()

    assert walkin_inv.customer_id is None
    assert unlinked_pur.supplier_id is None
    assert len(walkin_inv.items) == 1
    assert len(unlinked_pur.items) == 1


def test_mysql_composite_tenant_constraints_compile_cleanly(app_ctx):
    dialect = mysql.dialect()
    checks = {
        "products": ["UNIQUE (shop_id, id)"],
        "customers": ["UNIQUE (shop_id, id)"],
        "suppliers": ["UNIQUE (shop_id, id)"],
        "invoices": ["UNIQUE (shop_id, id)", "FOREIGN KEY(shop_id, customer_id) REFERENCES customers (shop_id, id) ON DELETE RESTRICT"],
        "invoice_items": [
            "UNIQUE (shop_id, id)",
            "UNIQUE (shop_id, invoice_id, id)",
            "FOREIGN KEY(shop_id, invoice_id) REFERENCES invoices (shop_id, id) ON DELETE RESTRICT",
            "FOREIGN KEY(shop_id, product_id) REFERENCES products (shop_id, id) ON DELETE RESTRICT",
        ],
        "invoice_returns": [
            "UNIQUE (shop_id, id)",
            "UNIQUE (shop_id, invoice_id, id)",
            "FOREIGN KEY(shop_id, invoice_id) REFERENCES invoices (shop_id, id) ON DELETE RESTRICT",
        ],
        "invoice_return_items": [
            "FOREIGN KEY(shop_id, invoice_id, return_id) REFERENCES invoice_returns (shop_id, invoice_id, id) ON DELETE RESTRICT",
            "FOREIGN KEY(shop_id, invoice_id, invoice_item_id) REFERENCES invoice_items (shop_id, invoice_id, id) ON DELETE RESTRICT",
            "FOREIGN KEY(shop_id, product_id) REFERENCES products (shop_id, id) ON DELETE RESTRICT",
        ],
        "purchases": ["UNIQUE (shop_id, id)", "FOREIGN KEY(shop_id, supplier_id) REFERENCES suppliers (shop_id, id) ON DELETE RESTRICT"],
        "purchase_items": [
            "FOREIGN KEY(shop_id, purchase_id) REFERENCES purchases (shop_id, id) ON DELETE RESTRICT",
            "FOREIGN KEY(shop_id, product_id) REFERENCES products (shop_id, id) ON DELETE RESTRICT",
        ],
        "stock_movements": ["FOREIGN KEY(shop_id, product_id) REFERENCES products (shop_id, id) ON DELETE RESTRICT"],
    }
    for table_name, expected_clauses in checks.items():
        ddl = str(CreateTable(db.metadata.tables[table_name]).compile(dialect=dialect))
        for clause in expected_clauses:
            assert clause in ddl, f"Missing {clause!r} in {table_name} DDL"


def test_alembic_upgrade_and_downgrade_isolated(tmp_path):
    from alembic import command

    db_file = tmp_path / "isolated_mig.sqlite"
    app = create_app("testing", config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
    with app.app_context():
        alembic_cfg = AlembicConfig(str(migrations_dir / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(migrations_dir))
        command.upgrade(alembic_cfg, "head")
        assert len(inspect(db.engine).get_table_names()) >= 15
        command.downgrade(alembic_cfg, "base")
        remaining = [t for t in inspect(db.engine).get_table_names() if t != "alembic_version"]
        assert remaining == []


def test_return_item_same_shop_cross_invoice_rejected_and_orm_propagation(app_ctx):
    shop = Shop(name="Shop 1")
    db.session.add(shop)
    db.session.flush()
    prod = Product(shop_id=shop.id, name="Clutch Kit", sku="CK1", barcode="BC-CK1", stock=10)
    db.session.add(prod)
    db.session.flush()

    inv_a = Invoice(
        shop_id=shop.id,
        invoice_number="INV-A",
        subtotal=Decimal("100.00"),
        tax_amount=Decimal("18.00"),
        total_amount=Decimal("118.00"),
        paid_amount=Decimal("118.00"),
    )
    inv_b = Invoice(
        shop_id=shop.id,
        invoice_number="INV-B",
        subtotal=Decimal("100.00"),
        tax_amount=Decimal("18.00"),
        total_amount=Decimal("118.00"),
        paid_amount=Decimal("118.00"),
    )
    db.session.add_all([inv_a, inv_b])
    db.session.flush()

    ii_a = InvoiceItem(
        invoice=inv_a,
        product=prod,
        product_name_snapshot=prod.name,
        sku_snapshot=prod.sku,
        unit_price=Decimal("100.00"),
        quantity=1,
        line_total=Decimal("100.00"),
    )
    ii_b = InvoiceItem(
        invoice=inv_b,
        product=prod,
        product_name_snapshot=prod.name,
        sku_snapshot=prod.sku,
        unit_price=Decimal("100.00"),
        quantity=1,
        line_total=Decimal("100.00"),
    )
    ret_a = InvoiceReturn(
        shop_id=shop.id,
        invoice=inv_a,
        return_type="full",
        refund_amount=Decimal("118.00"),
    )
    db.session.add_all([ii_a, ii_b, ret_a])
    db.session.flush()

    # 1. Valid: Return A + item from Invoice A via ORM relationships (propagates shop_id and invoice_id)
    valid_ri = InvoiceReturnItem(
        invoice_return=ret_a,
        invoice_item=ii_a,
        product=prod,
        quantity=1,
        refund_amount=Decimal("118.00"),
    )
    db.session.add(valid_ri)
    db.session.commit()
    assert valid_ri.shop_id == shop.id
    assert valid_ri.invoice_id == inv_a.id

    # 2. Invalid: Return A + item from Invoice B in the SAME shop
    cross_inv_ri = InvoiceReturnItem(
        shop_id=shop.id,
        invoice_id=inv_a.id,
        return_id=ret_a.id,
        invoice_item_id=ii_b.id,
        product_id=prod.id,
        quantity=1,
        refund_amount=Decimal("118.00"),
    )
    db.session.add(cross_inv_ri)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    # 3. Invalid: Return A + item with mismatched explicit invoice_id (inv_b.id)
    mismatched_inv_ri = InvoiceReturnItem(
        shop_id=shop.id,
        invoice_id=inv_b.id,
        return_id=ret_a.id,
        invoice_item_id=ii_b.id,
        product_id=prod.id,
        quantity=1,
        refund_amount=Decimal("118.00"),
    )
    db.session.add(mismatched_inv_ri)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
