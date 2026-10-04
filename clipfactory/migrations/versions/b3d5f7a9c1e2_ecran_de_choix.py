"""écran de choix des moments : pré-analyse des vidéos longues, passages choisis, propositions

Revision ID: b3d5f7a9c1e2
Revises: e8a2c4f6b913
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'b3d5f7a9c1e2'
down_revision = 'e8a2c4f6b913'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('video', sa.Column('parent_id', sa.Integer(), nullable=True))
    op.create_foreign_key('video_parent_id_fkey', 'video', 'video', ['parent_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_video_parent_id', 'video', ['parent_id'])
    op.add_column('video', sa.Column('passage', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('video', sa.Column('focus_start_s', sa.Float(), nullable=True))
    op.add_column('video', sa.Column('focus_end_s', sa.Float(), nullable=True))
    op.add_column('video', sa.Column('preanalysis_s', sa.Integer(), nullable=True))
    op.add_column('video', sa.Column('preanalysis_credits', sa.Integer(), server_default='0', nullable=False))
    op.add_column('moment', sa.Column('proposal', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('moment', sa.Column('sources', postgresql.JSONB(), server_default='[]', nullable=False))
    op.add_column('moment', sa.Column('prechecked', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    op.drop_column('moment', 'prechecked')
    op.drop_column('moment', 'sources')
    op.drop_column('moment', 'proposal')
    op.drop_column('video', 'preanalysis_credits')
    op.drop_column('video', 'preanalysis_s')
    op.drop_column('video', 'focus_end_s')
    op.drop_column('video', 'focus_start_s')
    op.drop_column('video', 'passage')
    op.drop_index('ix_video_parent_id', 'video')
    op.drop_constraint('video_parent_id_fkey', 'video', type_='foreignkey')
    op.drop_column('video', 'parent_id')
