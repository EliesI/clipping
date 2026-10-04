"""calcul distant : mode GPU, workers vus, tâches envoyées à RunPod, facture RunPod par jour, temps facturé

Revision ID: e7a2c4f9b1d3
Revises: b3d5f7a9c1e2
"""
import sqlalchemy as sa
from alembic import op

revision = 'e7a2c4f9b1d3'
down_revision = 'b3d5f7a9c1e2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('usage_cost', sa.Column('billed_ms', sa.Integer(), nullable=True))
    op.create_table(
        'app_setting',
        sa.Column('key', sa.String(length=50), nullable=False),
        sa.Column('value', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )
    op.create_table(
        'gpu_worker',
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('name'),
    )
    op.create_table(
        'gpu_job',
        sa.Column('task_id', sa.Integer(), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('runpod_id', sa.String(length=100), nullable=False),
        sa.Column('submitted_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['task_id'], ['task.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('task_id'),
    )
    op.create_table(
        'runpod_billing_day',
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('amount_usd', sa.Float(), nullable=False),
        sa.Column('amount_eur', sa.Float(), nullable=False),
        sa.Column('billed_ms', sa.BigInteger(), nullable=False),
        sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('day'),
    )


def downgrade() -> None:
    op.drop_table('runpod_billing_day')
    op.drop_table('gpu_job')
    op.drop_table('gpu_worker')
    op.drop_table('app_setting')
    op.drop_column('usage_cost', 'billed_ms')
