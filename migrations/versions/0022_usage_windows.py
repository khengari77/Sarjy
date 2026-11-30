"""Per-user usage windows: one row per owner with the window start (epoch seconds) and the Sarjy tokens used."""

import sqlalchemy as sa
from alembic import op

revision = "0022_usage_windows"
down_revision = "0021_memory_write_scope"


def upgrade():
    op.create_table(
        "usage_windows",
        sa.Column("owner_id", sa.String(36), primary_key=True),
        sa.Column("window_started_at", sa.BigInteger(), nullable=False),
        sa.Column("tokens_used", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade():
    op.drop_table("usage_windows")
