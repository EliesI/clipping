"""agent du compte Clipy.fr : rediffusions suivies et analysées par tranches (table agent_vod), passe sans échéance

Revision ID: f7b9c1d3e5a7
Revises: e6a8b0c2d4f6
"""
import sqlalchemy as sa
from alembic import op

revision = 'f7b9c1d3e5a7'
down_revision = 'e6a8b0c2d4f6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('agent_run', 'deadline_at', existing_type=sa.DateTime(timezone=True), nullable=True)
    op.create_table(
        'agent_vod',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('url', sa.Text(), nullable=False, unique=True),
        sa.Column('streamer', sa.String(64), nullable=False),
        sa.Column('lang', sa.String(8), nullable=False),
        sa.Column('title', sa.Text()),
        sa.Column('duration_s', sa.Float(), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True)),
        sa.Column('span_start_s', sa.Float(), nullable=False),
        sa.Column('span_end_s', sa.Float(), nullable=False),
        sa.Column('cursor_s', sa.Float(), nullable=False),
        sa.Column('done', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('failures', sa.Integer(), server_default='0', nullable=False),
        sa.Column('abandoned', sa.Text()),
        sa.Column('chunk_video_id', sa.Integer(), sa.ForeignKey('video.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('agent_vod')
    op.execute("UPDATE agent_run SET deadline_at = coalesce(finished_at, started_at) WHERE deadline_at IS NULL")
    op.alter_column('agent_run', 'deadline_at', existing_type=sa.DateTime(timezone=True), nullable=False)
