"""file d'e-mails : date du prochain essai (recul entre deux essais)

Revision ID: a9c3e7b5d210
Revises: d6f1a3c8e2b7
"""
import sqlalchemy as sa
from alembic import op

revision = 'a9c3e7b5d210'
down_revision = 'd6f1a3c8e2b7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('email_outbox', sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('email_outbox', 'next_attempt_at')
