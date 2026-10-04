"""avancement réel de la tâche en cours (E3 phase 2)

Revision ID: a4d6f8b2c1e3
Revises: f1c3a5e7b9d2
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'a4d6f8b2c1e3'
down_revision = 'f1c3a5e7b9d2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('task', sa.Column('progress', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('task', 'progress')
