"""Allow one participant account to own multiple registrations.

Revision ID: c51f3b2a94d8
Revises: 8a4c91f20d6e
"""
from alembic import op
import sqlalchemy as sa


revision = "c51f3b2a94d8"
down_revision = "8a4c91f20d6e"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("participant", schema=None) as batch_op:
        batch_op.drop_index("ix_participant_user_id")
        batch_op.create_index("ix_participant_user_id", ["user_id"], unique=False)


def downgrade():
    with op.batch_alter_table("participant", schema=None) as batch_op:
        batch_op.drop_index("ix_participant_user_id")
        batch_op.create_index("ix_participant_user_id", ["user_id"], unique=True)
