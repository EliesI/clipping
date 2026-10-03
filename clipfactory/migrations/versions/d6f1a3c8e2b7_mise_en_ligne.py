"""mise en ligne : confirmation d'adresse, consentements, file d'e-mails, limites de débit

Revision ID: d6f1a3c8e2b7
Revises: c4d8e2a6f1b9
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'd6f1a3c8e2b7'
down_revision = 'c4d8e2a6f1b9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('app_user', sa.Column('terms_accepted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('app_user', sa.Column('terms_version', sa.String(length=20), nullable=True))
    op.add_column('app_user', sa.Column('notify_clips_ready', sa.Boolean(), server_default='true', nullable=False))
    # comptes créés avant D4 (l'utilisateur, testeurs de la bêta) : adresse considérée comme confirmée
    op.execute("UPDATE app_user SET email_verified_at = created_at")
    op.add_column('video', sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True))
    # vidéos déjà finies : pas d'e-mail « clips prêts » au prochain rendu
    op.execute("UPDATE video SET notified_at = now() WHERE state IN ('done', 'no_clips', 'failed', 'duplicate')")
    op.add_column('subscription', sa.Column('low_credits_period_end', sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        'email_token',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('purpose', sa.String(length=10), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_index('ix_email_token_user_purpose', 'email_token', ['user_id', 'purpose'])
    op.create_table(
        'email_outbox',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('to_email', sa.Text(), nullable=False),
        sa.Column('template', sa.String(length=40), nullable=False),
        sa.Column('locale', sa.String(length=2), nullable=False),
        sa.Column('context', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_email_outbox_pending', 'email_outbox', ['sent_at', 'id'])
    op.create_table(
        'rate_hit',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('bucket', sa.String(length=30), nullable=False),
        sa.Column('key', sa.Text(), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_rate_hit_bucket_key_at', 'rate_hit', ['bucket', 'key', 'at'])


def downgrade() -> None:
    op.drop_index('ix_rate_hit_bucket_key_at', table_name='rate_hit')
    op.drop_table('rate_hit')
    op.drop_index('ix_email_outbox_pending', table_name='email_outbox')
    op.drop_table('email_outbox')
    op.drop_index('ix_email_token_user_purpose', table_name='email_token')
    op.drop_table('email_token')
    op.drop_column('subscription', 'low_credits_period_end')
    op.drop_column('video', 'notified_at')
    op.drop_column('app_user', 'notify_clips_ready')
    op.drop_column('app_user', 'terms_version')
    op.drop_column('app_user', 'terms_accepted_at')
    op.drop_column('app_user', 'email_verified_at')
