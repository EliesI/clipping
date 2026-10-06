"""notation par type de vidéo : type de la vidéo (choisi ou deviné), grille de critères des moments

Revision ID: c3e5a7b9d1f2
Revises: b8e1d3f5a7c9
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'c3e5a7b9d1f2'
down_revision = 'b8e1d3f5a7c9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('video', sa.Column('kind', sa.String(length=20), nullable=True))
    op.add_column('moment', sa.Column('criteria', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('moment', 'criteria')
    op.drop_column('video', 'kind')
