"""Add participant accounts and role assignments

Revision ID: 2f1b8d4e7a2c
Revises: 600a8a00b5ac
"""
from alembic import op
import sqlalchemy as sa


revision = "2f1b8d4e7a2c"
down_revision = "600a8a00b5ac"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("participant", schema=None) as batch_op:
        batch_op.add_column(sa.Column("user_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_participant_user_id", ["user_id"], unique=True)
        batch_op.create_foreign_key(
            "fk_participant_user_id_user", "user", ["user_id"], ["id"]
        )

    op.create_table(
        "organizer_assignment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organizer_id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organizer_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["event_id"], ["event.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organizer_id", "event_id", name="uq_organizer_event"),
    )
    with op.batch_alter_table("organizer_assignment", schema=None) as batch_op:
        batch_op.create_index("ix_organizer_assignment_organizer_id", ["organizer_id"])
        batch_op.create_index("ix_organizer_assignment_event_id", ["event_id"])

    op.create_table(
        "volunteer_assignment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("volunteer_id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["volunteer_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["event_id"], ["event.id"]),
        sa.ForeignKeyConstraint(["session_id"], ["session.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "volunteer_id", "event_id", "session_id",
            name="uq_volunteer_event_session",
        ),
    )
    with op.batch_alter_table("volunteer_assignment", schema=None) as batch_op:
        batch_op.create_index("ix_volunteer_assignment_volunteer_id", ["volunteer_id"])
        batch_op.create_index("ix_volunteer_assignment_event_id", ["event_id"])
        batch_op.create_index("ix_volunteer_assignment_session_id", ["session_id"])


def downgrade():
    with op.batch_alter_table("volunteer_assignment", schema=None) as batch_op:
        batch_op.drop_index("ix_volunteer_assignment_session_id")
        batch_op.drop_index("ix_volunteer_assignment_event_id")
        batch_op.drop_index("ix_volunteer_assignment_volunteer_id")
    op.drop_table("volunteer_assignment")

    with op.batch_alter_table("organizer_assignment", schema=None) as batch_op:
        batch_op.drop_index("ix_organizer_assignment_event_id")
        batch_op.drop_index("ix_organizer_assignment_organizer_id")
    op.drop_table("organizer_assignment")

    with op.batch_alter_table("participant", schema=None) as batch_op:
        batch_op.drop_constraint("fk_participant_user_id_user", type_="foreignkey")
        batch_op.drop_index("ix_participant_user_id")
        batch_op.drop_column("user_id")
