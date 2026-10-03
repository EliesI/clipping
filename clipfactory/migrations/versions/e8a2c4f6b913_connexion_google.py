"""connexion avec Google : identifiant Google relié au compte, mot de passe facultatif

Revision ID: e8a2c4f6b913
Revises: a9c3e7b5d210
"""
import sqlalchemy as sa
from alembic import op

revision = 'e8a2c4f6b913'
down_revision = 'a9c3e7b5d210'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('google_sub', sa.String(length=255), nullable=True))
    op.create_unique_constraint('app_user_google_sub_key', 'app_user', ['google_sub'])
    op.alter_column('app_user', 'password_hash', existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    # comptes sans mot de passe : empreinte invalide (aucun mot de passe ne correspond ; « mot de passe oublié » reste
    # possible)
    op.execute("UPDATE app_user SET password_hash = '!' WHERE password_hash IS NULL")
    op.alter_column('app_user', 'password_hash', existing_type=sa.Text(), nullable=False)
    op.drop_constraint('app_user_google_sub_key', 'app_user', type_='unique')
    op.drop_column('app_user', 'google_sub')
