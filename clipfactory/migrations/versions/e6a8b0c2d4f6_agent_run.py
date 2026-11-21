"""passes de l'agent du compte Clipy.fr : table agent_run et marque sur les vidéos

Revision ID: e6a8b0c2d4f6
Revises: d5f7a9b1c3e5
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'e6a8b0c2d4f6'
down_revision = 'd5f7a9b1c3e5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'agent_run',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('state', sa.String(20), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('deadline_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True)),
        sa.Column('dry_run', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('summary', postgresql.JSONB()),
        sa.Column('error', sa.Text()),
    )
    op.add_column('video', sa.Column('agent_run_id', sa.Integer(),
                                     sa.ForeignKey('agent_run.id', ondelete='SET NULL')))
    op.create_index('ix_video_agent_run_id', 'video', ['agent_run_id'])


def downgrade() -> None:
    op.drop_index('ix_video_agent_run_id', table_name='video')
    op.drop_column('video', 'agent_run_id')
    op.drop_table('agent_run')
