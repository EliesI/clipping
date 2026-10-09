"""rendu : clé de sa miniature (créée une fois par rendu, servie sans interroger le stockage)

Revision ID: f6b8d0a2c4e5
Revises: e5a7c9b1d3f4
"""
import sqlalchemy as sa
from alembic import op

revision = 'f6b8d0a2c4e5'
down_revision = 'e5a7c9b1d3f4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('render', sa.Column('thumb_path', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('render', 'thumb_path')
