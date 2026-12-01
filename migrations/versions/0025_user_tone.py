"""Add the user's chosen speaking tone (app.domain.emotion_wheel). Nullable: no tone is Sarjy's own character."""

import sqlalchemy as sa
from alembic import op

revision = "0025_user_tone"
down_revision = "0024_drop_reviewer_access"


def upgrade():
    with op.batch_alter_table("user_settings") as batch:
        batch.add_column(sa.Column("tone", sa.String(20), nullable=True))


def downgrade():
    with op.batch_alter_table("user_settings") as batch:
        batch.drop_column("tone")
