"""Add shop_id and session_handoff to auth_action_tokens

Revision ID: 3750f055c8ce
Revises: 70bdcba0c928
Create Date: 2026-12-04 00:16:39.396302

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision = '3750f055c8ce'
down_revision = '70bdcba0c928'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('auth_action_tokens', schema=None) as batch_op:
        batch_op.add_column(sa.Column('shop_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=True))
        batch_op.alter_column(
            'purpose',
            existing_type=sa.Enum('email_verify', 'password_reset', 'pre_auth', name='auth_action_purpose_enum'),
            type_=sa.Enum('email_verify', 'password_reset', 'pre_auth', 'session_handoff', name='auth_action_purpose_enum'),
            existing_nullable=False,
        )
        batch_op.create_index('ix_auth_action_tokens_shop', ['shop_id'], unique=False)
        batch_op.create_foreign_key('fk_auth_action_tokens_shop_staff', 'shop_staff', ['shop_id', 'user_id'], ['shop_id', 'user_id'], ondelete='RESTRICT')
        batch_op.create_foreign_key('fk_auth_action_tokens_shop', 'shops', ['shop_id'], ['id'], ondelete='RESTRICT')


def downgrade():
    conn = op.get_bind()
    handoff_count = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM auth_action_tokens "
            "WHERE purpose = 'session_handoff' OR shop_id IS NOT NULL"
        )
    ).scalar() or 0
    if handoff_count > 0:
        raise RuntimeError(
            f"Unsafe downgrade aborted: {handoff_count} auth_action_tokens row(s) "
            "use session_handoff or shop_id and would lose meaning."
        )

    with op.batch_alter_table('auth_action_tokens', schema=None) as batch_op:
        batch_op.drop_constraint('fk_auth_action_tokens_shop', type_='foreignkey')
        batch_op.drop_constraint('fk_auth_action_tokens_shop_staff', type_='foreignkey')
        batch_op.drop_index('ix_auth_action_tokens_shop')
        batch_op.alter_column(
            'purpose',
            existing_type=sa.Enum('email_verify', 'password_reset', 'pre_auth', 'session_handoff', name='auth_action_purpose_enum'),
            type_=sa.Enum('email_verify', 'password_reset', 'pre_auth', name='auth_action_purpose_enum'),
            existing_nullable=False,
        )
        batch_op.drop_column('shop_id')
