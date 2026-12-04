"""Pure Wordle rules: puzzle dates, answer validation and two-pass scoring.

Nothing here performs I/O.  The answer is never logged or returned by these
helpers; callers decide when a terminal state permits revealing it.
"""

from __future__ import annotations

import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WORDLE_LENGTH: Final = 5
MAX_ATTEMPTS: Final = 6
ANSWER_PATTERN: Final = re.compile(r"^[A-Z]{5}$")


class WordleStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    WON = "won"
    LOST = "lost"


class WordleKind(StrEnum):
    """A daily game plays the publisher's puzzle of the day; a random round (WORDLE_RANDOM_ENABLED) its own word."""

    DAILY = "daily"
    RANDOM = "random"


class PlayMode(StrEnum):
    """What the user asked for (owner, 4 Dec).

    ``any`` is a plain "play Wordle" or "a random round"; ``daily`` names today's puzzle; ``new`` asks for another word
    ("another one", the board's New word button).
    """

    ANY = "any"
    DAILY = "daily"
    NEW = "new"


class PlayChoice(StrEnum):
    CURRENT = "current"
    DAILY = "daily"
    OPEN_ROUND = "open_round"
    NEW_ROUND = "new_round"


class WordleMark(StrEnum):
    GREEN = "green"
    YELLOW = "yellow"
    GRAY = "gray"


class WordleValidationError(ValueError):
    """Raised when a puzzle date, answer or guess violates the Wordle contract."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def resolve_puzzle_date(instant: datetime, timezone: str) -> date:
    """Return the calendar date of ``instant`` in the configured timezone."""
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise WordleValidationError("WORDLE_TIMEZONE_INVALID") from exc
    return instant.astimezone(zone).date()


def validate_answer(value: object) -> str:
    """Validate and canonicalise a source answer to five uppercase A-Z letters.

    Case is untrusted input: the source may publish ``crane`` or ``CrAnE``.
    Stored answers are always uppercase because scoring compares against them.
    """
    if not isinstance(value, str):
        raise WordleValidationError("WORDLE_ANSWER_INVALID")
    normalized = value.strip().upper()
    if ANSWER_PATTERN.fullmatch(normalized) is None:
        raise WordleValidationError("WORDLE_ANSWER_INVALID")
    return normalized


def normalize_guess(value: object) -> str:
    """Normalize a player guess to uppercase and validate its shape."""
    if not isinstance(value, str):
        raise WordleValidationError("WORDLE_GUESS_INVALID")
    normalized = value.strip().upper()
    if ANSWER_PATTERN.fullmatch(normalized) is None:
        raise WordleValidationError("WORDLE_GUESS_INVALID")
    return normalized


def guess_allowed(word: str, answer: str, allowed: frozenset[str]) -> bool:
    """Return whether ``word`` may be submitted: a listed guess or today's answer."""
    try:
        normalized = normalize_guess(word)
        validated_answer = validate_answer(answer)
    except WordleValidationError:
        return False
    return normalized in allowed or normalized == validated_answer


def score_guess(answer: str, guess: str) -> tuple[WordleMark, ...]:
    """Score one guess with the two-pass duplicate-letter rule.

    Greens are assigned first and removed from the answer pool.  Yellows are
    then assigned left-to-right while each remaining answer letter can be
    consumed at most once, so repeated guess letters never over-match.
    """
    validated_answer = validate_answer(answer)
    normalized_guess = normalize_guess(guess)
    marks: list[WordleMark] = [WordleMark.GRAY] * WORDLE_LENGTH
    remaining: dict[str, int] = {}
    for position, letter in enumerate(validated_answer):
        if normalized_guess[position] == letter:
            marks[position] = WordleMark.GREEN
        else:
            remaining[letter] = remaining.get(letter, 0) + 1
    for position, letter in enumerate(normalized_guess):
        if marks[position] is WordleMark.GREEN:
            continue
        available = remaining.get(letter, 0)
        if available:
            marks[position] = WordleMark.YELLOW
            remaining[letter] = available - 1
    return tuple(marks)


def status_after_guess(answer: str, guess: str, attempt: int) -> WordleStatus:
    """Return the game status after ``attempt`` has been scored."""
    validated_answer = validate_answer(answer)
    normalized_guess = normalize_guess(guess)
    if not 1 <= attempt <= MAX_ATTEMPTS:
        raise WordleValidationError("WORDLE_ATTEMPT_INVALID")
    if normalized_guess == validated_answer:
        return WordleStatus.WON
    if attempt == MAX_ATTEMPTS:
        return WordleStatus.LOST
    return WordleStatus.IN_PROGRESS


# A hint word may share at most this many positions with the answer, so it helps without nearly giving it away.
HINT_MAX_SHARED: Final = 3


@dataclass(frozen=True)
class WordleHint:
    """A letter of the answer the player has not tried, and a word to try next (either may be missing)."""

    letter: str | None
    word: str | None


def hint(answer: str, guesses: Sequence[str], allowed: Iterable[str]) -> WordleHint | None:
    """A nudge for a player who wants to give up mid-game, never the answer itself (owner, 3 Dec).

    The letter is the first letter of the answer that no guess has used. The word is a listed word that is not the
    answer and not already guessed, contains that letter, would have given every past guess exactly the marks it got
    (so it fits everything the player knows), and shares the most positions with the answer up to ``HINT_MAX_SHARED``.
    When no such word has the letter, the letter is not named (it could single out the answer) and any fitting word
    is offered instead. Ties go to the alphabetically first word, so the same game always gets the same hint.
    """
    solution = validate_answer(answer)
    tried = [normalize_guess(guess) for guess in guesses]
    used = {letter for guess in tried for letter in guess}
    letter = next((letter for letter in solution if letter not in used), None)
    seen = [(guess, score_guess(solution, guess)) for guess in tried]

    def shared(word: str) -> int:
        return sum(a == b for a, b in zip(word, solution, strict=True))

    words = sorted(allowed)

    def pick(required: str | None) -> str | None:
        best: tuple[int, str] | None = None
        for word in words:
            if word == solution or word in tried or (required is not None and required not in word):
                continue
            overlap = shared(word)
            if overlap > HINT_MAX_SHARED or (best is not None and overlap <= best[0]):
                continue
            if all(score_guess(word, guess) == marks for guess, marks in seen):
                best = (overlap, word)
        return best[1] if best is not None else None

    # The letter is named only together with a fitting word that also holds it, so it never singles out the answer:
    # with four greens the one untried letter would spell it (SLANT guessed, PLANT the answer: "You haven't tried P").
    word = pick(letter) if letter is not None else None
    if word is None:
        letter = None
        word = pick(None)
    if letter is None and word is None:
        return None
    return WordleHint(letter=letter, word=word)


def choose_game(mode: PlayMode, *, current_in_progress: bool, daily_finished: bool, round_open: bool) -> PlayChoice:
    """Which game a request to play shows (owner, 4 Dec): today's daily comes first, then random rounds.

    - ``daily`` always shows today's daily, even once it is finished.
    - ``any`` resumes the game on screen while it is in progress; otherwise it shows today's daily until that is won
      or lost, then the open random round, then a new one.
    - ``new`` skips the resume: today's daily while it is unfinished, otherwise a new round (the open one is dropped).
    """
    if mode is PlayMode.DAILY:
        return PlayChoice.DAILY
    if mode is PlayMode.ANY and current_in_progress:
        return PlayChoice.CURRENT
    if not daily_finished:
        return PlayChoice.DAILY
    if mode is PlayMode.ANY and round_open:
        return PlayChoice.OPEN_ROUND
    return PlayChoice.NEW_ROUND


def pick_round_answer(words: Sequence[str], used: Iterable[str], rng: random.Random) -> str:
    """A random round's answer: a word the player has not had yet, or any word once every one has been used."""
    if not words:
        raise WordleValidationError("WORDLE_ROUND_WORDS_EMPTY")
    seen = frozenset(used)
    fresh = [word for word in words if word not in seen]
    return validate_answer(rng.choice(fresh or list(words)))
