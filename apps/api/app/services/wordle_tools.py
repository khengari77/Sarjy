"""Model-facing Wordle tools: one reusable effect per tool call.

Every function returns a plain dict the model reads to word its spoken reply:
``message`` says exactly what happened and ``ui`` tells the voice worker how to
sync the web popup (it never carries the answer; the client refetches the
authoritative game). The answer appears in a result only once the server has
released it for a finished game.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.wordle import PlayChoice, PlayMode, WordleValidationError, guess_allowed, hint, normalize_guess
from app.services.wordle import (
    WordleServiceError,
    WordleSource,
    allowed_words,
    ensure_game,
    ensure_today,
    game_view,
    hint_words,
    submit_guess,
)
from app.services.wordle_rounds import current_game, play

DISABLED = {
    "status": "disabled",
    "spoken": "Wordle is switched off right now, so I can't start it.",
    "message": "Wordle is switched off in this deployment, so I cannot start or play it right now.",
}
REVEAL_HINT = "State only these facts, never marks or outcomes from memory. If the user wants the answer or to give up, they hear a hint instead; you must not state the answer."
# Actions whose result never reads the game. The model never resets directly: "reset" only asks the client to run
# the spoken confirmation.
FIXED_RESULTS = {
    "reset": {
        "status": "confirm_required",
        "ui": "confirm_reset",
        "spoken": "Reset today's game? Say yes to confirm.",
        "message": "Nothing was reset. The user is being asked to confirm by voice; wait for their answer.",
    },
    "close": {
        "status": "closed",
        "ui": "close",
        "spoken": "Closing Wordle.",
        "message": "The Wordle popup was closed. The game is saved.",
    },
}
ERROR_MESSAGES = {
    "WORDLE_GUESS_INVALID": "That is not a valid five-letter word guess. Ask the user for a five-letter word.",
    "WORDLE_NOT_IN_LIST": "That word is not in the Wordle word list; no attempt was used. Ask the user for another word.",
    "WORDLE_GAME_OVER": "Today's game is already finished, so no more guesses are possible.",
    "WORDLE_GUESS_CONFLICT": "The guess could not be recorded; ask the user to try again.",
    "WORDLE_REQUEST_CONFLICT": "The guess could not be recorded; ask the user to try again.",
    "WORDLE_GAME_CHANGED": "A new Wordle game started while the guess was on its way, so it was not counted. Ask the "
    "user to say the word again.",
}
UNAVAILABLE = "Today's Wordle puzzle is not available right now. Tell the user it is temporarily unavailable."


def _marks_text(word: str, marks: tuple[str, ...]) -> str:
    return f"{word}: " + ", ".join(f"{letter} {mark}" for letter, mark in zip(word, marks, strict=True))


def _spoken_board(view) -> str:
    return " ".join(
        f"{guess.word}: "
        + ", ".join(f"{letter} {mark}" for letter, mark in zip(guess.word, guess.marks, strict=True))
        + "."
        for guess in view.guesses
    )


def _spoken_guess(guess) -> str:
    return (
        f"{guess.word}: "
        + ", ".join(f"{letter} {mark}" for letter, mark in zip(guess.word, guess.marks, strict=True))
        + "."
    )


def spoken_for(view, *, prefix: str = "", scope: str = "latest") -> str:
    """The exact line the voice speaks: derived only from the stored game, never from model prose.

    ``scope`` picks how much of the board is read out: ``latest`` (only the newest guess, the default for a
    guess), ``board`` (every guess, for an explicit status request) or ``count`` (only the guesses left).
    """
    if view.status == "won":
        return f"{prefix}You got it in {len(view.guesses)} guesses. Well done."
    if view.status != "in_progress":
        return f"{prefix}Out of guesses. The answer was {view.answer}."
    left = f"{view.attempts_remaining} guesses left."
    if scope == "board":
        board = _spoken_board(view)
        return f"{prefix}{board} {left}".strip() if board else f"{prefix}{left}"
    if scope == "latest" and view.guesses:
        return f"{prefix}{_spoken_guess(view.guesses[-1])} {left}"
    return f"{prefix}{left}"


def guess_facts(view) -> dict:
    """The newest guess and the game's state as data, for the voice worker's worded reply and its checks.

    ``answer`` stays ``None`` until the game is won or lost, exactly like the stored view.
    """
    latest = view.guesses[-1] if view.guesses else None
    return {
        "game_id": view.id,
        "word": latest.word if latest else None,
        "marks": list(latest.marks) if latest else [],
        "guesses": len(view.guesses),
        "attempts_remaining": view.attempts_remaining,
        "answer": view.answer,
    }


def _game_name(view) -> str:
    return "this random Wordle round" if view.kind == "random" else "today's Wordle"


def describe_game(view) -> str:
    lines = [_marks_text(guess.word, guess.marks) for guess in view.guesses]
    board = "No guesses yet." if not lines else "Guesses so far: " + "; ".join(lines) + "."
    if view.status == "won":
        return f"The user won {_game_name(view)}. {board}"
    if view.status != "in_progress":
        return f"The user lost {_game_name(view)}; the answer was {view.answer}. {board}"
    return f"The game is in progress with {view.attempts_remaining} guesses left. {board} {REVEAL_HINT}"


def give_up_speech(view, answer: str) -> str:
    """What "I give up" or "reveal the answer" says: the answer once the game is over, otherwise a hint (owner, 3 Dec).

    The hint names a letter of the answer the player has not tried and a word to try ("You haven't tried A. How
    about Aster?"); it never states the answer of a game in progress.
    """
    if view.status != "in_progress":
        return f"The answer was {view.answer}."
    found = hint(answer, [guess.word for guess in view.guesses], hint_words())
    if found is None:
        return "Don't give up yet. You're close, so keep going."
    letter = f" You haven't tried {found.letter}." if found.letter else ""
    word = f" How about {found.word.title()}?" if found.word else ""
    return "Don't give up yet." + letter + word


@dataclass(frozen=True)
class _Shown:
    """The game a tool works on, its answer (for scoring only) and, for a random round, its id."""

    day: date
    view: object
    answer: str
    round_id: str | None = None
    choice: PlayChoice | None = None


async def _shown(
    db: AsyncSession,
    owner_id: str,
    source: WordleSource,
    timezone: str,
    *,
    rounds: bool = False,
    mode: PlayMode | None = None,
) -> _Shown:
    """Today's daily; with random rounds on, the game on screen, or the one ``mode`` asks to play."""
    puzzle = await ensure_today(db, source=source, timezone=timezone)
    day = date.fromisoformat(puzzle.puzzle_date)
    if not rounds:
        game = await ensure_game(db, owner_id=owner_id, day=day)
        return _Shown(day=day, view=await game_view(db, game, answer=puzzle.answer), answer=puzzle.answer)
    choice = None
    if mode is None:
        current = await current_game(db, owner_id=owner_id, puzzle=puzzle)
    else:
        played = await play(db, owner_id=owner_id, puzzle=puzzle, mode=mode)
        current, choice = played.current, played.choice
    return _Shown(
        day=day,
        view=await game_view(db, current.game, answer=current.answer),
        answer=current.answer,
        round_id=current.game.id if current.is_round else None,
        choice=choice,
    )


def _reset_or_hint(action: str, shown: _Shown) -> dict | None:
    """The whole result of ``reset`` (it only asks) and ``hint``; ``None`` for the other actions."""
    if action == "reset":
        if shown.round_id is None:
            return dict(FIXED_RESULTS["reset"])
        return {**FIXED_RESULTS["reset"], "spoken": "Start this round over? Say yes to confirm."}
    if action == "hint":
        return {
            "status": "hint",
            "ui": "open",
            "spoken": give_up_speech(shown.view, shown.answer),
            "message": "The user wanted to give up; they heard a hint, or the answer of a finished game. "
            "Never state the answer of a game in progress.",
        }
    return None


def _play_opening(shown: _Shown, mode: PlayMode | None) -> str:
    """The first words of a play's spoken line: which game is now on screen."""
    if shown.choice is PlayChoice.NEW_ROUND:
        return "Here's a random Wordle. "
    if shown.round_id is not None:
        return "Back to your random Wordle. "
    if shown.choice is PlayChoice.DAILY and mode is PlayMode.NEW:
        return "Today's Wordle comes first. "
    return "Today's Wordle is ready. "


def _error(code: str, *, word: str | None = None) -> dict:
    spoken = {
        "WORDLE_GUESS_INVALID": "I need a five-letter word.",
        "WORDLE_GAME_OVER": "Today's game is already finished.",
        "WORDLE_GAME_CHANGED": "The game changed, so that guess wasn't counted. Say it again.",
    }.get(code, "Today's Wordle isn't available right now.")
    if code == "WORDLE_NOT_IN_LIST" and word:
        spoken = f"{word} isn't in the word list. Try another word."
    return {"status": "error", "code": code, "message": ERROR_MESSAGES.get(code, UNAVAILABLE), "spoken": spoken}


async def wordle_tool(
    db: AsyncSession,
    *,
    action: str,
    owner_id: str,
    enabled: bool,
    source: WordleSource,
    timezone: str,
    word: str | None = None,
    request_id: str = "",
    confirm: bool = False,
    rounds: bool = False,
    mode: PlayMode | None = None,
) -> dict:
    """Run ``play``, ``guess``, ``status``, ``close``, ``reset`` (asks) or ``hint`` for the conversation owner.

    With ``rounds`` (WORDLE_RANDOM_ENABLED) every action works on the game on screen, and ``play`` shows the game
    ``mode`` asks for (``any`` when none is given).
    """
    if not enabled:
        return dict(DISABLED)
    if action in FIXED_RESULTS and not (rounds and action == "reset"):
        return dict(FIXED_RESULTS[action])
    try:
        play_mode = (mode or PlayMode.ANY) if rounds and action == "play" else None
        shown = await _shown(db, owner_id, source, timezone, rounds=rounds, mode=play_mode)
        view, day = shown.view, shown.day
        fixed = _reset_or_hint(action, shown)
        if fixed is not None:
            return fixed
        if action == "guess":
            if view.status != "in_progress":
                return {
                    **_error("WORDLE_GAME_OVER"),
                    "ui": "open",
                    "message": describe_game(view),
                    "spoken": spoken_for(view, scope="count"),
                }
            tried = (word or "").strip().upper()
            if any(guess.word == tried for guess in view.guesses):
                # An exact repeat (voice echo or a manual entry) never spends an attempt.
                return {
                    "status": "repeat",
                    "ui": "refresh",
                    "spoken": spoken_for(view, prefix=f"You already tried {tried}. No attempt used. ", scope="count"),
                    "message": f"The user already tried {tried}; no attempt was used. " + describe_game(view),
                }
            if confirm:
                try:
                    normalized = normalize_guess(word or "")
                except WordleValidationError as exc:
                    return _error(exc.code)
                if not guess_allowed(normalized, shown.answer, allowed_words()):
                    return _error("WORDLE_NOT_IN_LIST", word=normalized)
                letters = ", ".join(normalized)
                return {
                    "status": "confirm",
                    "ui": "confirm_guess",
                    "word": normalized,
                    "spoken": f"{letters}. Is that your guess?",
                    "message": f"Asked the user to confirm {normalized}. Nothing is recorded until they say yes.",
                }
            outcome = await submit_guess(
                db,
                owner_id=owner_id,
                day=day,
                answer=shown.answer,
                guess=word or "",
                request_id=f"tool-{request_id}",
                game_id=shown.round_id,
            )
            view = outcome.game
    except WordleServiceError as exc:
        return _error(exc.code, word=(word or "").strip().upper())
    prefix = ""
    if action == "play":
        prefix = (
            f"Started or resumed {_game_name(view)} and showed it. From now on every five-letter word the user says "
            "is a guess for submit_wordle_guess; do not call play_wordle again. "
        )
    return {
        # A recorded guess also carries its facts, so the worker can check the reply the model words for it.
        **(guess_facts(view) if action == "guess" else {}),
        "status": view.status,
        "ui": "open" if action != "status" else "refresh",
        "spoken": spoken_for(
            view,
            prefix=_play_opening(shown, play_mode) if action == "play" else "",
            scope={"play": "count", "status": "board"}.get(action, "latest"),
        ),
        "message": prefix + describe_game(view),
    }


async def wordle_latest(
    db: AsyncSession, *, owner_id: str, enabled: bool, source: WordleSource, timezone: str, rounds: bool = False
) -> dict:
    """Today's game for the voice worker after a guess recorded outside the call (typed on the board).

    Read-only and keyed to no turn: the worker reads it before it opens the turn that answers the guess. The marks,
    counts and outcome come only from the stored game; the answer only once it is won or lost.
    """
    if not enabled:
        return {"status": "disabled"}
    try:
        view = (await _shown(db, owner_id, source, timezone, rounds=rounds)).view
    except WordleServiceError as exc:
        return {"status": "error", "code": exc.code}
    return {**guess_facts(view), "status": view.status, "spoken": spoken_for(view)}
