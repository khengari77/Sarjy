"""Random Wordle rounds (``WORDLE_RANDOM_ENABLED``): a game kind and a round's own answer.

Every existing game is a daily game. The one-game-per-day rule now applies to daily games only, and an owner has at
most one random round in progress. The table stays closed to the Data API (0011), so a round's answer never reaches a
browser except through the API, which releases it only once the round is over.
"""

import sqlalchemy as sa
from alembic import op

revision = "0029_wordle_rounds"
down_revision = "0028_lessons"

DAILY = sa.text("kind = 'daily'")
OPEN_ROUND = sa.text("kind = 'random' AND status = 'in_progress'")


def upgrade():
    with op.batch_alter_table("wordle_games") as batch:
        batch.add_column(sa.Column("kind", sa.String(10), nullable=False, server_default="daily"))
        batch.add_column(sa.Column("answer", sa.String(5), nullable=True))
        batch.drop_constraint("uq_wordle_games_owner_date", type_="unique")
    op.create_index(
        "uq_wordle_games_owner_daily",
        "wordle_games",
        ["owner_id", "puzzle_date"],
        unique=True,
        sqlite_where=DAILY,
        postgresql_where=DAILY,
    )
    op.create_index(
        "uq_wordle_games_owner_open_round",
        "wordle_games",
        ["owner_id"],
        unique=True,
        sqlite_where=OPEN_ROUND,
        postgresql_where=OPEN_ROUND,
    )


def downgrade():
    # Random rounds have no place in the earlier schema: drop them (and their guesses) before restoring the rule.
    op.execute("DELETE FROM wordle_guesses WHERE game_id IN (SELECT id FROM wordle_games WHERE kind <> 'daily')")
    op.execute("DELETE FROM wordle_games WHERE kind <> 'daily'")
    op.drop_index("uq_wordle_games_owner_open_round", table_name="wordle_games")
    op.drop_index("uq_wordle_games_owner_daily", table_name="wordle_games")
    with op.batch_alter_table("wordle_games") as batch:
        batch.create_unique_constraint("uq_wordle_games_owner_date", ["owner_id", "puzzle_date"])
        batch.drop_column("answer")
        batch.drop_column("kind")
