"""notes de version : dernière version vue par chaque compte

Revision ID: d4f6b8a0c2e3
Revises: c3e5a7b9d1f2
"""
import sqlalchemy as sa
from alembic import op

revision = 'd4f6b8a0c2e3'
down_revision = 'c3e5a7b9d1f2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('seen_release', sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column('app_user', 'seen_release')
