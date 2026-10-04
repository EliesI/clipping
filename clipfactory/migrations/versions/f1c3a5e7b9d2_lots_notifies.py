"""e-mail « clips prêts » par lot : les vidéos d'origine qui ont déjà des passages sont marquées notifiées (leurs
passages ont envoyé un e-mail chacun avant E3 ; pas de second e-mail de lot au déploiement ni après une relance)

Revision ID: f1c3a5e7b9d2
Revises: e7a2c4f9b1d3
"""
from alembic import op

revision = 'f1c3a5e7b9d2'
down_revision = 'e7a2c4f9b1d3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE video p SET notified_at = now() WHERE notified_at IS NULL "
               "AND EXISTS (SELECT 1 FROM video k WHERE k.parent_id = p.id)")


def downgrade() -> None:
    pass                          # marque seulement des e-mails déjà envoyés : rien à défaire
