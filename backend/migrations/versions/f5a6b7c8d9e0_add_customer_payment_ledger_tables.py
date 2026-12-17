"""Add customer_payments and customer_payment_allocations tables with historical backfill

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-12-15 17:58:00.000000

Historical-date limitation:
Backfilled CustomerPayment rows for pre-existing invoices with paid_amount > 0
set paid_at = invoice.issued_at because no separate historical payment timestamp
was recorded before this migration.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from app.models.base import ServerNow

# revision identifiers, used by Alembic.
revision = 'f5a6b7c8d9e0'
down_revision = 'e4f5a6b7c8d9'
branch_labels = None
depends_on = None


def upgrade():
    bigint_col = mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite')
    dt_col = mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite')
    money_col = sa.Numeric(precision=12, scale=2)

    op.create_table(
        'customer_payments',
        sa.Column('id', bigint_col, autoincrement=True, nullable=False),
        sa.Column('shop_id', bigint_col, nullable=False),
        sa.Column('payment_number', sa.String(length=64), nullable=False),
        sa.Column('customer_id', bigint_col, nullable=True),
        sa.Column('amount', money_col, nullable=False),
        sa.Column('payment_method', sa.String(length=30), nullable=False, server_default='Cash'),
        sa.Column('paid_at', dt_col, nullable=False),
        sa.Column('notes', sa.String(length=255), nullable=True),
        sa.Column('created_by_user_id', bigint_col, nullable=True),
        sa.Column('created_at', dt_col, server_default=ServerNow(), nullable=False),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(
            ['shop_id', 'customer_id'],
            ['customers.shop_id', 'customers.id'],
            name='fk_customer_payments_shop_customer',
            ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('shop_id', 'id', name='uq_customer_payments_shop_id_id'),
        sa.UniqueConstraint('shop_id', 'payment_number', name='uq_customer_payments_shop_number'),
        sa.CheckConstraint('amount > 0', name='ck_customer_payments_amount_pos'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    op.create_index(
        'ix_customer_payments_shop_customer_paid',
        'customer_payments',
        ['shop_id', 'customer_id', 'paid_at'],
        unique=False,
    )
    op.create_index(
        'ix_customer_payments_shop_paid_at',
        'customer_payments',
        ['shop_id', 'paid_at'],
        unique=False,
    )

    op.create_table(
        'customer_payment_allocations',
        sa.Column('id', bigint_col, autoincrement=True, nullable=False),
        sa.Column('shop_id', bigint_col, nullable=False),
        sa.Column('payment_id', bigint_col, nullable=False),
        sa.Column('invoice_id', bigint_col, nullable=False),
        sa.Column('allocated_amount', money_col, nullable=False),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(
            ['shop_id', 'payment_id'],
            ['customer_payments.shop_id', 'customer_payments.id'],
            name='fk_cpa_shop_payment',
            ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(
            ['shop_id', 'invoice_id'],
            ['invoices.shop_id', 'invoices.id'],
            name='fk_cpa_shop_invoice',
            ondelete='RESTRICT',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('shop_id', 'payment_id', 'invoice_id', name='uq_cpa_shop_payment_invoice'),
        sa.CheckConstraint('allocated_amount > 0', name='ck_cpa_allocated_amount_pos'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    op.create_index(
        'ix_cpa_shop_invoice',
        'customer_payment_allocations',
        ['shop_id', 'invoice_id'],
        unique=False,
    )

    # Backfill historical payment records for existing invoices with paid_amount > 0.
    # Does NOT modify invoices, invoices.paid_amount, or customers.balance.
    conn = op.get_bind()
    payments_tbl = sa.table(
        'customer_payments',
        sa.column('id', bigint_col),
        sa.column('shop_id', bigint_col),
        sa.column('payment_number', sa.String(length=64)),
        sa.column('customer_id', bigint_col),
        sa.column('amount', money_col),
        sa.column('payment_method', sa.String(length=30)),
        sa.column('paid_at', dt_col),
        sa.column('notes', sa.String(length=255)),
        sa.column('created_by_user_id', bigint_col),
        sa.column('created_at', dt_col),
    )
    allocs_tbl = sa.table(
        'customer_payment_allocations',
        sa.column('shop_id', bigint_col),
        sa.column('payment_id', bigint_col),
        sa.column('invoice_id', bigint_col),
        sa.column('allocated_amount', money_col),
    )

    invoices_tbl = sa.table(
        'invoices',
        sa.column('id', bigint_col),
        sa.column('shop_id', bigint_col),
        sa.column('invoice_number', sa.String(length=64)),
        sa.column('customer_id', bigint_col),
        sa.column('paid_amount', money_col),
        sa.column('payment_method', sa.String(length=30)),
        sa.column('issued_at', dt_col),
        sa.column('created_by_user_id', bigint_col),
        sa.column('created_at', dt_col),
    )

    rows = conn.execute(
        sa.select(
            invoices_tbl.c.id,
            invoices_tbl.c.shop_id,
            invoices_tbl.c.invoice_number,
            invoices_tbl.c.customer_id,
            invoices_tbl.c.paid_amount,
            invoices_tbl.c.payment_method,
            invoices_tbl.c.issued_at,
            invoices_tbl.c.created_by_user_id,
            invoices_tbl.c.created_at,
        )
        .where(invoices_tbl.c.paid_amount > 0)
        .order_by(invoices_tbl.c.id.asc())
    ).mappings().all()

    for row in rows:
        res = conn.execute(
            payments_tbl.insert().values(
                shop_id=row['shop_id'],
                payment_number=f"PAY-HIST-{row['id']}",
                customer_id=row['customer_id'],
                amount=row['paid_amount'],
                payment_method=row['payment_method'],
                paid_at=row['issued_at'],
                notes=f"Historical payment backfill for {row['invoice_number']}",
                created_by_user_id=row['created_by_user_id'],
                created_at=row['created_at'],
            )
        )
        payment_id = res.lastrowid
        conn.execute(
            allocs_tbl.insert().values(
                shop_id=row['shop_id'],
                payment_id=payment_id,
                invoice_id=row['id'],
                allocated_amount=row['paid_amount'],
            )
        )


def downgrade():
    conn = op.get_bind()
    alloc_count = conn.execute(sa.text("SELECT COUNT(*) FROM customer_payment_allocations")).scalar() or 0
    pay_count = conn.execute(sa.text("SELECT COUNT(*) FROM customer_payments")).scalar() or 0
    if alloc_count > 0 or pay_count > 0:
        raise RuntimeError(
            f"Unsafe downgrade aborted: {pay_count} customer_payments and "
            f"{alloc_count} customer_payment_allocations row(s) exist and would be lost."
        )
    op.drop_index('ix_cpa_shop_invoice', table_name='customer_payment_allocations')
    op.drop_table('customer_payment_allocations')
    op.drop_index('ix_customer_payments_shop_paid_at', table_name='customer_payments')
    op.drop_index('ix_customer_payments_shop_customer_paid', table_name='customer_payments')
    op.drop_table('customer_payments')
