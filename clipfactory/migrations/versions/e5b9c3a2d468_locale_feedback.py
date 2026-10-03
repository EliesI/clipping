"""locale du compte et retours d'utilisateurs

Revision ID: e5b9c3a2d468
Revises: d4a8e2f1b357
"""
from alembic import op
import sqlalchemy as sa

revision = 'e5b9c3a2d468'
down_revision = 'd4a8e2f1b357'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('locale', sa.String(length=2), server_default='fr', nullable=False))
    op.create_table(
        'feedback',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('page', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('feedback')
    op.drop_column('app_user', 'locale')
