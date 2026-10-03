"""stockage objet : clés au lieu de chemins, marqueurs d'expiration

Revision ID: b8e4d2f6a9c1
Revises: a7d3b1c9e5f2
"""
import os

import sqlalchemy as sa
from alembic import op

revision = 'b8e4d2f6a9c1'
down_revision = 'a7d3b1c9e5f2'
branch_labels = None
depends_on = None

# chemin absolu …/videos/<n>/… → clé videos/<n>/… (les clés ne contiennent qu'une fois « videos/<n>/ »)
TO_KEY = r"regexp_replace({col}, '^.*/(videos/[0-9]+/.*)$', '\1')"


def upgrade() -> None:
    op.add_column('video', sa.Column('source_expired_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('clip', sa.Column('files_expired_at', sa.DateTime(timezone=True), nullable=True))
    op.execute(f"UPDATE render SET path = {TO_KEY.format(col='path')} WHERE path LIKE '/%'")
    op.execute(f"UPDATE clip SET plan_path = {TO_KEY.format(col='plan_path')} WHERE plan_path LIKE '/%'")


def downgrade() -> None:
    prefix = os.environ.get("CF_DATA_DIR", "/app/data").rstrip("/") + "/"
    op.execute(sa.text("UPDATE render SET path = :p || path WHERE path NOT LIKE '/%'").bindparams(p=prefix))
    op.execute(sa.text("UPDATE clip SET plan_path = :p || plan_path WHERE plan_path NOT LIKE '/%'").bindparams(p=prefix))
    op.drop_column('clip', 'files_expired_at')
    op.drop_column('video', 'source_expired_at')
