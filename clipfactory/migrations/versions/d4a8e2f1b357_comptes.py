"""comptes

Revision ID: d4a8e2f1b357
Revises: 9b2f6c1d4e70
"""
from alembic import op
import sqlalchemy as sa

revision = 'd4a8e2f1b357'
down_revision = '9b2f6c1d4e70'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'app_user',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('password_hash', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email'),
    )
    op.create_table(
        'user_session',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_table(
        'login_attempt',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_login_attempt_email_at', 'login_attempt', ['email', 'at'])
    op.add_column('video', sa.Column('owner_id', sa.Integer(), nullable=True))
    op.create_foreign_key('video_owner_id_fkey', 'video', 'app_user', ['owner_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('video_owner_id_fkey', 'video', type_='foreignkey')
    op.drop_column('video', 'owner_id')
    op.drop_index('ix_login_attempt_email_at', table_name='login_attempt')
    op.drop_table('login_attempt')
    op.drop_table('user_session')
    op.drop_table('app_user')
