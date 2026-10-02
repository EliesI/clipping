"""position de la webcam incrustée d'une vidéo (mise en page camsplit)

Revision ID: f2c7d9e4a1b3
Revises: e5b9c3a2d468
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'f2c7d9e4a1b3'
down_revision = 'e5b9c3a2d468'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('video', sa.Column('cam_box', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('video', 'cam_box')
