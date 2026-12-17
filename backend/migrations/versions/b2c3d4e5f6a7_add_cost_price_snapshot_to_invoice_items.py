"""Add cost_price_snapshot to invoice_items

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-09 22:18:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'b2c3d4e5f6a7'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('invoice_items', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('cost_price_snapshot', sa.Numeric(12, 2), nullable=True)
        )


def downgrade():
    conn = op.get_bind()
    populated = (
        conn.execute(
            sa.text("SELECT COUNT(*) FROM invoice_items WHERE cost_price_snapshot IS NOT NULL")
        ).scalar()
        or 0
    )
    if populated > 0:
        raise RuntimeError(
            f"Unsafe downgrade aborted: {populated} invoice_items row(s) have cost_price_snapshot."
        )

    with op.batch_alter_table('invoice_items', schema=None) as batch_op:
        batch_op.drop_column('cost_price_snapshot')
