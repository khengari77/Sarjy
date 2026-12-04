"""Teach-me lessons (``LESSONS_ENABLED``): one row per lesson, at most one active per conversation."""

import sqlalchemy as sa
from alembic import op

revision = "0028_lessons"
down_revision = "0027_user_tone"


def upgrade():
    op.create_table(
        "lessons",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(64), sa.ForeignKey("identities.id"), nullable=False),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id"), nullable=False),
        sa.Column("topic", sa.String(120), nullable=False),
        sa.Column("goal", sa.String(200), nullable=True),
        sa.Column("plan", sa.JSON(), nullable=True),
        sa.Column("steps_done", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.Column("ended_at", sa.String(40), nullable=True),
    )
    op.create_index("ix_lessons_owner_id", "lessons", ["owner_id"])
    op.create_index("ix_lessons_conversation_status", "lessons", ["conversation_id", "status"])
    if op.get_bind().dialect.name == "postgresql":
        # Closed to the Supabase Data API like every other table; the API's own role is not subject to RLS.
        op.execute("ALTER TABLE lessons ENABLE ROW LEVEL SECURITY")
        op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            REVOKE ALL ON lessons FROM anon;
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            REVOKE ALL ON lessons FROM authenticated;
        END IF;
        END $$""")


def downgrade():
    op.drop_index("ix_lessons_conversation_status", table_name="lessons")
    op.drop_index("ix_lessons_owner_id", table_name="lessons")
    op.drop_table("lessons")
