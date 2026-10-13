"""publication sur TikTok : comptes reliés (jetons chiffrés) et publications, immédiates ou programmées

Revision ID: c4e6a8b0d2f4
Revises: b8d0f2a4c6e8
"""
import sqlalchemy as sa
from alembic import op

revision = 'c4e6a8b0d2f4'
down_revision = 'b8d0f2a4c6e8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'social_account',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('app_user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('platform', sa.String(20), nullable=False),
        sa.Column('external_id', sa.String(255), nullable=False),
        sa.Column('display_name', sa.String(100), nullable=False),
        sa.Column('avatar', sa.Text()),
        sa.Column('access_token', sa.Text(), nullable=False),
        sa.Column('refresh_token', sa.Text(), nullable=False),
        sa.Column('access_expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('refresh_expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('scopes', sa.Text(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('user_id', 'platform'),
    )
    op.create_index('ix_social_account_user_id', 'social_account', ['user_id'])
    op.create_table(
        'social_post',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('app_user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('clip_id', sa.Integer(), sa.ForeignKey('clip.id', ondelete='CASCADE'), nullable=False),
        sa.Column('account_id', sa.Integer(), sa.ForeignKey('social_account.id', ondelete='SET NULL')),
        sa.Column('platform', sa.String(20), nullable=False),
        sa.Column('mode', sa.String(10), nullable=False),
        sa.Column('caption', sa.Text(), nullable=False),
        sa.Column('privacy', sa.String(30)),
        sa.Column('allow_comment', sa.Boolean(), nullable=False),
        sa.Column('allow_duet', sa.Boolean(), nullable=False),
        sa.Column('allow_stitch', sa.Boolean(), nullable=False),
        sa.Column('brand_organic', sa.Boolean(), nullable=False),
        sa.Column('brand_content', sa.Boolean(), nullable=False),
        sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('scheduled', sa.Boolean(), nullable=False),
        sa.Column('state', sa.String(20), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('publish_id', sa.String(64)),
        sa.Column('post_id', sa.String(64)),
        sa.Column('error', sa.Text()),
        sa.Column('locked_until', sa.DateTime(timezone=True)),
        sa.Column('next_check_at', sa.DateTime(timezone=True)),
        sa.Column('processing_since', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_social_post_user_id', 'social_post', ['user_id'])
    op.create_index('ix_social_post_clip_id', 'social_post', ['clip_id'])
    op.create_index('ix_social_post_due', 'social_post', ['state', 'scheduled_at'])


def downgrade() -> None:
    op.drop_table('social_post')
    op.drop_table('social_account')
