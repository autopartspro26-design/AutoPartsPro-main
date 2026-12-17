from decimal import Decimal
from app.extensions import db
from app.models.base import (
    BigIntUnsigned,
    DateTimeMs,
    IntUnsigned,
    MYSQL_TABLE_ARGS,
    ServerNow,
    ServerNowOnUpdate,
    utc_now,
)


class Shop(db.Model):
    __tablename__ = "shops"
    __table_args__ = (
        db.Index("ix_shops_owner_user", "owner_user_id"),
        db.Index("ix_shops_is_active", "is_active"),
        db.CheckConstraint(
            "max_billing_staff_discount_percent >= 0 AND max_billing_staff_discount_percent <= 100",
            name="ck_shops_max_billing_staff_discount_pct",
        ),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    name = db.Column(db.String(150), nullable=False)
    gstin = db.Column(db.String(20), nullable=True)
    address = db.Column(db.String(255), nullable=True)
    phone = db.Column(db.String(30), nullable=True)
    max_billing_staff_discount_percent = db.Column(
        db.Numeric(5, 2),
        nullable=False,
        default=Decimal("15.00"),
        server_default="15.00",
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    owner_user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", name="fk_shops_owner_user", ondelete="RESTRICT"),
        nullable=True,
    )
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

    owner = db.relationship("User", foreign_keys=[owner_user_id], back_populates="owned_shops")
    staff_members = db.relationship("ShopStaff", back_populates="shop", lazy="selectin")
    products = db.relationship("Product", back_populates="shop", lazy="select")
    customers = db.relationship("Customer", back_populates="shop", lazy="select")
    suppliers = db.relationship("Supplier", back_populates="shop", lazy="select")
    invoices = db.relationship(
        "Invoice",
        back_populates="shop",
        overlaps="customer,invoices",
        lazy="select",
    )
    purchases = db.relationship(
        "Purchase",
        back_populates="shop",
        overlaps="purchases,supplier",
        lazy="select",
    )
    stock_movements = db.relationship(
        "StockMovement",
        back_populates="shop",
        overlaps="product,stock_movements",
        lazy="select",
    )
    audit_logs = db.relationship("AuditLog", back_populates="shop", lazy="select")
    six_month_archives = db.relationship("SixMonthArchive", back_populates="shop", lazy="select")
    refresh_tokens = db.relationship("RefreshToken", back_populates="shop", lazy="select")


class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (MYSQL_TABLE_ARGS,)

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    full_name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(80), nullable=True, unique=True)
    email = db.Column(db.String(150), nullable=True, unique=True)
    password_hash = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    is_verified = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    verified_at = db.Column(DateTimeMs, nullable=True)
    token_version = db.Column(IntUnsigned, nullable=False, default=1, server_default="1")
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

    owned_shops = db.relationship(
        "Shop",
        foreign_keys="Shop.owner_user_id",
        back_populates="owner",
        lazy="select",
    )
    staff_memberships = db.relationship("ShopStaff", back_populates="user", lazy="selectin")
    refresh_tokens = db.relationship("RefreshToken", back_populates="user", lazy="select")
    auth_action_tokens = db.relationship("AuthActionToken", back_populates="user", lazy="select")


class ShopStaff(db.Model):
    __tablename__ = "shop_staff"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "user_id", name="uq_shop_staff_shop_user"),
        db.UniqueConstraint("active_owner_shop_id", name="uq_shop_staff_active_owner"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    display_name = db.Column(db.String(120), nullable=False)
    role = db.Column(
        db.Enum("Shop Owner", "Admin", "Billing Staff", "Viewer", name="staff_role_enum"),
        nullable=False,
        default="Viewer",
        server_default="Viewer",
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    active_owner_shop_id = db.Column(
        BigIntUnsigned,
        db.Computed(
            "CASE WHEN role = 'Shop Owner' AND is_active = 1 THEN shop_id ELSE NULL END",
            persisted=True,
        ),
        nullable=True,
    )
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

    shop = db.relationship("Shop", back_populates="staff_members")
    user = db.relationship("User", back_populates="staff_memberships")


class StaffInvitation(db.Model):
    __tablename__ = "staff_invitations"
    __table_args__ = (
        db.UniqueConstraint("token_hash", name="uq_staff_invitations_token_hash"),
        db.Index("ix_staff_invitations_shop_email", "shop_id", "invited_email"),
        db.Index(
            "ix_staff_invitations_shop_status",
            "shop_id",
            "accepted_at",
            "revoked_at",
            "expires_at",
        ),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", name="fk_staff_invitations_shop", ondelete="RESTRICT"),
        nullable=False,
    )
    invited_email = db.Column(db.String(150), nullable=False)
    invited_name = db.Column(db.String(120), nullable=False)
    role = db.Column(
        db.Enum("Admin", "Billing Staff", "Viewer", name="staff_invite_role_enum"),
        nullable=False,
    )
    token_hash = db.Column(db.CHAR(64), nullable=False)
    invited_by_user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", name="fk_staff_invitations_invited_by", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at = db.Column(DateTimeMs, nullable=False)
    last_sent_at = db.Column(DateTimeMs, nullable=True)
    accepted_at = db.Column(DateTimeMs, nullable=True)
    revoked_at = db.Column(DateTimeMs, nullable=True)
    accepted_by_user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", name="fk_staff_invitations_accepted_by", ondelete="SET NULL"),
        nullable=True,
    )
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

    shop = db.relationship("Shop")
