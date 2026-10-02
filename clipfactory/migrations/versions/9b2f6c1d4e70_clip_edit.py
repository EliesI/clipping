"""clip_edit

Revision ID: 9b2f6c1d4e70
Revises: 7a1d4c2e9b10
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '9b2f6c1d4e70'
down_revision = '7a1d4c2e9b10'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'clip_edit',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clip_id', sa.Integer(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['clip_id'], ['clip.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('clip_id'),
    )


def downgrade() -> None:
    op.drop_table('clip_edit')
