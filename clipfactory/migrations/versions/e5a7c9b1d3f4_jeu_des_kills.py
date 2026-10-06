"""vidéo gaming : jeu reconnu pour la lecture des kills (statut, catégorie Twitch, joueur)

Revision ID: e5a7c9b1d3f4
Revises: d4f6b8a0c2e3
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'e5a7c9b1d3f4'
down_revision = 'd4f6b8a0c2e3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('video', sa.Column('game', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('video', 'game')
