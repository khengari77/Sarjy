"""First-run onboarding checklist on user_settings: ticked steps, done and skipped times."""

import sqlalchemy as sa
from alembic import op

revision = "0023_onboarding"
down_revision = "0022_usage_windows"


def upgrade():
    with op.batch_alter_table("user_settings") as batch:
        batch.add_column(sa.Column("onboarding_steps", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("onboarding_done_at", sa.String(40), nullable=True))
        batch.add_column(sa.Column("onboarding_skipped_at", sa.String(40), nullable=True))


def downgrade():
    with op.batch_alter_table("user_settings") as batch:
        batch.drop_column("onboarding_skipped_at")
        batch.drop_column("onboarding_done_at")
        batch.drop_column("onboarding_steps")
