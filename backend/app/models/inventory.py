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


class Purchase(db.Model):
    __tablename__ = "purchases"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "id", name="uq_purchases_shop_id_id"),
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_purchases_shop_legacy"),
        db.UniqueConstraint("shop_id", "purchase_number", name="uq_purchases_shop_number"),
        db.ForeignKeyConstraint(
            ["shop_id", "supplier_id"],
            ["suppliers.shop_id", "suppliers.id"],
            ondelete="RESTRICT",
            name="fk_purchases_shop_supplier",
        ),
        db.Index("ix_purchases_shop_purchased", "shop_id", "purchased_at"),
        db.CheckConstraint("total_amount >= 0", name="ck_purchases_total_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    purchase_number = db.Column(db.String(64), nullable=False)
    supplier_id = db.Column(BigIntUnsigned, nullable=True)
    supplier_name = db.Column(db.String(150), nullable=False)
    purchased_at = db.Column(DateTimeMs, nullable=False, default=utc_now)
    total_amount = db.Column(MoneyType, nullable=False)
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

    shop = db.relationship("Shop", back_populates="purchases", overlaps="purchases,supplier")
    supplier = db.relationship("Supplier", back_populates="purchases", overlaps="shop")
    items = db.relationship(
        "PurchaseItem",
        back_populates="purchase",
        passive_deletes="all",
        overlaps="product,purchase_items,shop",
        lazy="selectin",
    )


class PurchaseItem(db.Model):
    __tablename__ = "purchase_items"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["shop_id", "purchase_id"],
            ["purchases.shop_id", "purchases.id"],
            ondelete="RESTRICT",
            name="fk_purchase_items_shop_purchase",
        ),
        db.ForeignKeyConstraint(
            ["shop_id", "product_id"],
            ["products.shop_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_purchase_items_shop_product",
        ),
        db.CheckConstraint("unit_cost >= 0", name="ck_purchase_items_cost_non_neg"),
        db.CheckConstraint("quantity > 0", name="ck_purchase_items_qty_pos"),
        db.CheckConstraint("line_total >= 0", name="ck_purchase_items_total_non_neg"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    purchase_id = db.Column(BigIntUnsigned, nullable=False)
    product_id = db.Column(BigIntUnsigned, nullable=False)
    product_name_snapshot = db.Column(db.String(200), nullable=False)
    unit_cost = db.Column(MoneyType, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    line_total = db.Column(MoneyType, nullable=False)

    purchase = db.relationship(
        "Purchase",
        back_populates="items",
        overlaps="product,purchase_items,shop",
    )
    product = db.relationship(
        "Product",
        back_populates="purchase_items",
        overlaps="purchase,items,shop",
    )


class StockMovement(db.Model):
    __tablename__ = "stock_movements"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_stock_movements_shop_legacy"),
        db.UniqueConstraint("shop_id", "movement_code", name="uq_stock_movements_shop_code"),
        db.ForeignKeyConstraint(
            ["shop_id", "product_id"],
            ["products.shop_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_stock_movements_shop_product",
        ),
        db.Index("ix_stock_movements_shop_occurred", "shop_id", "occurred_at"),
        db.Index("ix_stock_movements_shop_product_occurred", "shop_id", "product_id", "occurred_at"),
        db.CheckConstraint("quantity <> 0", name="ck_stock_movements_qty_non_zero"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    movement_code = db.Column(db.String(64), nullable=False)
    product_id = db.Column(BigIntUnsigned, nullable=False)
    product_name_snapshot = db.Column(db.String(200), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    movement_kind = db.Column(
        db.Enum(
            "purchase",
            "return",
            "restock",
            "sale",
            "adjustment_in",
            "adjustment_out",
            "initial",
            name="stock_movement_kind_enum",
        ),
        nullable=False,
    )
    reason = db.Column(db.String(255), nullable=False)
    reference_type = db.Column(db.String(40), nullable=True)
    reference_id = db.Column(BigIntUnsigned, nullable=True)
    user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_role = db.Column(db.String(40), nullable=False)
    occurred_at = db.Column(DateTimeMs, nullable=False, default=utc_now)

    shop = db.relationship("Shop", back_populates="stock_movements", overlaps="product,stock_movements")
    product = db.relationship("Product", back_populates="stock_movements", overlaps="shop")
