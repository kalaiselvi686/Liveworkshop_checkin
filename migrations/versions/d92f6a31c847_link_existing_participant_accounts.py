"""Link existing participant accounts to their registrations.

Revision ID: d92f6a31c847
Revises: c51f3b2a94d8
"""
from alembic import op


revision = "d92f6a31c847"
down_revision = "c51f3b2a94d8"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "UPDATE participant SET user_id = ("
        'SELECT "user".id FROM "user" '
        'WHERE lower("user".email) = lower(participant.email) '
        'AND "user".role = \'participant\' ORDER BY "user".id LIMIT 1'
        ") WHERE user_id IS NULL"
    )


def downgrade():
    pass
