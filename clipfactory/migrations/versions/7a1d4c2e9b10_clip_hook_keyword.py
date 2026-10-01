"""clip.hook_keyword

Revision ID: 7a1d4c2e9b10
Revises: c3ef37b8d910
"""
from alembic import op
import sqlalchemy as sa

revision = '7a1d4c2e9b10'
down_revision = 'c3ef37b8d910'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('clip', sa.Column('hook_keyword', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('clip', 'hook_keyword')
