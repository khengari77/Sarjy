"""Random Wordle rounds (``WORDLE_RANDOM_ENABLED``): which game is on screen, and starting a round.

Once today's daily is won or lost, asking to play gives a round with its own word from ``wordle_round_words.txt``;
naming the daily always gives the daily (owner, 4 Dec). The game on screen is the owner's most recently touched game
of the current puzzle day (``updated_at``): opening a game touches it, and every guess touches the game it scores.
A round's answer is stored on its game row and released, like the daily's, only once the round is won or lost.
"""

from __future__ import annotations

import functools
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.wordle import PlayChoice, PlayMode, WordleKind, WordleStatus, choose_game, pick_round_answer
from app.infrastructure.database import WORDLE_OPEN_ROUND_WHERE, WordleGame, WordleGuess, WordlePuzzle
from app.infrastructure.upsert import insert_ignore
from app.services.wordle import WORDLE_UNAVAILABLE, WordleServiceError, ensure_game

ROUND_WORDS_PATH = Path(__file__).resolve().parent.parent / "data" / "wordle_round_words.txt"
_RANDOM = random.SystemRandom()


@functools.cache
def round_words() -> tuple[str, ...]:
    """The answers a round may pick (built by scripts/build_wordle_round_words.py), sorted."""
    return tuple(sorted({line.strip().upper() for line in ROUND_WORDS_PATH.read_text().splitlines() if line.strip()}))


@dataclass(frozen=True)
class CurrentGame:
    """A game and its answer, which callers pass to scoring and release only once the game is over."""

    game: WordleGame
    answer: str

    @property
    def is_round(self) -> bool:
        return self.game.kind == WordleKind.RANDOM.value


@dataclass(frozen=True)
class Played:
    current: CurrentGame
    choice: PlayChoice


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _with_answer(game: WordleGame, puzzle: WordlePuzzle) -> CurrentGame:
    answer = game.answer if game.kind == WordleKind.RANDOM.value else puzzle.answer
    if not answer:
        raise WordleServiceError(WORDLE_UNAVAILABLE, 503)
    return CurrentGame(game=game, answer=answer)


async def _daily(db: AsyncSession, owner_id: str, puzzle: WordlePuzzle) -> CurrentGame:
    game = await ensure_game(db, owner_id=owner_id, day=date.fromisoformat(puzzle.puzzle_date))
    return _with_answer(game, puzzle)


async def current_game(db: AsyncSession, *, owner_id: str, puzzle: WordlePuzzle) -> CurrentGame:
    """The game on screen: the latest touched of today's daily and today's rounds; today's daily when none."""
    game = await db.scalar(
        select(WordleGame)
        .where(WordleGame.owner_id == owner_id, WordleGame.puzzle_date == puzzle.puzzle_date)
        .order_by(WordleGame.updated_at.desc(), WordleGame.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if game is None or game.kind != WordleKind.RANDOM.value:
        return await _daily(db, owner_id, puzzle)
    return _with_answer(game, puzzle)


async def _touch(db: AsyncSession, game: WordleGame) -> WordleGame:
    """Put ``game`` on screen: it becomes the owner's most recently touched game."""
    await db.execute(update(WordleGame).where(WordleGame.id == game.id).values(updated_at=_now()))
    await db.commit()
    await db.refresh(game)
    return game


async def _open_round(db: AsyncSession, owner_id: str) -> WordleGame | None:
    """The owner's round in progress, of any day (the schema allows at most one)."""
    return await db.scalar(
        select(WordleGame)
        .where(
            WordleGame.owner_id == owner_id,
            WordleGame.kind == WordleKind.RANDOM.value,
            WordleGame.status == WordleStatus.IN_PROGRESS.value,
        )
        .execution_options(populate_existing=True)
    )


async def _drop_open_rounds(db: AsyncSession, owner_id: str, *, keep: str | None = None) -> None:
    """Delete the owner's unfinished rounds (they are not scored), except ``keep``."""
    rounds = select(WordleGame.id).where(
        WordleGame.owner_id == owner_id,
        WordleGame.kind == WordleKind.RANDOM.value,
        WordleGame.status == WordleStatus.IN_PROGRESS.value,
    )
    if keep is not None:
        rounds = rounds.where(WordleGame.id != keep)
    await db.execute(delete(WordleGuess).where(WordleGuess.game_id.in_(rounds)))
    await db.execute(delete(WordleGame).where(WordleGame.id.in_(rounds)))


async def _new_round(db: AsyncSession, owner_id: str, puzzle: WordlePuzzle, rng: random.Random) -> CurrentGame:
    """Replace any unfinished round with a new one whose word the owner has not had (nor today's daily answer)."""
    used = set(
        (
            await db.scalars(
                select(WordleGame.answer).where(
                    WordleGame.owner_id == owner_id,
                    WordleGame.kind == WordleKind.RANDOM.value,
                    WordleGame.answer.is_not(None),
                )
            )
        ).all()
    )
    answer = pick_round_answer(round_words(), {*used, puzzle.answer or ""}, rng)
    await _drop_open_rounds(db, owner_id)
    now = _now()
    await insert_ignore(
        db,
        WordleGame,
        {
            "id": str(uuid4()),
            "owner_id": owner_id,
            "puzzle_date": puzzle.puzzle_date,
            "status": WordleStatus.IN_PROGRESS.value,
            "kind": WordleKind.RANDOM.value,
            "answer": answer,
            "created_at": now,
            "updated_at": now,
        },
        index_elements=["owner_id"],
        index_where=WORDLE_OPEN_ROUND_WHERE,
    )
    await db.commit()
    # Two requests at once: the second insert is ignored and both show the one round that was stored.
    game = await _open_round(db, owner_id)
    if game is None:
        raise WordleServiceError(WORDLE_UNAVAILABLE, 503)
    return _with_answer(game, puzzle)


async def play(
    db: AsyncSession, *, owner_id: str, puzzle: WordlePuzzle, mode: PlayMode, rng: random.Random | None = None
) -> Played:
    """Show the game ``mode`` asks for (``choose_game``) and return it with the choice that was made."""
    current = await current_game(db, owner_id=owner_id, puzzle=puzzle)
    daily = current if not current.is_round else None
    if daily is None:
        daily = await _daily_if_started(db, owner_id, puzzle)
    open_round = await _open_round(db, owner_id)
    choice = choose_game(
        mode,
        current_in_progress=current.game.status == WordleStatus.IN_PROGRESS.value,
        daily_finished=daily is not None and daily.game.status != WordleStatus.IN_PROGRESS.value,
        round_open=open_round is not None and open_round.puzzle_date == puzzle.puzzle_date,
    )
    if choice is PlayChoice.CURRENT:
        return Played(current=current, choice=choice)
    if choice is PlayChoice.DAILY:
        shown = daily if daily is not None else await _daily(db, owner_id, puzzle)
        return Played(current=_with_answer(await _touch(db, shown.game), puzzle), choice=choice)
    if choice is PlayChoice.OPEN_ROUND and open_round is not None:
        return Played(current=_with_answer(await _touch(db, open_round), puzzle), choice=choice)
    return Played(current=await _new_round(db, owner_id, puzzle, rng or _RANDOM), choice=PlayChoice.NEW_ROUND)


async def _daily_if_started(db: AsyncSession, owner_id: str, puzzle: WordlePuzzle) -> CurrentGame | None:
    game = await db.scalar(
        select(WordleGame)
        .where(
            WordleGame.owner_id == owner_id,
            WordleGame.puzzle_date == puzzle.puzzle_date,
            WordleGame.kind == WordleKind.DAILY.value,
        )
        .execution_options(populate_existing=True)
    )
    return None if game is None else _with_answer(game, puzzle)


async def reset_round(db: AsyncSession, game: WordleGame) -> WordleGame:
    """Start a round over with the same word: its guesses are deleted and it is in progress again."""
    await _drop_open_rounds(db, game.owner_id, keep=game.id)
    await db.execute(delete(WordleGuess).where(WordleGuess.game_id == game.id))
    await db.execute(
        update(WordleGame)
        .where(WordleGame.id == game.id)
        .values(status=WordleStatus.IN_PROGRESS.value, updated_at=_now())
    )
    await db.commit()
    await db.refresh(game)
    return game
