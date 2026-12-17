from app.extensions import db
from app.models.base import BigIntUnsigned, DateTimeMs, MYSQL_TABLE_ARGS, ServerNow, utc_now


class RefreshToken(db.Model):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        db.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
        db.ForeignKeyConstraint(
            ["shop_id", "user_id"],
            ["shop_staff.shop_id", "shop_staff.user_id"],
            ondelete="RESTRICT",
            name="fk_refresh_tokens_shop_staff",
        ),
        db.Index("ix_refresh_tokens_user_shop", "user_id", "shop_id"),
        db.Index("ix_refresh_tokens_family", "family_id"),
        db.Index("ix_refresh_tokens_expires", "expires_at"),
        db.Index("ix_refresh_tokens_revoked", "revoked_at"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    token_hash = db.Column(db.CHAR(64), nullable=False)
    family_id = db.Column(db.CHAR(36), nullable=False)
    expires_at = db.Column(DateTimeMs, nullable=False)
    revoked_at = db.Column(DateTimeMs, nullable=True)
    replaced_by_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("refresh_tokens.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_agent = db.Column(db.String(255), nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    created_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        server_default=ServerNow(),
    )

    user = db.relationship("User", back_populates="refresh_tokens")
    shop = db.relationship("Shop", back_populates="refresh_tokens")
    replaced_by = db.relationship(
        "RefreshToken",
        remote_side=[id],
        foreign_keys=[replaced_by_id],
        uselist=False,
    )


class AuthActionToken(db.Model):
    __tablename__ = "auth_action_tokens"
    __table_args__ = (
        db.UniqueConstraint("token_hash", name="uq_auth_action_tokens_token_hash"),
        db.ForeignKeyConstraint(
            ["shop_id", "user_id"],
            ["shop_staff.shop_id", "shop_staff.user_id"],
            ondelete="RESTRICT",
            name="fk_auth_action_tokens_shop_staff",
        ),
        db.Index("ix_auth_action_tokens_user_purpose", "user_id", "purpose"),
        db.Index("ix_auth_action_tokens_lookup", "purpose", "used_at", "expires_at"),
        db.Index("ix_auth_action_tokens_shop", "shop_id"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", name="fk_auth_action_tokens_shop", ondelete="RESTRICT"),
        nullable=True,
    )
    purpose = db.Column(
        db.Enum(
            "email_verify",
            "password_reset",
            "pre_auth",
            "session_handoff",
            name="auth_action_purpose_enum",
        ),
        nullable=False,
    )
    token_hash = db.Column(db.CHAR(64), nullable=False)
    otp_nonce = db.Column(db.String(32), nullable=True)
    failed_attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    expires_at = db.Column(DateTimeMs, nullable=False)
    used_at = db.Column(DateTimeMs, nullable=True)
    created_at = db.Column(
        DateTimeMs,
        nullable=False,
        default=utc_now,
        server_default=ServerNow(),
    )

    user = db.relationship("User", back_populates="auth_action_tokens")
