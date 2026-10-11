"""affiliation : affiliés, clients rattachés, commissions, versements, clics

Revision ID: a7c9e1f3b5d8
Revises: f6b8d0a2c4e5
"""
import sqlalchemy as sa
from alembic import op

revision = 'a7c9e1f3b5d8'
down_revision = 'f6b8d0a2c4e5'
branch_labels = None
depends_on = None

NOW = sa.text('now()')


def upgrade() -> None:
    op.create_table(
        'affiliate',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('app_user.id', ondelete='CASCADE'), nullable=False,
                  unique=True),
        sa.Column('slug', sa.String(40), nullable=False, unique=True),
        sa.Column('code', sa.String(40), nullable=False, unique=True),
        sa.Column('stripe_coupon_id', sa.String(255)),
        sa.Column('stripe_promotion_code_id', sa.String(255), unique=True),
        sa.Column('rate', sa.Integer(), nullable=False),
        sa.Column('months', sa.Integer()),
        sa.Column('discount_percent', sa.Integer(), nullable=False),
        sa.Column('discount_months', sa.Integer(), nullable=False),
        sa.Column('payout_mode', sa.String(10), nullable=False),
        sa.Column('stripe_account_id', sa.String(255), unique=True),
        sa.Column('status', sa.String(10), nullable=False),
        sa.Column('note', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_table(
        'referral',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('app_user.id', ondelete='CASCADE'), nullable=False,
                  unique=True),
        sa.Column('affiliate_id', sa.Integer(), sa.ForeignKey('affiliate.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source', sa.String(10), nullable=False),
        sa.Column('first_paid_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index('ix_referral_affiliate_id', 'referral', ['affiliate_id'])
    op.create_table(
        'payout',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('affiliate_id', sa.Integer(), sa.ForeignKey('affiliate.id', ondelete='CASCADE'), nullable=False),
        sa.Column('mode', sa.String(10), nullable=False),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('stripe_transfer_id', sa.String(255), unique=True),
        sa.Column('reference', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index('ix_payout_affiliate_id', 'payout', ['affiliate_id'])
    op.create_table(
        'commission',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('affiliate_id', sa.Integer(), sa.ForeignKey('affiliate.id', ondelete='CASCADE'), nullable=False),
        sa.Column('customer_id', sa.Integer(), sa.ForeignKey('app_user.id', ondelete='SET NULL')),
        sa.Column('stripe_invoice_id', sa.String(255), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('base_cents', sa.Integer(), nullable=False),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('available_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('payout_id', sa.Integer(), sa.ForeignKey('payout.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint('stripe_invoice_id', 'kind', 'seq', name='uq_commission_invoice'),
    )
    op.create_index('ix_commission_affiliate_id', 'commission', ['affiliate_id'])
    op.create_table(
        'affiliate_click',
        sa.Column('affiliate_id', sa.Integer(), sa.ForeignKey('affiliate.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('day', sa.Date(), primary_key=True),
        sa.Column('count', sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('affiliate_click')
    op.drop_table('commission')
    op.drop_table('payout')
    op.drop_table('referral')
    op.drop_table('affiliate')
