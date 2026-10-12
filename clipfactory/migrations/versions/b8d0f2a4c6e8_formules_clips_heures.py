"""formules en heures de rediff et en clips : unité du registre, soldes de minutes, minutes réservées, rendus de
l'éditeur ; conversion des soldes de pack (6 crédits = 1 clip, 8 minutes d'analyse par clip converti)

Revision ID: b8d0f2a4c6e8
Revises: a7c9e1f3b5d8
"""
import sqlalchemy as sa
from alembic import op

revision = 'b8d0f2a4c6e8'
down_revision = 'a7c9e1f3b5d8'
branch_labels = None
depends_on = None

NOTE = "nouvelles formules : crédits convertis (6 crédits = 1 clip, 8 min d'analyse par clip)"


def upgrade() -> None:
    op.add_column('credit_entry', sa.Column('unit', sa.String(10), nullable=False, server_default='clips'))
    op.add_column('credit_balance', sa.Column('minutes_monthly', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('credit_balance', sa.Column('minutes_pack', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('video', sa.Column('minutes_reserved', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('clip', sa.Column('render_count', sa.Integer(), nullable=False, server_default='0'))
    # soldes de l'ancien modèle : le reliquat du mois expire, les crédits de pack deviennent des clips et des minutes
    op.get_bind().execute(sa.text("""
        INSERT INTO credit_entry (user_id, delta, unit, pool, kind, note)
        SELECT user_id, -monthly, 'clips', 'monthly', 'expire_monthly', :note FROM credit_balance WHERE monthly <> 0
        UNION ALL
        SELECT user_id, -pack + (pack + 5) / 6, 'clips', 'pack', 'adjust', :note FROM credit_balance WHERE pack > 0
        UNION ALL
        SELECT user_id, ((pack + 5) / 6) * 8, 'minutes', 'pack', 'adjust', :note FROM credit_balance WHERE pack > 0
    """), {"note": NOTE})
    op.execute("""
        UPDATE credit_balance SET monthly = 0,
            minutes_pack = CASE WHEN pack > 0 THEN ((pack + 5) / 6) * 8 ELSE 0 END,
            pack = CASE WHEN pack > 0 THEN (pack + 5) / 6 ELSE pack END
    """)


def downgrade() -> None:
    op.drop_column('clip', 'render_count')
    op.drop_column('video', 'minutes_reserved')
    op.drop_column('credit_balance', 'minutes_pack')
    op.drop_column('credit_balance', 'minutes_monthly')
    op.drop_column('credit_entry', 'unit')
