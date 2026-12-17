"""Add max_billing_staff_discount_percent to shops

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-12-15 17:10:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'e4f5a6b7c8d9'
down_revision = 'd3e4f5a6b7c8'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('shops', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'max_billing_staff_discount_percent',
                sa.Numeric(precision=5, scale=2),
                nullable=False,
                server_default='15.00',
            )
        )
        batch_op.create_check_constraint(
            'ck_shops_max_billing_staff_discount_pct',
            'max_billing_staff_discount_percent >= 0 AND max_billing_staff_discount_percent <= 100',
        )


def downgrade():
    conn = op.get_bind()
    customized = (
        conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM shops "
                "WHERE max_billing_staff_discount_percent <> 15.00"
            )
        ).scalar()
        or 0
    )
    if customized > 0:
        raise RuntimeError(
            f"Unsafe downgrade aborted: {customized} shop(s) have customized max_billing_staff_discount_percent."
        )
    with op.batch_alter_table('shops', schema=None) as batch_op:
        batch_op.drop_constraint('ck_shops_max_billing_staff_discount_pct', type_='check')
        batch_op.drop_column('max_billing_staff_discount_percent')
