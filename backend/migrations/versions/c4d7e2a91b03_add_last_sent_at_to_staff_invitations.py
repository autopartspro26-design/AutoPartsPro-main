"""Add last_sent_at to staff_invitations

Revision ID: c4d7e2a91b03
Revises: 8f2c9a1d4e7b
Create Date: 2026-12-04 19:25:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision = '9c4e1b7a2d3f'
down_revision = '8f2c9a1d4e7b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('staff_invitations', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                'last_sent_at',
                mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'),
                nullable=True,
            )
        )


def downgrade():
    conn = op.get_bind()
    cnt = conn.execute(
        sa.text("SELECT COUNT(*) FROM staff_invitations WHERE last_sent_at IS NOT NULL")
    ).scalar() or 0
    if cnt > 0:
        raise RuntimeError(
            f"Unsafe downgrade aborted: {cnt} staff_invitations row(s) have last_sent_at."
        )
    with op.batch_alter_table('staff_invitations', schema=None) as batch_op:
        batch_op.drop_column('last_sent_at')
