"""Teach-me review (``LESSONS_ENABLED``): one row per lesson step the learner passed, scheduled for recall.

A later call may open with one due point's check question (Leitner boxes 1 to 4). The rows leave with their lesson:
deleting the chat or resetting the account deletes them, and the user can delete one from the memory panel.
"""

import sqlalchemy as sa
from alembic import op

revision = "0030_lesson_points"
down_revision = "0029_wordle_rounds"


def upgrade():
    op.create_table(
        "lesson_points",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(64), sa.ForeignKey("identities.id"), nullable=False),
        sa.Column("lesson_id", sa.String(36), sa.ForeignKey("lessons.id"), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("topic", sa.String(120), nullable=False),
        sa.Column("point", sa.String(400), nullable=False),
        sa.Column("question", sa.String(400), nullable=False),
        sa.Column("box", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.String(40), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("lesson_id", "step_index", name="uq_lesson_points_lesson_step"),
    )
    op.create_index("ix_lesson_points_owner_due", "lesson_points", ["owner_id", "due_at"])
    if op.get_bind().dialect.name == "postgresql":
        # Closed to the Supabase Data API like every other table; the API's own role is not subject to RLS.
        op.execute("ALTER TABLE lesson_points ENABLE ROW LEVEL SECURITY")
        op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            REVOKE ALL ON lesson_points FROM anon;
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            REVOKE ALL ON lesson_points FROM authenticated;
        END IF;
        END $$""")


def downgrade():
    op.drop_index("ix_lesson_points_owner_due", table_name="lesson_points")
    op.drop_table("lesson_points")
