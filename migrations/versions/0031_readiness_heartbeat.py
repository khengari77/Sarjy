"""Readiness heartbeat: the single row /readyz replaces and commits.

Both database outages so far were a full disk under Postgres, and a plain ``SELECT 1`` can still answer while no
write can land. /readyz truncates the table and inserts the row again, which must claim a new block on disk, so a
full disk fails the check.
"""

import sqlalchemy as sa
from alembic import op

revision = "0031_readiness_heartbeat"
down_revision = "0030_lesson_points"


def upgrade():
    op.create_table(
        "readiness_heartbeat",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("checked_at", sa.String(40), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Closed to the Supabase Data API like every other table; the API's own role is not subject to RLS.
        op.execute("ALTER TABLE readiness_heartbeat ENABLE ROW LEVEL SECURITY")
        op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            REVOKE ALL ON readiness_heartbeat FROM anon;
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            REVOKE ALL ON readiness_heartbeat FROM authenticated;
        END IF;
        END $$""")


def downgrade():
    op.drop_table("readiness_heartbeat")
