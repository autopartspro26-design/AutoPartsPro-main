"""Add otp_nonce and failed_attempts to auth_action_tokens

Revision ID: d3e4f5a6b7c8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-15 02:22:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'd3e4f5a6b7c8'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('auth_action_tokens', schema=None) as batch_op:
        batch_op.add_column(sa.Column('otp_nonce', sa.String(length=32), nullable=True))
        batch_op.add_column(
            sa.Column('failed_attempts', sa.Integer(), nullable=False, server_default='0')
        )


def downgrade():
    conn = op.get_bind()
    populated = (
        conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM auth_action_tokens "
                "WHERE otp_nonce IS NOT NULL OR failed_attempts > 0"
            )
        ).scalar()
        or 0
    )
    if populated > 0:
        raise RuntimeError(
            f"Unsafe downgrade aborted: {populated} auth_action_tokens row(s) have OTP state."
        )
    with op.batch_alter_table('auth_action_tokens', schema=None) as batch_op:
        batch_op.drop_column('failed_attempts')
        batch_op.drop_column('otp_nonce')
