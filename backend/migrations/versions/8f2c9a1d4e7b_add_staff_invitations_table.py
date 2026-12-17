"""Add staff_invitations table for Phase B5.1B

Revision ID: 8f2c9a1d4e7b
Revises: 3750f055c8ce
Create Date: 2026-12-04 19:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from app.models.base import ServerNow, ServerNowOnUpdate

# revision identifiers, used by Alembic.
revision = '8f2c9a1d4e7b'
down_revision = '3750f055c8ce'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'staff_invitations',
        sa.Column('id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
        sa.Column('shop_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=False),
        sa.Column('invited_email', sa.String(length=150), nullable=False),
        sa.Column('invited_name', sa.String(length=120), nullable=False),
        sa.Column('role', sa.Enum('Admin', 'Billing Staff', 'Viewer', name='staff_invite_role_enum'), nullable=False),
        sa.Column('token_hash', sa.CHAR(length=64), nullable=False),
        sa.Column('invited_by_user_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=True),
        sa.Column('expires_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=False),
        sa.Column('accepted_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=True),
        sa.Column('revoked_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=True),
        sa.Column('accepted_by_user_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=True),
        sa.Column('created_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), server_default=ServerNow(), nullable=False),
        sa.Column('updated_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), server_default=ServerNowOnUpdate(), nullable=False),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name='fk_staff_invitations_shop', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['invited_by_user_id'], ['users.id'], name='fk_staff_invitations_invited_by', ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['accepted_by_user_id'], ['users.id'], name='fk_staff_invitations_accepted_by', ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_staff_invitations_token_hash'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    op.create_index('ix_staff_invitations_shop_email', 'staff_invitations', ['shop_id', 'invited_email'], unique=False)
    op.create_index('ix_staff_invitations_shop_status', 'staff_invitations', ['shop_id', 'accepted_at', 'revoked_at', 'expires_at'], unique=False)


def downgrade():
    conn = op.get_bind()
    inv_count = conn.execute(sa.text("SELECT COUNT(*) FROM staff_invitations")).scalar() or 0
    if inv_count > 0:
        raise RuntimeError(
            f"Unsafe downgrade aborted: {inv_count} staff_invitations row(s) exist and would be lost."
        )
    op.drop_index('ix_staff_invitations_shop_status', table_name='staff_invitations')
    op.drop_index('ix_staff_invitations_shop_email', table_name='staff_invitations')
    op.drop_table('staff_invitations')
