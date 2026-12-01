"""Close usage_windows to the Supabase Data API like every other table.

0022 created usage_windows without row-level security, so the anon and authenticated roles kept Supabase's default
grants on it: anyone with the project's public anon key could read every owner's usage window or reset their own.
The API's own role is not subject to RLS, so enabling it with no policies (deny-all for the Data API roles) changes
nothing for the application.
"""

from alembic import op

revision = "0025_usage_windows_rls"
down_revision = "0024_drop_reviewer_access"


def upgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("ALTER TABLE usage_windows ENABLE ROW LEVEL SECURITY")
    op.execute("""DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON usage_windows FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON usage_windows FROM authenticated;
    END IF;
    END $$""")


def downgrade():
    # Leave the table closed: re-opening it to the Data API is never a safe rollback.
    pass
