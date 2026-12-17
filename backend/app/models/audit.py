from app.extensions import db
from app.models.base import BigIntUnsigned, DateTimeMs, MYSQL_TABLE_ARGS, utc_now


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_audit_logs_shop_legacy"),
        db.Index("ix_audit_logs_shop_occurred", "shop_id", "occurred_at"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    event_type = db.Column(db.String(60), nullable=False)
    entity_type = db.Column(db.String(40), nullable=False)
    entity_id = db.Column(BigIntUnsigned, nullable=True)
    entity_label = db.Column(db.String(200), nullable=False)
    summary = db.Column(db.String(255), nullable=False)
    details_json = db.Column(db.JSON, nullable=True)
    user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_role = db.Column(db.String(40), nullable=False)
    occurred_at = db.Column(DateTimeMs, nullable=False, default=utc_now)

    shop = db.relationship("Shop", back_populates="audit_logs")


class SixMonthArchive(db.Model):
    __tablename__ = "six_month_archives"
    __table_args__ = (
        db.UniqueConstraint("shop_id", "legacy_id", name="uq_archives_shop_legacy"),
        db.UniqueConstraint("shop_id", "archive_code", name="uq_archives_shop_code"),
        db.UniqueConstraint("shop_id", "period_key", name="uq_archives_shop_period"),
        MYSQL_TABLE_ARGS,
    )

    id = db.Column(BigIntUnsigned, primary_key=True, autoincrement=True)
    shop_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("shops.id", ondelete="RESTRICT"),
        nullable=False,
    )
    legacy_id = db.Column(db.String(64), nullable=True)
    archive_code = db.Column(db.String(64), nullable=False)
    period_key = db.Column(db.String(16), nullable=False)
    period_label = db.Column(db.String(80), nullable=False)
    start_date = db.Column(DateTimeMs, nullable=False)
    end_date = db.Column(DateTimeMs, nullable=False)
    archived_at = db.Column(DateTimeMs, nullable=False, default=utc_now)
    archived_by_user_id = db.Column(
        BigIntUnsigned,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    archived_by_role = db.Column(db.String(40), nullable=False)
    pdf_initiated_at = db.Column(DateTimeMs, nullable=True)
    backup_initiated_at = db.Column(DateTimeMs, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    record_counts_json = db.Column(db.JSON, nullable=False)
    totals_json = db.Column(db.JSON, nullable=False)
    invoice_ids_json = db.Column(db.JSON, nullable=False)
    purchase_ids_json = db.Column(db.JSON, nullable=False)
    movement_ids_json = db.Column(db.JSON, nullable=False)
    product_snapshot_json = db.Column(db.JSON, nullable=False)

    shop = db.relationship("Shop", back_populates="six_month_archives")
