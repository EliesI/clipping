"""pilotage du choix des clips : journal des événements, comptes exclus des indicateurs, version de l'algorithme
des propositions

Revision ID: b8e1d3f5a7c9
Revises: a4d6f8b2c1e3
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'b8e1d3f5a7c9'
down_revision = 'a4d6f8b2c1e3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('exclude_from_stats', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('moment', sa.Column('algo', sa.String(length=80), nullable=True))
    op.create_table(
        'feedback_event',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('video_id', sa.Integer(), nullable=True),
        sa.Column('clip_id', sa.Integer(), nullable=True),
        sa.Column('moment_id', sa.Integer(), nullable=True),
        sa.Column('kind', sa.String(length=30), nullable=False),
        sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('algo', sa.String(length=80), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['video_id'], ['video.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['clip_id'], ['clip.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['moment_id'], ['moment.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_feedback_kind_at', 'feedback_event', ['kind', 'at'])
    op.create_index('ix_feedback_user', 'feedback_event', ['user_id'])
    op.create_index('ix_feedback_clip', 'feedback_event', ['clip_id', 'kind'])
    op.create_index('ix_feedback_moment', 'feedback_event', ['moment_id'])
    op.create_index('ix_feedback_video', 'feedback_event', ['video_id'])
    op.create_index('ix_feedback_at', 'feedback_event', ['at'])
    # comptes du banc d'essai : jamais dans les indicateurs
    op.execute("UPDATE app_user SET exclude_from_stats = true WHERE email LIKE 'bench%'")


def downgrade() -> None:
    for name in ('ix_feedback_at', 'ix_feedback_video', 'ix_feedback_moment', 'ix_feedback_clip', 'ix_feedback_user'):
        op.drop_index(name, table_name='feedback_event')
    op.drop_index('ix_feedback_kind_at', table_name='feedback_event')
    op.drop_table('feedback_event')
    op.drop_column('moment', 'algo')
    op.drop_column('app_user', 'exclude_from_stats')
