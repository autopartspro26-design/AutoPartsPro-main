from decimal import Decimal

from app.extensions import db
from app.models.base import (
    BigIntUnsigned,
    DateTimeMs,
    MYSQL_TABLE_ARGS,
    MoneyType,
    ServerNow,
    ServerNowOnUpdate,
    utc_now,
)


class Product(db.Model):
    __tablename__ = "products"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_products_shop_id_id"),
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_products_shop_legacy"),
        db.UniqueConstraint("shop_id", "barcode", name="uq_products_shop_barcode"),
        db.Index("ix_products_shop_sku", "shop_id", "sku"),
        db.CheckConstraint("cost_price >= 0", name="ck_products_cost_non_neg"),
        db.CheckConstraint("selling_price >= 0", name="ck_products_price_non_neg"),
        db.CheckConstraint("stock >= 0", name="ck_products_stock_non_neg"),
        db.CheckConstraint("min_stock >= 0", name="ck_products_min_stock_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    name = db.Column(db.String(200), nullable=False)
    sku = db.Column(db.String(80), nullable=False)
    barcode = db.Column(db.String(80), nullable=False)
    brand = db.Column(db.String(100), nullable=False, default="")
    category = db.Column(db.String(100), nullable=False, default="")
    vehicle_make = db.Column(db.String(100), nullable=False, default="")
    vehicle_model = db.Column(db.String(100), nullable=False, default="")
    vehicle_year = db.Column(db.String(40), nullable=False, default="")
    vehicle_variant = db.Column(db.String(100), nullable=False, default="")
    part_number = db.Column(db.String(100), nullable=False, default="")
    cost_price = db.Column(MoneyType, nullable=False, default=Decimal("0.00"))
    selling_price = db.Column(MoneyType, nullable=False, default=Decimal("0.00"))
    stock = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    min_stock = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    rack_location = db.Column(db.String(60), nullable=False, default="")
    description = db.Column(db.Text, nullable=True)
    image_url = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    created_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        server_default=ServerNow(),
    )
    updated_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=ServerNowOnUpdate(),
    )

    shop = db.relationship("Shop", back_populates="products")
    invoice_items = db.relationship(
        "InvoiceItem",
        back_populates="product",
        overlaps="invoice,items,shop",
        lazy="select",
    )
    purchase_items = db.relationship(
        "PurchaseItem",
        back_populates="product",
        overlaps="purchase,items,shop",
        lazy="select",
    )
    return_items = db.relationship(
        "InvoiceReturnItem",
        back_populates="product",
        overlaps="invoice_item,invoice_return,items,return_items",
        lazy="select",
    )
    stock_movements = db.relationship(
        "StockMovement",
        back_populates="product",
        overlaps="shop",
        lazy="select",
    )


class Customer(db.Model):
    __tablename__ = "customers"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_customers_shop_id_id"),
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_customers_shop_legacy"),
        db.Index("ix_customers_shop_name", "shop_id", "name"),
        db.CheckConstraint("balance >= 0", name="ck_customers_balance_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(30), nullable=False, default="")
    email = db.Column(db.String(150), nullable=False, default="")
    address = db.Column(db.String(255), nullable=False, default="")
    gstin = db.Column(db.String(20), nullable=False, default="")
    balance = db.Column(MoneyType, nullable=False, default=Decimal("0.00"), server_default="0.00")
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    created_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        server_default=ServerNow(),
    )
    updated_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=ServerNowOnUpdate(),
    )

    shop = db.relationship("Shop", back_populates="customers")
    invoices = db.relationship("Invoice", back_populates="customer", overlaps="shop")
    payments = db.relationship(
        "CustomerPayment",
        back_populates="customer",
        overlaps="invoices,shop",
        lazy="select",
    )


class Supplier(db.Model):
    __tablename__ = "suppliers"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_suppliers_shop_id_id"),
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_suppliers_shop_legacy"),
        db.Index("ix_suppliers_shop_name", "shop_id", "name"),
        db.CheckConstraint("balance >= 0", name="ck_suppliers_balance_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(30), nullable=False, default="")
    email = db.Column(db.String(150), nullable=False, default="")
    address = db.Column(db.String(255), nullable=False, default="")
    gstin = db.Column(db.String(20), nullable=False, default="")
    balance = db.Column(MoneyType, nullable=False, default=Decimal("0.00"), server_default="0.00")
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    created_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        server_default=ServerNow(),
    )
    updated_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=ServerNowOnUpdate(),
    )

    shop = db.relationship("Shop", back_populates="suppliers")
    purchases = db.relationship("Purchase", back_populates="supplier", overlaps="shop", lazy="select")
