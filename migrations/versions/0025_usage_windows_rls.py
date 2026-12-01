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
    # Supabase's default ACL gives anon and authenticated every privilege on each new table the migration role
    # creates, which is how 0022 opened usage_windows. Revoke those defaults for this role so a future migration that
    # forgets the RLS block does not open another table (tests/test_migrations.py still checks RLS on every table).
    op.execute("""DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON usage_windows FROM anon;
        ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON usage_windows FROM authenticated;
        ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM authenticated;
    END IF;
    END $$""")


def downgrade():
    # Leave the table closed: re-opening it to the Data API is never a safe rollback.
    pass
