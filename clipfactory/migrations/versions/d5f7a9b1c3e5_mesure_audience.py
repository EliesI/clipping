"""mesure d'audience : visiteurs par jour et provenance des inscriptions

Revision ID: d5f7a9b1c3e5
Revises: c4e6a8b0d2f4
"""
import sqlalchemy as sa
from alembic import op

revision = 'd5f7a9b1c3e5'
down_revision = 'c4e6a8b0d2f4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'visit',
        sa.Column('day', sa.Date(), primary_key=True),
        sa.Column('visitor', sa.String(32), primary_key=True),
        sa.Column('source', sa.String(60), nullable=False),
        sa.Column('campaign', sa.String(80)),
        sa.Column('landing', sa.String(200), nullable=False),
        sa.Column('country', sa.String(2)),
        sa.Column('pages', sa.Integer(), nullable=False),
    )
    op.add_column('app_user', sa.Column('signup_source', sa.String(60)))
    op.add_column('app_user', sa.Column('signup_campaign', sa.String(80)))


def downgrade() -> None:
    op.drop_column('app_user', 'signup_campaign')
    op.drop_column('app_user', 'signup_source')
    op.drop_table('visit')
