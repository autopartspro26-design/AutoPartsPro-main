"""Add is_active to customers and suppliers

Revision ID: a1b2c3d4e5f6
Revises: 9c4e1b7a2d3f
Create Date: 2026-12-04 20:05:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'a1b2c3d4e5f6'
down_revision = '9c4e1b7a2d3f'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'is_active',
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )

    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'is_active',
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )


def downgrade():
    conn = op.get_bind()
    inactive_customers = (
        conn.execute(sa.text("SELECT COUNT(*) FROM customers WHERE is_active = 0")).scalar() or 0
    )
    inactive_suppliers = (
        conn.execute(sa.text("SELECT COUNT(*) FROM suppliers WHERE is_active = 0")).scalar() or 0
    )
    if inactive_customers > 0 or inactive_suppliers > 0:
        raise RuntimeError(
            "Unsafe downgrade aborted: "
            f"{inactive_customers} inactive customer(s) and "
            f"{inactive_suppliers} inactive supplier(s) would lose active/inactive state."
        )

    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.drop_column('is_active')

    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.drop_column('is_active')
