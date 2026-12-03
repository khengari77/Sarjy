"""Widen memory_capture_decisions.confirmation_id from 36 to 100 characters.

The background observer proposes under ``memobs:<turn uuid>`` (43 characters). PostgreSQL rejected that key when the
automatic save recorded its decision, so no observer save ever completed in production (30 Nov - 2 Dec); SQLite, which
the tests use, does not enforce the length. 100 matches ``memory_write_requests.request_key``.
"""

import sqlalchemy as sa
from alembic import op

revision = "0026_capture_confirmation_width"
down_revision = "0025_usage_windows_rls"


def upgrade():
    with op.batch_alter_table("memory_capture_decisions") as batch:
        batch.alter_column(
            "confirmation_id", existing_type=sa.String(36), type_=sa.String(100), existing_nullable=False
        )


def downgrade():
    # Narrowing would fail on any stored observer key; keep the wider column.
    pass
