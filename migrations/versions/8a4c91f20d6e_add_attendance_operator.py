"""Store the user who checked a participant in.

Revision ID: 8a4c91f20d6e
Revises: 2f1b8d4e7a2c
"""
from alembic import op
import sqlalchemy as sa


revision = "8a4c91f20d6e"
down_revision = "2f1b8d4e7a2c"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("attendance", schema=None) as batch_op:
        batch_op.add_column(sa.Column("checked_in_by_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_attendance_checked_in_by_id", ["checked_in_by_id"])
        batch_op.create_foreign_key(
            "fk_attendance_checked_in_by_id_user", "user",
            ["checked_in_by_id"], ["id"]
        )


def downgrade():
    with op.batch_alter_table("attendance", schema=None) as batch_op:
        batch_op.drop_constraint("fk_attendance_checked_in_by_id_user", type_="foreignkey")
        batch_op.drop_index("ix_attendance_checked_in_by_id")
        batch_op.drop_column("checked_in_by_id")
