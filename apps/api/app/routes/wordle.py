"""Owner-scoped Wordle HTTP adapter.

Responses never contain the answer while the game is in progress.  Logs and
errors carry codes and dates only; the answer is read from storage solely to
build a terminal response.
"""

import time
from collections import deque
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.wordle import PlayMode, WordleKind, WordleValidationError, resolve_puzzle_date
from app.services.wordle import (
    WORDLE_GAME_CHANGED,
    WordleServiceError,
    WordleSource,
    allowed_words,
    ensure_game,
    ensure_today,
    game_view,
    player_stats,
    reset_game,
    submit_guess,
)
from app.services.wordle_rounds import current_game, play, reset_round
from app.services.wordle_tools import give_up_speech

GUESS_LIMIT = 30
GUESS_WINDOW_SECONDS = 60.0


class GuessInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    guess: str = Field(min_length=1, max_length=20)
    request_id: str = Field(min_length=1, max_length=100)
    # The game the board shows (sent while random rounds are on): a guess never lands on another game.
    game_id: str | None = Field(default=None, min_length=1, max_length=36)


class PlayInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # "any": resume, else today's daily, else a random round; "daily": today's daily; "new": another word.
    mode: Literal["any", "daily", "new"] = "any"


class GuessCheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    word: str = Field(max_length=20)


class GuessRateLimiter:
    """Best-effort process-local guard; the six-attempt cap is the real limit."""

    def __init__(self, limit: int = GUESS_LIMIT, window: float = GUESS_WINDOW_SECONDS):
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = {}

    def allow(self, owner_id: str, now: float | None = None) -> bool:
        instant = time.monotonic() if now is None else now
        hits = self._hits.setdefault(owner_id, deque())
        while hits and hits[0] <= instant - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(instant)
        return True


def _game_payload(view) -> dict:
    payload: dict = {
        "id": view.id,
        "date": view.date,
        "status": view.status,
        "attempts_remaining": view.attempts_remaining,
        "guesses": [{"word": guess.word, "marks": list(guess.marks)} for guess in view.guesses],
    }
    if view.answer is not None:
        payload["answer"] = view.answer
    if view.kind == WordleKind.RANDOM.value:
        payload["kind"] = view.kind
    return payload


def _shown(puzzle_date: str, view, *, rounds: bool) -> dict:
    """The today/play/reset body; ``rounds`` tells the board it may offer another word (absent while off)."""
    body = {"date": puzzle_date, "available": True, "game": _game_payload(view)}
    if rounds:
        body["rounds"] = True
    return body


def _error(exc: WordleServiceError) -> HTTPException:
    return HTTPException(exc.status, detail={"code": exc.code})


async def _current_or_error(db: AsyncSession, *, owner_id: str, puzzle):
    try:
        return await current_game(db, owner_id=owner_id, puzzle=puzzle)
    except WordleServiceError as exc:
        raise _error(exc) from exc


async def _guess_target(
    db: AsyncSession, *, rounds: bool, owner_id: str, puzzle, game_id: str | None
) -> tuple[str, str | None]:
    """The answer a guess is scored against and, for a random round, the round's id (``None`` for the daily).

    With rounds on, a guess sent for a game that is no longer on screen is refused rather than moved to it.
    """
    if not rounds:
        return puzzle.answer, None
    shown = await current_game(db, owner_id=owner_id, puzzle=puzzle)
    if game_id is not None and game_id != shown.game.id:
        raise WordleServiceError(WORDLE_GAME_CHANGED, 409)
    return (shown.answer, shown.game.id) if shown.is_round else (puzzle.answer, None)


async def _game_or_unavailable(db: AsyncSession, *, owner_id: str, day: date):
    try:
        return await ensure_game(db, owner_id=owner_id, day=day)
    except WordleServiceError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from exc


def _scheduled_day(timezone: str) -> date:
    """Publisher-schedule date, used only when no puzzle row has been ingested.

    Enabled requests never call this: the stored puzzle's upstream date is
    authoritative, so the server clock cannot shift the game to another day.
    """
    try:
        return resolve_puzzle_date(datetime.now(UTC), timezone)
    except WordleValidationError as exc:
        raise HTTPException(503, detail={"code": exc.code}) from exc


def _register_reset_route(app, *, config: Settings, database, identity, source: WordleSource, limiter):
    @app.post("/v1/wordle/reset")
    async def reset(user=Depends(identity), db: AsyncSession = Depends(database)):
        """Delete today's game for the owner (same puzzle, replayable) and return the fresh empty game."""
        if not config.wordle_enabled:
            raise HTTPException(503, detail={"code": "WORDLE_DISABLED"})
        if not limiter.allow(user.id):
            raise HTTPException(429, detail={"code": "WORDLE_RATE_LIMITED"})
        try:
            puzzle = await ensure_today(db, source=source, timezone=config.wordle_timezone)
        except WordleServiceError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc
        day = date.fromisoformat(puzzle.puzzle_date)
        if config.wordle_rounds:
            shown = await _current_or_error(db, owner_id=user.id, puzzle=puzzle)
            if shown.is_round:
                game = await reset_round(db, shown.game)
                view = await game_view(db, game, answer=shown.answer)
                return _shown(puzzle.puzzle_date, view, rounds=True)
        await reset_game(db, owner_id=user.id, day=day)
        game = await _game_or_unavailable(db, owner_id=user.id, day=day)
        view = await game_view(db, game, answer=puzzle.answer)
        return _shown(puzzle.puzzle_date, view, rounds=config.wordle_rounds)


async def _ensure_today(db: AsyncSession, *, config: Settings, source: WordleSource):
    try:
        return await ensure_today(db, source=source, timezone=config.wordle_timezone)
    except WordleServiceError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from exc


def register_wordle_routes(app, *, config: Settings, database, identity, source: WordleSource):
    limiter = GuessRateLimiter()
    _register_reset_route(app, config=config, database=database, identity=identity, source=source, limiter=limiter)
    _register_player_routes(app, config=config, database=database, identity=identity, source=source, limiter=limiter)
    _register_check_route(app, config=config, database=database, identity=identity, source=source)
    _register_hint_route(app, config=config, database=database, identity=identity, source=source)
    _register_play_route(app, config=config, database=database, identity=identity, source=source, limiter=limiter)
    _register_stats_route(app, config=config, database=database, identity=identity)
    return limiter


def _register_play_route(app, *, config: Settings, database, identity, source: WordleSource, limiter):
    @app.post("/v1/wordle/play")
    async def play_wordle(body: PlayInput, user=Depends(identity), db: AsyncSession = Depends(database)):
        """Show the game the user asked for: today's daily first, then random rounds (WORDLE_RANDOM_ENABLED)."""
        if not config.wordle_enabled:
            raise HTTPException(503, detail={"code": "WORDLE_DISABLED"})
        if not config.wordle_random_enabled:
            raise HTTPException(404, detail={"code": "WORDLE_RANDOM_DISABLED"})
        if not limiter.allow(user.id):
            raise HTTPException(429, detail={"code": "WORDLE_RATE_LIMITED"})
        puzzle = await _ensure_today(db, config=config, source=source)
        try:
            played = await play(db, owner_id=user.id, puzzle=puzzle, mode=PlayMode(body.mode))
        except WordleServiceError as exc:
            raise _error(exc) from exc
        view = await game_view(db, played.current.game, answer=played.current.answer)
        return _shown(puzzle.puzzle_date, view, rounds=True)


def _register_player_routes(app, *, config: Settings, database, identity, source: WordleSource, limiter):
    async def ensure(db: AsyncSession):
        return await _ensure_today(db, config=config, source=source)

    @app.get("/v1/wordle/today")
    async def today(user=Depends(identity), db: AsyncSession = Depends(database)):
        if not config.wordle_enabled:
            day = _scheduled_day(config.wordle_timezone)
            return {"date": day.isoformat(), "available": False, "game": None, "code": "WORDLE_DISABLED"}
        try:
            puzzle = await ensure(db)
        except HTTPException as exc:
            day = _scheduled_day(config.wordle_timezone)
            return {"date": day.isoformat(), "available": False, "game": None, "code": exc.detail["code"]}
        if config.wordle_rounds:
            # Today's daily or the random round on screen.
            shown = await _current_or_error(db, owner_id=user.id, puzzle=puzzle)
            return _shown(puzzle.puzzle_date, await game_view(db, shown.game, answer=shown.answer), rounds=True)
        # The ingested row carries the publisher's date; never recompute it.
        game = await _game_or_unavailable(db, owner_id=user.id, day=date.fromisoformat(puzzle.puzzle_date))
        return {
            "date": puzzle.puzzle_date,
            "available": True,
            "game": _game_payload(await game_view(db, game, answer=puzzle.answer)),
        }

    @app.post("/v1/wordle/guesses")
    async def guess(body: GuessInput, user=Depends(identity), db: AsyncSession = Depends(database)):
        if not config.wordle_enabled:
            raise HTTPException(503, detail={"code": "WORDLE_DISABLED"})
        if not limiter.allow(user.id):
            raise HTTPException(429, detail={"code": "WORDLE_RATE_LIMITED"})
        puzzle = await ensure(db)
        try:
            answer, game_id = await _guess_target(
                db, rounds=config.wordle_rounds, owner_id=user.id, puzzle=puzzle, game_id=body.game_id
            )
            outcome = await submit_guess(
                db,
                owner_id=user.id,
                day=date.fromisoformat(puzzle.puzzle_date),
                answer=answer,
                guess=body.guess,
                request_id=body.request_id,
                game_id=game_id,
            )
        except WordleServiceError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc
        payload = _game_payload(outcome.game)
        payload["marks"] = list(outcome.marks)
        return payload


def _register_stats_route(app, *, config: Settings, database, identity):
    @app.get("/v1/wordle/stats")
    async def stats(user=Depends(identity), db: AsyncSession = Depends(database)):
        if not config.wordle_enabled:
            raise HTTPException(503, detail={"code": "WORDLE_DISABLED"})
        result = await player_stats(db, owner_id=user.id)
        return {
            "played": result.played,
            "won": result.won,
            "current_streak": result.current_streak,
            "max_streak": result.max_streak,
        }


def _register_hint_route(app, *, config: Settings, database, identity, source: WordleSource):
    @app.get("/v1/wordle/hint")
    async def hint(user=Depends(identity), db: AsyncSession = Depends(database)):
        """What "reveal the answer" or "I give up" says: a hint mid-game, the answer only once the game is over."""
        if not config.wordle_enabled:
            raise HTTPException(503, detail={"code": "WORDLE_DISABLED"})
        puzzle = await _ensure_today(db, config=config, source=source)
        if config.wordle_rounds:
            shown = await _current_or_error(db, owner_id=user.id, puzzle=puzzle)
            return {"spoken": give_up_speech(await game_view(db, shown.game, answer=shown.answer), shown.answer)}
        game = await _game_or_unavailable(db, owner_id=user.id, day=date.fromisoformat(puzzle.puzzle_date))
        return {"spoken": give_up_speech(await game_view(db, game, answer=puzzle.answer), puzzle.answer)}


def _register_check_route(app, *, config: Settings, database, identity, source: WordleSource):
    @app.post("/v1/wordle/guesses/check")
    async def check(body: GuessCheckInput, user=Depends(identity), db: AsyncSession = Depends(database)):
        """Report whether a word would be accepted as a guess; records nothing."""
        if not config.wordle_enabled:
            raise HTTPException(503, detail={"code": "WORDLE_DISABLED"})
        await _ensure_today(db, config=config, source=source)
        word = body.word.strip().upper()
        # List membership only: comparing against today's answer here would let a caller probe for it.
        # A real guess still always accepts the answer (submit_guess).
        return {"word": word, "allowed": word in allowed_words()}
