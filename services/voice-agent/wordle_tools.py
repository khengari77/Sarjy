"""Model-facing Wordle function tools, mixed into the Sarjy agent.

Like the weather tool, the model decides when to call them. Each call posts to
``/internal/agent/tool/wordle-*`` (the server owns the game and the answer) and
then tells the web client to open or refresh the popup over ``sarjy.wordle``.
The data message carries no game state: the client refetches the authoritative
board, so the answer can never leak through it.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import Any, Final

import httpx
from app.domain.tool_operations import operation_key
from livekit.agents import RunContext, function_tool
from wordle_reply import GuessResult, guess_result

NOT_SAID = (
    "This was not a guess: the user did not say that word. Ignore this tool, answer what they actually said "
    "normally, and do not mention guesses, marks or counts."
)
WORDLE_FAILED = "The Wordle tool failed. Tell the user you could not do that right now; do not guess the outcome."


async def publish_wordle(room, action: str, word: str | None = None) -> None:
    """Tell the web client to open, refresh or close the Wordle popup, or to await a yes for ``word``."""
    payload = {"action": action} if word is None else {"action": action, "word": word}
    await room.local_participant.publish_data(json.dumps(payload).encode(), reliable=True, topic="sarjy.wordle")


# The five model-facing Wordle tools; none is offered while the popup is closed.
WORDLE_GAME_TOOLS: Final = frozenset(
    {"play_wordle", "submit_wordle_guess", "wordle_status", "reset_wordle", "close_wordle"}
)
# Command detail the API returns when Jev hears a loose request to play (app.domain.ui_routing.WORDLE_OPEN_DETAIL).
WORDLE_OPEN_DETAIL: Final = "WORDLE_OPEN"
# With random rounds on: a request that named today's puzzle (WORDLE_OPEN_DAILY_DETAIL) opens the daily even when it
# is done, or while a round is on screen.
WORDLE_OPEN_DAILY_DETAIL: Final = "WORDLE_OPEN_DAILY"
# Command details the API returns when Jev hears a game action while the popup is open
# (app.domain.ui_routing.WORDLE_GAME_DETAILS), mapped to the direct Wordle action that does it. Reveal (giving up)
# runs the server's hint: a hint mid-game, the answer once the game is over.
WORDLE_GAME_ACTIONS: Final[dict[str, str]] = {
    "WORDLE_RESET": "wordle-reset",
    "WORDLE_CLOSE": "wordle-close",
    "WORDLE_STATUS": "wordle-status",
    "WORDLE_HISTORY": "wordle-status",
    "WORDLE_REVEAL": "reveal",  # giving up: a hint mid-game, the answer once the game is over
    "WORDLE_ANOTHER": "another",  # random rounds on: another word (today's daily first while it is unfinished)
}
POPUP_FAILED: Final = "The popup could not be updated; the game state is saved."
# Spoken when Jev hears "let's play Wordle" while the popup is already open and the board cannot be read.
WORDLE_ALREADY_OPEN: Final = "Your Wordle is already open. Go ahead and say your guess."
# The game prompt's reply for anything unrelated while the popup is open (app.domain.policy.WORDLE_MODE_NUDGE); the
# worker also speaks it when it replaces model prose that tried to play the game itself.
WORDLE_MODE_NUDGE: Final = "We're playing Wordle. Say a five-letter guess, or say close Wordle to chat."
# Spoken for a bare yes/no while no read-back or reset question is waiting.
NO_GUESS_WAITING: Final = "There's no guess waiting — say or spell a five-letter word."
# Replaces any line that asks for a guess once today's game is won or lost.
WORDLE_FINISHED_NUDGE: Final = "Today's Wordle is finished. Say close Wordle to go back to chat."
# The same once a game is over while random rounds are on: another word is one request away.
WORDLE_FINISHED_ROUNDS_NUDGE: Final = (
    "This Wordle is finished. Say another one for a new word, or close Wordle to chat."
)
WORDLE_UI_ACTIONS: Final = frozenset({"open", "refresh", "close", "confirm_reset", "confirm_guess"})


class WordleTools:
    backend: httpx.AsyncClient
    current_turn: str | None
    publish_wordle: Any
    wordle_spoken: dict[str, list[str]]
    wordle_calls: set[str]
    current_text: str
    wordle_active: Any
    wordle_finished: Any
    # A guess recorded this turn (by the turn, keyed like ``wordle_spoken``): the reply is worded from it.
    wordle_recorded: dict[str, GuessResult]
    # The last guess the call answered (``GuessResult.key``); a board notice for the same guess is not answered again.
    wordle_reacted: tuple[str, int, str] | None

    async def _wordle_direct(self, path: str, *, turn: str | None = None, **arguments: Any) -> str | None:
        """Run a Wordle tool without the model; returns the exact line to speak (None on failure).

        ``turn`` is the turn being answered; it defaults to ``current_turn``, which a later
        utterance may already have moved, so callers that know their turn must pass it.
        """
        turn = turn or self.current_turn
        stub = SimpleNamespace(function_call=SimpleNamespace(call_id=f"direct-{path}"))
        await self._wordle_tool(path, stub, turn=turn, **arguments)  # type: ignore[arg-type]
        spoken = self.wordle_spoken.pop(turn or "", [])
        return " ".join(spoken) or None

    async def _wordle_tool(self, path: str, ctx: RunContext, *, turn: str | None = None, **arguments: Any) -> str:
        turn = turn or self.current_turn
        if not turn:
            raise ValueError("TOOL_TURN_REQUIRED")
        word = arguments.get("word")
        if (
            path == "wordle-guess"
            and word is not None
            and (not has_guess_candidate(self.current_text) or not said_word(self.current_text, word))
        ):
            return NOT_SAID
        call_id = getattr(ctx.function_call, "call_id", "")
        self.wordle_calls.add(turn)
        try:
            response = await self.backend.post(
                f"/internal/agent/tool/{path}",
                json={
                    **arguments,
                    "turn_id": turn,
                    "request_id": operation_key(turn, call_id),
                },
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            return WORDLE_FAILED
        if not isinstance(body, dict):
            return WORDLE_FAILED
        recorded = guess_result(body) if path == "wordle-guess" else None
        if recorded is not None:
            self.wordle_recorded[turn] = recorded
            self.wordle_reacted = recorded.key
        spoken = body.get("spoken")
        spoken_lines = self.wordle_spoken.setdefault(turn, []) if isinstance(spoken, str) and spoken else None
        if spoken_lines is not None:
            spoken_lines.append(spoken)
        ui = body.get("ui")
        if self.publish_wordle is not None and ui in WORDLE_UI_ACTIONS:
            try:
                if ui == "confirm_guess":
                    # The client arms the spoken yes/no for this word; nothing is recorded until the user says yes.
                    await self.publish_wordle(ui, str(body.get("word") or ""))
                else:
                    await self.publish_wordle(ui)
            except Exception:
                # The spoken line must not claim a popup the user cannot see.
                if spoken_lines is not None:
                    spoken_lines.append(POPUP_FAILED)
                return f"{body.get('message', '')} ({POPUP_FAILED})"
        return str(body.get("message") or WORDLE_FAILED)

    @function_tool()
    async def play_wordle(self, ctx: RunContext):
        """Start or resume the user's daily Wordle and show the popup. Call it ONLY when the user asks to play Wordle and no game is open (for example "can we play the daily Wordle?"). Never call it while a game is open, and never for a guess."""
        if self.wordle_active():
            return "A Wordle game is already open. Do not start it again; ask for their guess."
        return await self._wordle_tool("wordle-play", ctx)

    @function_tool()
    async def submit_wordle_guess(self, ctx: RunContext, word: str):
        """Submit the user's Wordle guess (for example "I think the word might be crane" or "sauce, s a u c e"). Call it whenever the user's latest message contains a five-letter word or spelled-out letters meant as a guess, and pass exactly those letters as one word; the tool itself reads a spoken word back for a yes, so never read letters back or ask for confirmation yourself. Never call it for anything else (questions, chat, greetings, hints, closing) and never reuse an earlier word. Marks, guesses left and outcomes come only from this tool's result."""
        # A spoken word is read back for a yes first (speech-to-text mishears words), and so are letters that came
        # with a negation, a question or other words: only a clean spelling counts at once.
        return await self._wordle_tool("wordle-guess", ctx, word=word, confirm=not counts_at_once(self.current_text))

    @function_tool()
    async def wordle_status(self, ctx: RunContext):
        """Read the user's Wordle status: guesses so far with letter feedback, and guesses left. Use it whenever the user asks about their board or attempts; never answer those from memory."""
        return await self._wordle_tool("wordle-status", ctx)

    @function_tool()
    async def reset_wordle(self, ctx: RunContext):
        """Use when the user wants to start today's Wordle over in loose phrasing (for example "can we start Wordle over?"). It does NOT reset anything: it asks the user to confirm by voice, and only their spoken "yes" resets the game."""
        return await self._wordle_tool("wordle-reset", ctx)

    @function_tool()
    async def close_wordle(self, ctx: RunContext):
        """Close the Wordle popup when the user wants to stop playing or go back to chat. The game stays saved."""
        return await self._wordle_tool("wordle-close", ctx)


FILLER = frozenset(
    [
        "uh",
        "um",
        "uhm",
        "er",
        "hmm",
        "yeah",
        "yes",
        "okay",
        "ok",
        "so",
        "well",
        "no",
        "please",
        "my",
        "word",
        "is",
        "its",
        "it's",
        "i",
        "think",
        "guess",
        "try",
        "the",
        "a",
        "then",
        "maybe",
        "let's",
        "say",
        "it",
        "just",
    ]
)
# A read-back or confirmation question only the submit tool may speak: five single letters in a row ("S, A, U, C,
# E") or "is that your guess" / "is SAUCE your guess" / "say yes".
LETTER_RUN = re.compile(r"\b[a-z](?:[\s,.;:-]+[a-z]){4}\b", re.IGNORECASE)
CONFIRM_QUESTION = re.compile(
    r"\bis\s+(?:that|this|it|[a-z]{5})\s+(?:your|the)\s+(?:guess|word)\b|\bsay\s+yes\b", re.IGNORECASE
)
# A line that asks the user for a guess; wrong once the game is won or lost.
ASKS_FOR_GUESS = re.compile(
    r"five-letter|\b(?:say|spell|give|make|try|take)\b[^.!?]*\bguess\b",
    re.IGNORECASE,
)
STATE_CLAIM = re.compile(
    r"\b(green|yellow|gr[ae]y|correct position|wrong position|not in the word|you (?:won|lost|win|got it)|"
    r"out of (?:guesses|attempts))\b|\b(?:\d|zero|one|two|three|four|five|six)\s+(?:guesses|attempts|tries)\b",
    re.IGNORECASE,
)


# Words that turn spelled letters into a rejection or a doubt ("not s a u c e", "s a u c e is wrong").
NEGATIONS = frozenset(
    ["no", "nope", "nah", "not", "never", "wrong", "don't", "dont", "isn't", "isnt", "doesn't", "wasn't", "didn't"]
)
# First words that make an utterance a question even when speech-to-text drops the "?" ("is it s a u c e").
QUESTION_STARTS = frozenset(["is", "are", "was", "can", "could", "would", "should", "does", "do", "what"])


# How speech-to-text writes a letter said on its own. Deepgram runs with smart_format off, so "C R A N E" spoken
# slowly often arrives as "see are a en ee". A lookup, not a pattern: each entry is one spoken letter, and a word here
# counts as a letter only inside a run of five letters (``_spelled_run``), so "are you there" stays a sentence.
SPOKEN_LETTERS: Final[dict[str, str]] = {
    "ay": "a",
    "eh": "a",
    "bee": "b",
    "be": "b",
    "see": "c",
    "sea": "c",
    "cee": "c",
    "dee": "d",
    "ee": "e",
    "ef": "f",
    "eff": "f",
    "gee": "g",
    "aitch": "h",
    "haitch": "h",
    "eye": "i",
    "aye": "i",
    "jay": "j",
    "kay": "k",
    "el": "l",
    "ell": "l",
    "em": "m",
    "en": "n",
    "oh": "o",
    "owe": "o",
    "pee": "p",
    "pea": "p",
    "queue": "q",
    "cue": "q",
    "que": "q",
    "are": "r",
    "ar": "r",
    "ess": "s",
    "es": "s",
    "tea": "t",
    "tee": "t",
    "you": "u",
    "yew": "u",
    "yu": "u",
    "vee": "v",
    "ex": "x",
    "why": "y",
    "wye": "y",
    "zed": "z",
    "zee": "z",
}
# Two-word spoken letters, joined into one token before the run is read.
SPOKEN_PAIRS: Final[dict[tuple[str, str], str]] = {("double", "you"): "w", ("double", "u"): "w", ("double", "yu"): "w"}


def spoken_tokens(text: str) -> list[str]:
    """The utterance's word tokens, lower case, with a two-word spoken letter ("double you") joined into one letter."""
    raw = re.findall(r"[a-z']+", text.lower().replace("-", " "))
    tokens: list[str] = []
    for token in raw:
        pair = SPOKEN_PAIRS.get((tokens[-1], token)) if tokens else None
        if pair is not None:
            tokens[-1] = pair
        else:
            tokens.append(token)
    return tokens


def _letter(token: str) -> str | None:
    return token if len(token) == 1 else SPOKEN_LETTERS.get(token)


def _without_stutter(letters: str) -> str | None:
    """Six spelled letters with one doubled letter ("G G R E A T": the first letter heard twice) as the five, or ``None``.

    Only when exactly one five-letter result exists, so a word with its own double letter stays ambiguous and is
    not guessed at. The result is always read back for a yes, never counted at once.
    """
    found = {letters[:i] + letters[i + 1 :] for i in range(len(letters) - 1) if letters[i] == letters[i + 1]}
    return found.pop() if len(letters) == 6 and len(found) == 1 else None


def _spelled_run(raw: list[str]) -> tuple[str, int, int, bool] | None:
    """The one run of exactly five letter tokens as (letters, start, end, repaired), or ``None``.

    ``repaired`` marks a run of six with one letter heard twice, read as the five (``_without_stutter``).

    A letter token is a single letter or a spoken letter (``SPOKEN_LETTERS``: "see" is C). A longer run first drops
    a leading pronoun ("I c r a n e"), then spoken-letter words at its edges ("oh c r a n e"), which are then judged
    as ordinary words. A single letter outside the run must be a filler ("a", "i"); anything
    else, or a second run, means the utterance is not a clean spelling. A spoken-letter word outside a run is just a
    word ("are you there").
    """
    runs: list[tuple[str, int, int]] = []
    strays: list[str] = []
    start = 0
    current: list[str] = []
    for index, token in enumerate([*raw, ""]):
        if _letter(token) is not None:
            if not current:
                start = index
            current.append(token)
            continue
        if not current:
            continue
        first, last = start, index
        if last - first > 5 and raw[first] == "i":
            first += 1
        while last - first > 5 and len(raw[first]) > 1:
            first += 1
        while last - first > 5 and len(raw[last - 1]) > 1:
            last -= 1
        letters = "".join(_letter(t) or "" for t in raw[first:last]).upper()
        repaired = _without_stutter(letters) if last - first == 6 else None
        if last - first == 5:
            runs.append((letters, first, last, False))
        elif repaired is not None:
            runs.append((repaired, first, last, True))
        else:
            strays.extend(t for t in current if len(t) == 1)
        current = []
    if len(runs) != 1 or any(t not in FILLER for t in strays):
        return None
    return runs[0]


def _could_be_spoken_as(word: str, letters: str) -> bool:
    """A word that can be how the spelled guess was said aloud ("source" for SAUCE): same first letter, similar length."""
    return word.isalpha() and word[0] == letters[0].lower() and 3 <= len(word) <= 8


def _spelled_guess(text: str) -> tuple[str, bool] | None:
    """Five spelled letters the utterance plainly offers as a guess, as (letters, needs_confirmation), or ``None``.

    Besides fillers, at most two other words may come with the letters, each one a possible spoken form of them
    ("Source, s a u c e" is how speech-to-text hears "Sauce, S A U C E"), or a negation of an earlier, different
    word ("No, not crane, c r a n e"). A question, a negation of the letters themselves ("not s a u c e", "s a u c e
    is wrong") or any other word ("my initials are j r r t k") is not a guess: the model decides. A negation of
    another word, or a question opening ("is it s a u c e"), means the guess is read back for a yes instead of
    counting at once.
    """
    raw = spoken_tokens(text)
    found = _spelled_run(raw)
    if found is None or "?" in text:
        return None
    letters, start, end, repaired = found
    before = [t for t in raw[:start] if len(t) > 1 and (t not in FILLER or t in NEGATIONS)]
    after = [t for t in raw[end:] if len(t) > 1 and (t not in FILLER or t in NEGATIONS)]
    if any(t in NEGATIONS for t in after) or (before and before[-1] in NEGATIONS - {"no", "nope", "nah"}):
        return None
    others = {t for t in before + after if t not in {"no", "nope", "nah"}}
    if len(others) > 2 or not all(t in NEGATIONS or _could_be_spoken_as(t, letters) for t in others):
        return None
    return letters, repaired or raw[0] in QUESTION_STARTS or any(t in NEGATIONS for t in before)


def spelling_miscount(text: str) -> list[str] | None:
    """The spelled letters when the utterance spells a run of four or more single letters that is not five, else ``None``.

    Owner, 3 Dec: spelling "g r e a t" continuously was heard as "G g r e a t." and nothing answered. Such a turn now
    gets a re-prompt naming what was heard instead of silence. Only single letters count here, so ordinary words
    that sound like letters ("I owe you a tea") never trigger it.
    """
    if extract_guess(text) is not None:
        return None
    best: list[str] = []
    current: list[str] = []
    for token in [*re.findall(r"[a-z']+", text.lower().replace("-", " ")), ""]:
        if len(token) == 1 and token.isalpha():
            current.append(token.upper())
            continue
        if len(current) > len(best):
            best = current
        current = []
    return best if len(best) >= 4 and len(best) != 5 else None


def extract_guess(text: str) -> str | None:
    """The guess when the utterance is plainly one: a five-letter word (possibly repeated) or five spelled letters.

    Fillers ("uh", "my word is", "I think it's") are ignored. Spelled letters follow ``_spelled_guess``. Anything
    else in the sentence means the model decides.
    """
    spelled = _spelled_guess(text)
    if spelled is not None:
        return spelled[0]
    raw = re.findall(r"[a-z']+", text.lower().replace("-", " "))
    tokens = [t for t in raw if t not in FILLER]
    words = set(tokens)
    if len(words) == 1:
        word = tokens[0]
        if len(word) == 5 and word.isalpha():
            return word.upper()
    return None


def counts_at_once(text: str) -> bool:
    """True when the utterance cleanly spells its guess, with no negation or doubt: it needs no read-back."""
    spelled = _spelled_guess(text)
    return spelled is not None and not spelled[1]


def has_guess_candidate(text: str) -> bool:
    """True when the utterance holds a five-letter word or five spelled letters that could be a guess."""
    raw = re.findall(r"[a-z']+", text.lower().replace("-", " "))
    if sum(1 for t in raw if len(t) == 1) >= 5 or _spelled_run(spoken_tokens(text)) is not None:
        return True
    return any(len(t) == 5 and t.isalpha() for t in raw)


def said_word(utterance: str, word: str) -> bool:
    """True when the guess is literally in what the user said (as a word or spelled letters)."""
    spoken = re.sub(r"[^a-z]", "", utterance.lower())
    wanted = re.sub(r"[^a-z]", "", word.lower())
    if not wanted:
        return False
    run = _spelled_run(spoken_tokens(utterance))
    return wanted in spoken or (run is not None and run[0].lower() == wanted)


def claims_game_state(text: str) -> bool:
    """True when prose states marks, attempts or an outcome (only a Wordle tool result may)."""
    return bool(STATE_CLAIM.search(text))


def read_back_letters(text: str) -> str | None:
    """The five letters model prose read back ("S, A, U, C, E. Is that your guess?"), or ``None``."""
    match = LETTER_RUN.search(text)
    return re.sub(r"[^a-z]", "", match.group(0).lower()).upper() if match else None


def reads_back_guess(text: str) -> bool:
    """True when prose reads a guess back or asks the user to confirm one (only the submit tool may)."""
    return bool(LETTER_RUN.search(text) or CONFIRM_QUESTION.search(text))
