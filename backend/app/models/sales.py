from decimal import Decimal

from app.extensions import db
from app.models.base import (
    BigIntUnsigned,
    DateTimeMs,
    MYSQL_TABLE_ARGS,
    MoneyType,
    ServerNow,
    utc_now,
)


class Invoice(db.Model):
    __tablename__ = "invoices"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_invoices_shop_id_id"),
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_invoices_shop_legacy"),
        db.UniqueConstraint("shop_id", "invoice_number", name="uq_invoices_shop_number"),
        db.ForeignKeyConstraint(
            ["shop_id", "customer_id"],
            ["customers.shop_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_invoices_shop_customer",
        ),
        db.Index("ix_invoices_shop_issued", "shop_id", "issued_at"),
        db.CheckConstraint("subtotal >= 0", name="ck_invoices_subtotal_non_neg"),
        db.CheckConstraint("discount_amount >= 0", name="ck_invoices_discount_non_neg"),
        db.CheckConstraint("tax_amount >= 0", name="ck_invoices_tax_non_neg"),
        db.CheckConstraint("total_amount >= 0", name="ck_invoices_total_non_neg"),
        db.CheckConstraint(
            "paid_amount >= 0 AND paid_amount <= total_amount",
            name="ck_invoices_paid_bounds",
        ),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    invoice_number = db.Column(db.String(64), nullable=False)
    customer_id = db.Column(BigIntUnsigned, nullable=True)
    customer_name = db.Column(db.String(150), nullable=False, default="Walk-in Customer")
    customer_phone = db.Column(db.String(30), nullable=False, default="")
    issued_at = db.Column(DateTimeMs, nullable=False, default=utc_now)
    subtotal = db.Column(MoneyType, nullable=False)
    discount_amount = db.Column(
        MoneyType,
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    tax_amount = db.Column(
        MoneyType,
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    total_amount = db.Column(MoneyType, nullable=False)
    paid_amount = db.Column(
        MoneyType,
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    payment_method = db.Column(db.String(30), nullable=False, default="Cash")
    return_status = db.Column(
        db.Enum("none", "partial", "full", name="invoice_return_status_enum"),
        nullable=False,
        default="none",
        server_default="none",
    )
    created_by_user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        server_default=ServerNow(),
    )

    shop = db.relationship("Shop", back_populates="invoices", overlaps="customer,invoices")
    customer = db.relationship("Customer", back_populates="invoices", overlaps="shop")
    items = db.relationship(
        "InvoiceItem",
        back_populates="invoice",
        passive_deletes="all",
        overlaps="product,invoice_items,shop",
        lazy="selectin",
    )
    returns = db.relationship(
        "InvoiceReturn",
        back_populates="invoice",
        overlaps="shop",
        lazy="selectin",
    )
    payment_allocations = db.relationship(
        "CustomerPaymentAllocation",
        back_populates="invoice",
        overlaps="shop",
        lazy="selectin",
    )


class InvoiceItem(db.Model):
    __tablename__ = "invoice_items"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_invoice_items_shop_id_id"),
        db.UniqueConstraint("shop_id", "invoice_id", "id", name="uq_invoice_items_shop_inv_id"),
        db.ForeignKeyConstraint(
            ["shop_id", "invoice_id"],
            ["invoices.shop_id", "invoices.id"],
            ondelete="RESTRICT",
            name="fk_invoice_items_shop_invoice",
        ),
        db.ForeignKeyConstraint(
            ["shop_id", "product_id"],
            ["products.shop_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_invoice_items_shop_product",
        ),
        db.CheckConstraint("unit_price >= 0", name="ck_invoice_items_price_non_neg"),
        db.CheckConstraint("quantity > 0", name="ck_invoice_items_qty_pos"),
        db.CheckConstraint("line_total >= 0", name="ck_invoice_items_total_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id = db.Column(BigIntUnsigned, nullable=False)
    product_id = db.Column(BigIntUnsigned, nullable=False)
    product_name_snapshot = db.Column(db.String(200), nullable=False)
    sku_snapshot = db.Column(db.String(80), nullable=False)
    unit_price = db.Column(MoneyType, nullable=False)
    cost_price_snapshot = db.Column(MoneyType, nullable=True)
    quantity = db.Column(db.Integer, nullable=False)
    line_total = db.Column(MoneyType, nullable=False)

    invoice = db.relationship(
        "Invoice",
        back_populates="items",
        overlaps="product,invoice_items,shop",
    )
    product = db.relationship(
        "Product",
        back_populates="invoice_items",
        overlaps="invoice,items,shop",
    )
    return_items = db.relationship(
        "InvoiceReturnItem",
        back_populates="invoice_item",
        overlaps="invoice_return,items,product,return_items",
        lazy="select",
    )


class InvoiceReturn(db.Model):
    __tablename__ = "invoice_returns"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_invoice_returns_shop_id_id"),
        db.UniqueConstraint("shop_id", "invoice_id", "id", name="uq_invoice_returns_shop_inv_id"),
        db.ForeignKeyConstraint(
            ["shop_id", "invoice_id"],
            ["invoices.shop_id", "invoices.id"],
            ondelete="RESTRICT",
            name="fk_invoice_returns_shop_invoice",
        ),
        db.Index("ix_invoice_returns_shop_invoice", "shop_id", "invoice_id"),
        db.CheckConstraint("refund_amount >= 0", name="ck_invoice_returns_refund_non_neg"),
        db.CheckConstraint("balance_adjusted >= 0", name="ck_invoice_returns_balance_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id = db.Column(BigIntUnsigned, nullable=False)
    return_type = db.Column(
        db.Enum("full", "partial", name="invoice_return_type_enum"),
        nullable=False,
        default="full",
    )
    processed_by_user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    refund_amount = db.Column(MoneyType, nullable=False)
    balance_adjusted = db.Column(
        MoneyType,
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    returned_at = db.Column(DateTimeMs, nullable=False, default=utc_now)
    notes = db.Column(db.String(255), nullable=True)

    invoice = db.relationship("Invoice", back_populates="returns", overlaps="shop")
    items = db.relationship(
        "InvoiceReturnItem",
        back_populates="invoice_return",
        passive_deletes="all",
        overlaps="invoice_item,product,return_items",
        lazy="selectin",
    )


class InvoiceReturnItem(db.Model):
    __tablename__ = "invoice_return_items"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["shop_id", "invoice_id", "return_id"],
            ["invoice_returns.shop_id", "invoice_returns.invoice_id", "invoice_returns.id"],
            ondelete="RESTRICT",
            name="fk_invoice_return_items_shop_inv_return",
        ),
        db.ForeignKeyConstraint(
            ["shop_id", "invoice_id", "invoice_item_id"],
            ["invoice_items.shop_id", "invoice_items.invoice_id", "invoice_items.id"],
            ondelete="RESTRICT",
            name="fk_invoice_return_items_shop_inv_item",
        ),
        db.ForeignKeyConstraint(
            ["shop_id", "product_id"],
            ["products.shop_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_invoice_return_items_shop_product",
        ),
        db.CheckConstraint("quantity > 0", name="ck_invoice_return_items_qty_pos"),
        db.CheckConstraint("refund_amount >= 0", name="ck_invoice_return_items_refund_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id = db.Column(BigIntUnsigned, nullable=False)
    return_id = db.Column(BigIntUnsigned, nullable=False)
    invoice_item_id = db.Column(BigIntUnsigned, nullable=False)
    product_id = db.Column(BigIntUnsigned, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    refund_amount = db.Column(MoneyType, nullable=False)

    invoice_return = db.relationship(
        "InvoiceReturn",
        back_populates="items",
        overlaps="invoice_item,product,return_items",
    )
    invoice_item = db.relationship(
        "InvoiceItem",
        back_populates="return_items",
        overlaps="invoice_return,items,product",
    )
    product = db.relationship(
        "Product",
        back_populates="return_items",
        overlaps="invoice_item,invoice_return,items,return_items",
    )


class CustomerPayment(db.Model):
    __tablename__ = "customer_payments"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_customer_payments_shop_id_id"),
        db.UniqueConstraint("shop_id", "payment_number", name="uq_customer_payments_shop_number"),
        db.ForeignKeyConstraint(
            ["shop_id", "customer_id"],
            ["customers.shop_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_customer_payments_shop_customer",
        ),
        db.Index("ix_customer_payments_shop_customer_paid", "shop_id", "customer_id", "paid_at"),
        db.Index("ix_customer_payments_shop_paid_at", "shop_id", "paid_at"),
        db.CheckConstraint("amount > 0", name="ck_customer_payments_amount_pos"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    payment_number = db.Column(db.String(64), nullable=False)
    customer_id = db.Column(BigIntUnsigned, nullable=True)
    amount = db.Column(MoneyType, nullable=False)
    payment_method = db.Column(db.String(30), nullable=False, default="Cash")
    paid_at = db.Column(DateTimeMs, nullable=False, default=utc_now)
    notes = db.Column(db.String(255), nullable=True)
    created_by_user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        server_default=ServerNow(),
    )

    customer = db.relationship(
        "Customer",
        back_populates="payments",
        overlaps="invoices,shop",
    )
    allocations = db.relationship(
        "CustomerPaymentAllocation",
        back_populates="payment",
        passive_deletes="all",
        overlaps="invoice,payment_allocations,shop",
        lazy="selectin",
    )


class CustomerPaymentAllocation(db.Model):
    __tablename__ = "customer_payment_allocations"
    __table_args__ = (
        db.UniqueConstraint(
            "shop_id",
            "payment_id",
            "invoice_id",
            name="uq_cpa_shop_payment_invoice",
        ),
        db.ForeignKeyConstraint(
            ["shop_id", "payment_id"],
            ["customer_payments.shop_id", "customer_payments.id"],
            ondelete="RESTRICT",
            name="fk_cpa_shop_payment",
        ),
        db.ForeignKeyConstraint(
            ["shop_id", "invoice_id"],
            ["invoices.shop_id", "invoices.id"],
            ondelete="RESTRICT",
            name="fk_cpa_shop_invoice",
        ),
        db.Index("ix_cpa_shop_invoice", "shop_id", "invoice_id"),
        db.CheckConstraint("allocated_amount > 0", name="ck_cpa_allocated_amount_pos"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    payment_id = db.Column(BigIntUnsigned, nullable=False)
    invoice_id = db.Column(BigIntUnsigned, nullable=False)
    allocated_amount = db.Column(MoneyType, nullable=False)

    payment = db.relationship(
        "CustomerPayment",
        back_populates="allocations",
        overlaps="invoice,payment_allocations",
    )
    invoice = db.relationship(
        "Invoice",
        back_populates="payment_allocations",
        overlaps="allocations,payment",
    )
