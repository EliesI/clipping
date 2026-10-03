"""crédits, abonnements Stripe, suivi des coûts, plage des vidéos, empreinte unique par compte

Revision ID: c4d8e2a6f1b9
Revises: b8e4d2f6a9c1
"""
import sqlalchemy as sa
from alembic import op

revision = 'c4d8e2a6f1b9'
down_revision = 'b8e4d2f6a9c1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('unlimited', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('video', sa.Column('range_start_s', sa.Float(), nullable=True))
    op.add_column('video', sa.Column('range_end_s', sa.Float(), nullable=True))
    op.add_column('video', sa.Column('credits_reserved', sa.Integer(), server_default='0', nullable=False))
    op.drop_constraint('video_sha256_key', 'video', type_='unique')
    op.create_unique_constraint('uq_video_owner_sha256', 'video', ['owner_id', 'sha256'])

    op.create_table(
        'credit_entry',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('delta', sa.Integer(), nullable=False),
        sa.Column('pool', sa.String(length=10), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('video_id', sa.Integer(), nullable=True),
        sa.Column('stripe_ref', sa.String(length=255), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('stripe_ref'),
    )
    op.create_index('ix_credit_entry_user', 'credit_entry', ['user_id', 'id'])
    op.create_index('ix_credit_entry_video', 'credit_entry', ['video_id'])
    op.create_table(
        'credit_balance',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('monthly', sa.Integer(), server_default='0', nullable=False),
        sa.Column('pack', sa.Integer(), server_default='0', nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )
    op.create_table(
        'subscription',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('stripe_customer_id', sa.String(length=255), nullable=False),
        sa.Column('stripe_subscription_id', sa.String(length=255), nullable=True),
        sa.Column('plan', sa.String(length=20), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('current_period_end', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pending_plan', sa.String(length=20), nullable=True),
        sa.Column('cancel_at_period_end', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
        sa.UniqueConstraint('stripe_customer_id'),
        sa.UniqueConstraint('stripe_subscription_id'),
    )
    op.create_table(
        'stripe_event',
        sa.Column('id', sa.String(length=255), nullable=False),
        sa.Column('type', sa.String(length=100), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'usage_cost',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('task_id', sa.Integer(), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('video_id', sa.Integer(), nullable=True),
        sa.Column('clip_id', sa.Integer(), nullable=True),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('worker', sa.String(length=20), nullable=False),
        sa.Column('gpu_eur', sa.Float(), nullable=False),
        sa.Column('brain_model', sa.String(length=60), nullable=True),
        sa.Column('brain_input_tokens', sa.Integer(), nullable=False),
        sa.Column('brain_output_tokens', sa.Integer(), nullable=False),
        sa.Column('brain_eur', sa.Float(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_usage_cost_user', 'usage_cost', ['user_id'])
    op.create_index('ix_usage_cost_video', 'usage_cost', ['video_id'])


def downgrade() -> None:
    op.drop_index('ix_usage_cost_video', table_name='usage_cost')
    op.drop_index('ix_usage_cost_user', table_name='usage_cost')
    op.drop_table('usage_cost')
    op.drop_table('stripe_event')
    op.drop_table('subscription')
    op.drop_table('credit_balance')
    op.drop_index('ix_credit_entry_video', table_name='credit_entry')
    op.drop_index('ix_credit_entry_user', table_name='credit_entry')
    op.drop_table('credit_entry')
    op.drop_constraint('uq_video_owner_sha256', 'video', type_='unique')
    # retour à l'unicité globale : seule la plus ancienne vidéo d'une même empreinte la garde
    op.execute("UPDATE video v SET sha256 = NULL WHERE EXISTS "
               "(SELECT 1 FROM video o WHERE o.sha256 = v.sha256 AND o.id < v.id)")
    op.create_unique_constraint('video_sha256_key', 'video', ['sha256'])
    op.drop_column('video', 'credits_reserved')
    op.drop_column('video', 'range_end_s')
    op.drop_column('video', 'range_start_s')
    op.drop_column('app_user', 'unlimited')
