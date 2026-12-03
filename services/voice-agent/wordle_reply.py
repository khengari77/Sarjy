"""The reply to a recorded Wordle guess: the facts the model words it from, and the check that keeps it honest.

Pure functions. Every fact comes from the server's stored game (``guess_facts`` in the API's Wordle tools): the
guessed word, its marks, the guesses used and left, the outcome and, only once the game is won or lost, the answer.
The model words a short reaction around them; ``reply_contradicts`` rejects a reply that drops the word, claims an
outcome or count that is not the stored one, misstates a mark or talks about the answer mid-game, and the worker
then speaks the server's own line instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

MARKS: Final = frozenset({"green", "yellow", "gray"})
STATUSES: Final = frozenset({"in_progress", "won", "lost"})
# How the user-side note for a guess recorded outside the call's speech names its source ("via" on the notice).
SOURCES: Final = {"typed": "typed on the Wordle board", "voice": "spoken Wordle guess"}

NUMBERS: Final = {"no": 0, "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_NUMBER = r"(\d|no|zero|one|two|three|four|five|six)"
WIN_CLAIM: Final = re.compile(
    r"\byou(?:'ve| have)? (?:won|win|got it|solved it|cracked it|nailed it)\b|\bwell done\b|\bcongrat|\bsolved\b"
    r"|\bthat's the word\b",
    re.IGNORECASE,
)
OUT_CLAIM: Final = re.compile(
    r"\bout of (?:guesses|attempts|tries)\b|\bno (?:more )?(?:guesses|attempts|tries) left\b|\byou lost\b",
    re.IGNORECASE,
)
LEFT_CLAIM: Final = re.compile(
    r"\b" + _NUMBER + r"\s+(?:more\s+)?(?:guess(?:es)?|attempts?|tries|try)\s+(?:left|remaining|to go)\b", re.IGNORECASE
)
USED_CLAIM: Final = re.compile(r"\bin\s+" + _NUMBER + r"\s+(?:guess(?:es)?|attempts?|tries|try)\b", re.IGNORECASE)
# After a win a bare "in four" is the count too ("You got it in four!").
WON_IN_CLAIM: Final = re.compile(r"\bin\s+(\d|one|two|three|four|five|six)\b", re.IGNORECASE)
_SPOT = r"(?:spot|place|position)s?"
# Mark words and what each may describe ("in the word" fits a green or a yellow letter).
MARK_WORDS: Final = (
    (r"green|(?:in the )?(?:correct|right) " + _SPOT + r"|correct", frozenset({"green"})),
    (r"yellow|present|(?:in the )?wrong " + _SPOT + r"|elsewhere", frozenset({"yellow"})),
    (r"gr[ae]y|absent|not in the word", frozenset({"gray"})),
    (r"in the word", frozenset({"green", "yellow"})),
)
_MARK_PHRASE = "|".join(f"(?:{words})" for words, _ in MARK_WORDS)
# One capital letter, optionally quoted ("S", "'S'"), never part of a longer word.
_LETTER = r"[\"'\u2018\u201c]?(?<![A-Za-z])[A-Z](?![A-Za-z])[\"'\u2019\u201d]?"
# Capital letters named with a mark: "S green", "S is green", "S's green", "S and E are in the right spots",
# "the 'A' is in the wrong spot".
LETTER_CLAIM: Final = re.compile(
    r"(?P<letters>"
    + _LETTER
    + r"(?:(?:,\s*|,?\s+and\s+)"
    + _LETTER
    + r")*)(?:\s+(?:is|are|was|were)|'s)?\s+(?P<mark>(?i:"
    + _MARK_PHRASE
    + r"))\b"
)
COUNT_CLAIM: Final = re.compile(
    r"\b" + _NUMBER + r"\s+(?:letters?\s+)?(?:(?:are|is)\s+)?(?P<mark>greens?|yellows?|gr[ae]ys?)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class GuessResult:
    """One recorded guess and the game after it, exactly as the server stored them."""

    game_id: str
    word: str
    marks: tuple[str, ...]
    status: str
    guesses: int
    attempts_remaining: int
    spoken: str
    answer: str | None = None

    @property
    def key(self) -> tuple[str, int, str]:
        """Identifies the guess: one reply per key, so a repeated notice for it is ignored."""
        return (self.game_id, self.guesses, self.word)


def _word(value: object) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z]{5}", value) else None


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 6 else None


def guess_result(body: object) -> GuessResult | None:
    """The recorded guess in an API Wordle result, or ``None`` for anything else (a read-back, a repeat, an error).

    Only a body carrying every fact is accepted, so a partial or older result keeps the server's fixed line.
    """
    if not isinstance(body, dict) or body.get("status") not in STATUSES:
        return None
    marks = body.get("marks")
    word, answer = _word(body.get("word")), body.get("answer")
    guesses, left = _count(body.get("guesses")), _count(body.get("attempts_remaining"))
    spoken, game_id = body.get("spoken"), body.get("game_id")
    if (
        word is None
        or not isinstance(marks, list)
        or len(marks) != 5
        or not all(mark in MARKS for mark in marks)
        or not guesses
        or left is None
        or not (isinstance(spoken, str) and spoken)
        or not (isinstance(game_id, str) and game_id)
        or (answer is not None and _word(answer) is None)
        or (body["status"] == "lost" and answer is None)
    ):
        return None
    return GuessResult(game_id, word, tuple(marks), body["status"], guesses, left, spoken, answer)


def marks_text(result: GuessResult) -> str:
    return ", ".join(f"{letter} {mark}" for letter, mark in zip(result.word, result.marks, strict=True))


def outcome_text(result: GuessResult) -> str:
    if result.status == "won":
        return f"the user won today's Wordle in {result.guesses} guesses"
    if result.status == "lost":
        return f"the user is out of guesses and lost; the answer was {result.answer}"
    return f"{result.attempts_remaining} guesses left; the game goes on"


def application_note(result: GuessResult, via: str) -> str:
    """The user side of a turn the application opens for a guess made outside speech, with its stored result."""
    source = SOURCES.get(via, SOURCES["typed"])
    return f"({source}) {result.word}. Result: {marks_text(result)}; {outcome_text(result)}."


def reply_note(result: GuessResult) -> str:
    """The trusted instruction for the one model call that words the reply to a recorded guess."""
    rules = {
        "in_progress": "Never mention the answer and never hint at letters beyond these marks.",
        "won": "Congratulate them.",
        "lost": f"The game is over, so say the answer, {result.answer}.",
    }[result.status]
    return (
        f"The game just recorded the user's Wordle guess {result.word}. Stored result: {marks_text(result)} "
        "(green: right letter, right spot; yellow: in the word, wrong spot; gray: not in the word); "
        f"{outcome_text(result)}. Reply in one or two short spoken sentences: a brief natural reaction, then the "
        f"result. Say the word {result.word}. Use only these facts and state no other marks, counts or outcome. "
        f"{rules}"
    ).strip()


def _number(text: str) -> int:
    return int(text) if text.isdigit() else NUMBERS[text.lower()]


def _marks_for(phrase: str) -> frozenset[str]:
    lowered = phrase.lower()
    return next(marks for words, marks in MARK_WORDS if re.fullmatch(words, lowered))


def _wrong_letter_mark(text: str, result: GuessResult) -> bool:
    for claim in LETTER_CLAIM.finditer(text):
        allowed = _marks_for(claim["mark"])
        for letter in re.findall(r"[A-Z]", claim["letters"]):
            if not any(
                have == letter and mark in allowed for have, mark in zip(result.word, result.marks, strict=True)
            ):
                return True
    return False


def _wrong_mark_count(text: str, result: GuessResult) -> bool:
    for claim in COUNT_CLAIM.finditer(text):
        mark = claim["mark"].lower().rstrip("s").replace("grey", "gray")
        if _number(claim[1]) != result.marks.count(mark):
            return True
    return False


def _wrong_count(text: str, result: GuessResult) -> bool:
    left = any(_number(claim[1]) != result.attempts_remaining for claim in LEFT_CLAIM.finditer(text))
    used = any(_number(claim[1]) != result.guesses for claim in USED_CLAIM.finditer(text))
    won_in = result.status == "won" and any(
        _number(claim[1]) != result.guesses for claim in WON_IN_CLAIM.finditer(text)
    )
    return left or used or won_in


def _wrong_outcome(text: str, result: GuessResult) -> bool:
    if bool(WIN_CLAIM.search(text)) != (result.status == "won"):
        return True
    if result.status == "lost":
        return re.search(rf"\b{result.answer}\b", text, re.IGNORECASE) is None
    if result.status == "won":
        return OUT_CLAIM.search(text) is not None
    # Mid-game the model never knows the answer; any talk of it is a guess or a hint.
    return OUT_CLAIM.search(text) is not None or re.search(r"\banswer\b", text, re.IGNORECASE) is not None


def names_word(text: str, word: str) -> bool:
    """The guess is in the reply, as the word or spelled out letter by letter."""
    spelled = r"[\s,.-]*".join(word)
    return re.search(rf"\b(?:{word}|{spelled})\b", text, re.IGNORECASE) is not None


def reply_contradicts(text: str, result: GuessResult) -> bool:
    """True when the worded reply must not be spoken: it drops the guess or states anything but the stored result."""
    return (
        not text.strip()
        or not names_word(text, result.word)
        or _wrong_outcome(text, result)
        or _wrong_count(text, result)
        or _wrong_letter_mark(text, result)
        or _wrong_mark_count(text, result)
    )
