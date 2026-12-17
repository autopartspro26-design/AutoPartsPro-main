"""Phase B4.1 auth schema and ownership models

Revision ID: 067fe2f387bd
Revises: cc4bd459077a
Create Date: 2026-12-03 23:47:48.966424

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from app.models.base import ServerNow

# revision identifiers, used by Alembic.
revision = '067fe2f387bd'
down_revision = 'cc4bd459077a'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'auth_action_tokens',
        sa.Column('id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
        sa.Column('user_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=False),
        sa.Column('purpose', sa.Enum('email_verify', 'password_reset', 'pre_auth', name='auth_action_purpose_enum'), nullable=False),
        sa.Column('token_hash', sa.CHAR(length=64), nullable=False),
        sa.Column('expires_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=False),
        sa.Column('used_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=True),
        sa.Column('created_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), server_default=ServerNow(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_auth_action_tokens_token_hash'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    with op.batch_alter_table('auth_action_tokens', schema=None) as batch_op:
        batch_op.create_index('ix_auth_action_tokens_lookup', ['purpose', 'used_at', 'expires_at'], unique=False)
        batch_op.create_index('ix_auth_action_tokens_user_purpose', ['user_id', 'purpose'], unique=False)

    op.create_table(
        'refresh_tokens',
        sa.Column('id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
        sa.Column('user_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=False),
        sa.Column('shop_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=False),
        sa.Column('token_hash', sa.CHAR(length=64), nullable=False),
        sa.Column('family_id', sa.CHAR(length=36), nullable=False),
        sa.Column('expires_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=False),
        sa.Column('revoked_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=True),
        sa.Column('replaced_by_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=True),
        sa.Column('user_agent', sa.String(length=255), nullable=True),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('created_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), server_default=ServerNow(), nullable=False),
        sa.ForeignKeyConstraint(['replaced_by_id'], ['refresh_tokens.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_refresh_tokens_token_hash'),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_unicode_ci',
        mysql_engine='InnoDB',
    )
    with op.batch_alter_table('refresh_tokens', schema=None) as batch_op:
        batch_op.create_index('ix_refresh_tokens_expires', ['expires_at'], unique=False)
        batch_op.create_index('ix_refresh_tokens_family', ['family_id'], unique=False)
        batch_op.create_index('ix_refresh_tokens_revoked', ['revoked_at'], unique=False)
        batch_op.create_index('ix_refresh_tokens_user_shop', ['user_id', 'shop_id'], unique=False)

    # 3-step safe ENUM transition for shop_staff.role:
    # 1) Expand enum to include both old and new values
    with op.batch_alter_table('shop_staff', schema=None) as batch_op:
        batch_op.alter_column(
            'role',
            existing_type=sa.Enum('Admin / Owner', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            type_=sa.Enum('Admin / Owner', 'Shop Owner', 'Admin', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            existing_nullable=False,
            existing_server_default='Viewer',
        )

    # 2) Map legacy 'Admin / Owner' -> 'Admin' without auto-promoting anyone to Shop Owner
    op.execute(sa.text("UPDATE shop_staff SET role = 'Admin' WHERE role = 'Admin / Owner'"))

    # 3) Narrow enum to final roles and add active_owner_shop_id generated column + unique constraint
    with op.batch_alter_table('shop_staff', schema=None) as batch_op:
        batch_op.alter_column(
            'role',
            existing_type=sa.Enum('Admin / Owner', 'Shop Owner', 'Admin', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            type_=sa.Enum('Shop Owner', 'Admin', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            existing_nullable=False,
            existing_server_default='Viewer',
        )
        batch_op.add_column(
            sa.Column(
                'active_owner_shop_id',
                mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'),
                sa.Computed("CASE WHEN role = 'Shop Owner' AND is_active = 1 THEN shop_id ELSE NULL END", persisted=True),
                nullable=True,
            )
        )
        batch_op.create_unique_constraint('uq_shop_staff_active_owner', ['active_owner_shop_id'])

    with op.batch_alter_table('shops', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False))
        batch_op.add_column(sa.Column('owner_user_id', mysql.BIGINT(unsigned=True).with_variant(sa.Integer(), 'sqlite'), nullable=True))
        batch_op.create_index('ix_shops_is_active', ['is_active'], unique=False)
        batch_op.create_index('ix_shops_owner_user', ['owner_user_id'], unique=False)
        batch_op.create_foreign_key('fk_shops_owner_user', 'users', ['owner_user_id'], ['id'], ondelete='RESTRICT')

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_verified', sa.Boolean(), server_default=sa.text('false'), nullable=False))
        batch_op.add_column(sa.Column('verified_at', mysql.DATETIME(fsp=3).with_variant(sa.DateTime(), 'sqlite'), nullable=True))
        batch_op.add_column(sa.Column('token_version', mysql.INTEGER(unsigned=True).with_variant(sa.Integer(), 'sqlite'), server_default='1', nullable=False))


def downgrade():
    # Preflight check before any destructive DDL: never silently lose Shop Owner vs Admin distinction
    conn = op.get_bind()
    assigned_owners = conn.execute(sa.text("SELECT COUNT(*) FROM shops WHERE owner_user_id IS NOT NULL")).scalar() or 0
    shop_owner_staff = conn.execute(sa.text("SELECT COUNT(*) FROM shop_staff WHERE role = 'Shop Owner'")).scalar() or 0
    if assigned_owners > 0 or shop_owner_staff > 0:
        raise RuntimeError(
            "Unsafe downgrade aborted: shops with assigned owner_user_id or 'Shop Owner' memberships "
            "cannot be losslessly represented in the pre-B4.1 role schema."
        )

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('token_version')
        batch_op.drop_column('verified_at')
        batch_op.drop_column('is_verified')

    with op.batch_alter_table('shops', schema=None) as batch_op:
        batch_op.drop_constraint('fk_shops_owner_user', type_='foreignkey')
        batch_op.drop_index('ix_shops_owner_user')
        batch_op.drop_index('ix_shops_is_active')
        batch_op.drop_column('owner_user_id')
        batch_op.drop_column('is_active')

    with op.batch_alter_table('shop_staff', schema=None) as batch_op:
        batch_op.drop_constraint('uq_shop_staff_active_owner', type_='unique')
        batch_op.drop_column('active_owner_shop_id')
        batch_op.alter_column(
            'role',
            existing_type=sa.Enum('Shop Owner', 'Admin', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            type_=sa.Enum('Admin / Owner', 'Shop Owner', 'Admin', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            existing_nullable=False,
            existing_server_default='Viewer',
        )

    op.execute(sa.text("UPDATE shop_staff SET role = 'Admin / Owner' WHERE role = 'Admin'"))

    with op.batch_alter_table('shop_staff', schema=None) as batch_op:
        batch_op.alter_column(
            'role',
            existing_type=sa.Enum('Admin / Owner', 'Shop Owner', 'Admin', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            type_=sa.Enum('Admin / Owner', 'Billing Staff', 'Viewer', name='staff_role_enum'),
            existing_nullable=False,
            existing_server_default='Viewer',
        )

    with op.batch_alter_table('refresh_tokens', schema=None) as batch_op:
        batch_op.drop_index('ix_refresh_tokens_user_shop')
        batch_op.drop_index('ix_refresh_tokens_revoked')
        batch_op.drop_index('ix_refresh_tokens_family')
        batch_op.drop_index('ix_refresh_tokens_expires')

    op.drop_table('refresh_tokens')

    with op.batch_alter_table('auth_action_tokens', schema=None) as batch_op:
        batch_op.drop_index('ix_auth_action_tokens_user_purpose')
        batch_op.drop_index('ix_auth_action_tokens_lookup')

    op.drop_table('auth_action_tokens')
