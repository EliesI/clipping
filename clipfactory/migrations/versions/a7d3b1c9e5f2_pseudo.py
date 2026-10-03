"""pseudo (@username) et nom affiché des comptes

Revision ID: a7d3b1c9e5f2
Revises: f2c7d9e4a1b3
"""
from alembic import op
import sqlalchemy as sa

from clipfactory.usernames import suggest_username

revision = 'a7d3b1c9e5f2'
down_revision = 'f2c7d9e4a1b3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('username', sa.String(length=24), nullable=True))
    op.add_column('app_user', sa.Column('display_name', sa.String(length=50), nullable=True))
    conn = op.get_bind()
    used: set[str] = set()
    for uid, email in conn.execute(sa.text("SELECT id, email FROM app_user ORDER BY id")).all():
        name = suggest_username(email.split("@")[0], used.__contains__)
        used.add(name)
        conn.execute(sa.text("UPDATE app_user SET username = :u WHERE id = :i"), {"u": name, "i": uid})
    op.alter_column('app_user', 'username', nullable=False)
    op.create_unique_constraint('app_user_username_key', 'app_user', ['username'])


def downgrade() -> None:
    op.drop_constraint('app_user_username_key', 'app_user', type_='unique')
    op.drop_column('app_user', 'display_name')
    op.drop_column('app_user', 'username')
