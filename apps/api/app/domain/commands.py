"""Conservative whole-utterance command parsing and result contracts.

Pure domain: no I/O, no provider clients, no effects.  Only an exact, whole
utterance is a command.  A quoted, negated, compound or otherwise different
utterance is never parsed here; callers must fall through to the guarded
conversational path.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

from pydantic import Field

from app.domain.contracts import (
    SPEAKING_SPEED_MAX,
    SPEAKING_SPEED_MIN,
    Action,
    AdjustSpeakingSpeed,
    Contract,
    EndCall,
    MuteMicrophone,
    NewConversation,
    OpenMemoryExplorer,
    SelectApprovedVoice,
    SetCaptionsVisible,
    SetMemoryMode,
    SetSpeakingSpeed,
    SetTheme,
    SetTone,
    ShowConversationHistory,
    ShowHelp,
    ThemeName,
    UserSettings,
)
from app.domain.emotion_wheel import OFFERED, resolve, spoken_tone_words

# §5.7 parity rows that the current typed actions genuinely support.  Two
# navigation spellings are accepted because the specification uses "Open my
# previous conversations" while the earlier typed command used "Show".
_EXACT_COMMANDS: dict[str, Action] = {
    "speak slower": AdjustSpeakingSpeed(delta=-0.1),
    "speak more slowly": AdjustSpeakingSpeed(delta=-0.1),
    "speak faster": AdjustSpeakingSpeed(delta=0.1),
    "speak more quickly": AdjustSpeakingSpeed(delta=0.1),
    "hide captions": SetCaptionsVisible(visible=False),
    "hide the captions": SetCaptionsVisible(visible=False),
    "turn off captions": SetCaptionsVisible(visible=False),
    "turn the captions off": SetCaptionsVisible(visible=False),
    "turn off the captions": SetCaptionsVisible(visible=False),
    "disable captions": SetCaptionsVisible(visible=False),
    "show captions": SetCaptionsVisible(visible=True),
    "show the captions": SetCaptionsVisible(visible=True),
    "turn on captions": SetCaptionsVisible(visible=True),
    "turn the captions on": SetCaptionsVisible(visible=True),
    "turn on the captions": SetCaptionsVisible(visible=True),
    "enable captions": SetCaptionsVisible(visible=True),
    "turn captions off": SetCaptionsVisible(visible=False),
    "turn captions on": SetCaptionsVisible(visible=True),
    "captions off": SetCaptionsVisible(visible=False),
    "captions on": SetCaptionsVisible(visible=True),
    "show my previous conversations": ShowConversationHistory(),
    "open my previous conversations": ShowConversationHistory(),
    "open the conversation history": ShowConversationHistory(),
    "show my conversations": ShowConversationHistory(),
    "open the memory explorer": OpenMemoryExplorer(),
    "show the memory explorer": OpenMemoryExplorer(),
    # Call controls are whole utterances with no free-form payload. "goodbye",
    # "bye", "thanks", "end", "stop" and "end the conversation" stay conversational.
    "end the call": EndCall(),
    "end call": EndCall(),
    "end this call": EndCall(),
    "hang up": EndCall(),
    "stop the call": EndCall(),
    "wrap up the call": EndCall(),
    "wrap up this call": EndCall(),
    # There is deliberately no voice "unmute": a muted microphone is not
    # published, so the agent cannot hear it.
    "mute": MuteMicrophone(),
    "mute the mic": MuteMicrophone(),
    "mute the microphone": MuteMicrophone(),
    "mute my mic": MuteMicrophone(),
    "mute my microphone": MuteMicrophone(),
    "mute myself": MuteMicrophone(),
    "mute me": MuteMicrophone(),
    "turn off the mic": MuteMicrophone(),
    "turn off the microphone": MuteMicrophone(),
    "turn the mic off": MuteMicrophone(),
    "turn the microphone off": MuteMicrophone(),
    # "start over" belongs to the Wordle reset and is deliberately absent.
    "new conversation": NewConversation(),
    "new chat": NewConversation(),
    "start a new conversation": NewConversation(),
    "start a new chat": NewConversation(),
    "open a new conversation": NewConversation(),
    "open a new chat": NewConversation(),
    "start a fresh conversation": NewConversation(),
    "start a fresh chat": NewConversation(),
    # Spoken help lists only commands that genuinely exist.  It changes no
    # state; the same result path speaks it and shows the text as a notice.
    "help": ShowHelp(),
    "what can i say": ShowHelp(),
    "what can you do": ShowHelp(),
    "list commands": ShowHelp(),
    "voice commands": ShowHelp(),
    "help memory": ShowHelp(topic="memory"),
    "memory commands": ShowHelp(topic="memory"),
    # Memory mode, whole utterances only. An unqualified request applies to this
    # chat; "by default", "always", "in my settings" and similar phrases change
    # the account default instead. "Don't remember anything" is deliberately
    # absent: it is ambiguous between turning memory off and pausing one chat.
    "turn memory off": SetMemoryMode(mode="off", scope="chat"),
    "turn off memory": SetMemoryMode(mode="off", scope="chat"),
    "memory off": SetMemoryMode(mode="off", scope="chat"),
    "stop remembering things": SetMemoryMode(mode="off", scope="chat"),
    "stop saving memories": SetMemoryMode(mode="off", scope="chat"),
    "don't save anything in this chat": SetMemoryMode(mode="off", scope="chat"),
    "don't save anything in this conversation": SetMemoryMode(mode="off", scope="chat"),
    "keep memory off": SetMemoryMode(mode="off", scope="chat"),
    "ask before remembering": SetMemoryMode(mode="ask", scope="chat"),
    "ask me before remembering": SetMemoryMode(mode="ask", scope="chat"),
    "ask me before you remember things": SetMemoryMode(mode="ask", scope="chat"),
    "ask me before saving memories": SetMemoryMode(mode="ask", scope="chat"),
    "only remember when i ask": SetMemoryMode(mode="ask", scope="chat"),
    "keep asking before remembering": SetMemoryMode(mode="ask", scope="chat"),
    "remember things automatically": SetMemoryMode(mode="auto", scope="chat"),
    "remember automatically": SetMemoryMode(mode="auto", scope="chat"),
    "save memories automatically": SetMemoryMode(mode="auto", scope="chat"),
    "turn memory on": SetMemoryMode(mode="auto", scope="chat"),
    "turn on memory": SetMemoryMode(mode="auto", scope="chat"),
    "memory on": SetMemoryMode(mode="auto", scope="chat"),
    "keep memory on": SetMemoryMode(mode="auto", scope="chat"),
    "go back to my default memory setting": SetMemoryMode(mode=None, scope="chat"),
    "go back to my default memory settings": SetMemoryMode(mode=None, scope="chat"),
    "return to my default memory setting": SetMemoryMode(mode=None, scope="chat"),
    "use my default memory setting": SetMemoryMode(mode=None, scope="chat"),
    "clear this chat's memory mode": SetMemoryMode(mode=None, scope="chat"),
    "clear the memory mode for this chat": SetMemoryMode(mode=None, scope="chat"),
    # Theme is browser-local and never a server preference. Every row is a
    # whole utterance, so "dark mode and hide captions" is not a command.
    "dark mode": SetTheme(theme="dark"),
    "light mode": SetTheme(theme="light"),
    "system theme": SetTheme(theme="system"),
    "follow the system theme": SetTheme(theme="system"),
    "use the system theme": SetTheme(theme="system"),
    "switch to dark mode": SetTheme(theme="dark"),
    "switch to light mode": SetTheme(theme="light"),
    "switch to dark theme": SetTheme(theme="dark"),
    "switch to light theme": SetTheme(theme="light"),
    "switch to the dark theme": SetTheme(theme="dark"),
    "switch to the light theme": SetTheme(theme="light"),
    "turn on dark mode": SetTheme(theme="dark"),
    "turn on light mode": SetTheme(theme="light"),
    "use dark mode": SetTheme(theme="dark"),
    "use light mode": SetTheme(theme="light"),
    "use dark theme": SetTheme(theme="dark"),
    "use light theme": SetTheme(theme="light"),
    "use the dark theme": SetTheme(theme="dark"),
    "use the light theme": SetTheme(theme="light"),
}


def _panel_phrasings(
    verbs: tuple[str, ...], determiners: tuple[str, ...], nouns: tuple[str, ...], action: Action
) -> dict[str, Action]:
    """Every whole utterance "<verb> <determiner><noun>" for one panel; exact rows, never substrings."""
    return {f"{verb} {determiner}{noun}": action for verb in verbs for determiner in determiners for noun in nouns}


# Natural ways to open the help panel, the Memories panel and the conversation history. On a real call
# (1 Dec) "can you show the help menu?" and "can you show me the memory?" reached the model, which said
# it could not open panels. A question about a panel ("what is the memory panel?") is still not a row.
_OPEN_VERBS = ("show", "show me", "open")
_EXACT_COMMANDS.update(
    {
        **_panel_phrasings(_OPEN_VERBS, ("", "the "), ("help", "help menu", "help panel"), ShowHelp()),
        "help menu": ShowHelp(),
        "the help menu": ShowHelp(),
        **_panel_phrasings(
            _OPEN_VERBS,
            ("", "the ", "my "),
            ("memory", "memories", "memory panel", "memories panel"),
            OpenMemoryExplorer(),
        ),
        "my memories": OpenMemoryExplorer(),
        "memory panel": OpenMemoryExplorer(),
        "memories panel": OpenMemoryExplorer(),
        **_panel_phrasings(
            _OPEN_VERBS,
            ("", "the ", "my "),
            (
                "history",
                "conversation history",
                "chat history",
                "conversations",
                "previous conversations",
                "chats",
            ),
            ShowConversationHistory(),
        ),
    }
)
_CALL_CONTROL_ACTIONS = (EndCall, MuteMicrophone, NewConversation)
# Call controls only: "we" / "let's" / "can we" lead-ins and a trailing "here" or "now". On a real call (1 Dec)
# "Can we end the call here?" reached the model, which said "we can wrap up here" and left the call running. Other
# commands keep the plain grammar, and the bare words ("end", "stop", "bye") are still not rows.
_CALL_CONTROL_LEAD = re.compile(r"^(?:(?:can|could) we|we|let['\u2019]?s|let us)(?: just)? ")
_CALL_CONTROL_TAIL = re.compile(r" (?:here|now|right now|here and now)$")
# A whole utterance said twice or more in a row ("help. help.") is one request; separators between copies are ignored.
_REPEAT_SEPARATORS = re.compile(r"[,.!?;:]*\s+")

_THEME_NAMES: dict[str, ThemeName] = {
    "light": "light",
    "dark": "dark",
    "system": "system",
    "auto": "system",
    "automatic": "system",
}
# An unqualified memory-mode request changes this chat; one of these qualifiers
# explicitly asks for the account default instead.
_MEMORY_MODE_ACCOUNT_QUALIFIERS = (
    "by default",
    "always",
    "from now on for everything",
    "in my settings",
    "for my account",
    "for everything",
)
_THEME_SETTING = re.compile(
    r"^(?:(?:switch|change|set|turn|go|flip|put)(?: it| the theme| the app| the display| the screen"
    r"| the interface| the ui)?(?: back)?(?: to| on)?|use|make it|enable|activate)"
    r" (?:the )?(?P<theme>light|dark|system|auto|automatic)(?: mode| theme)?$"
    r"|^(?P<bare>light|dark) mode$"
)
_SPEED_STEP = re.compile(
    r"^(?:speak|talk|go|read|reply|answer)(?: a (?:little )?bit| a little| a lot| much| even)?"
    r" (?P<direction>slower|faster|more slowly|more quickly)$"
)
_CAPTIONS_SETTING = re.compile(
    r"^(?:(?P<show>show|enable|turn on)|(?P<hide>hide|disable|turn off))(?: me)?(?: the)? (?:live )?(?:captions|subtitles|transcript)$"
    r"|^turn (?:the )?(?:captions|subtitles|transcript) (?:(?P<on>on)|(?P<off>off))$"
    r"|^(?:captions|subtitles|transcript) (?:(?P<on2>on)|(?P<off2>off))$"
)
# "Set speed to 1.2", "set the speed to 0.8" and "speak at 1.5x" carry a value,
# so they are parsed instead of being dictionary rows. Out-of-range values are
# clamped to the provider's supported interval; a value off the 0.1 step is not
# a command.
_SPEED_SETTING = re.compile(
    r"^(?:set|change) (?:my |the )?speed to (?P<speed>\d{1,2}(?:\.\d)?)x?$"
    r"|^speak at (?P<rate>\d{1,2}(?:\.\d)?)x$"
)

# "Use the British female voice." is an argument-bearing row (PR 1b, behind
# An argument-bearing row. The spoken name is resolved against the approved
# catalog; this parser never invents a voice id.
_VOICE_SELECTION = re.compile(
    r"^(?:use|switch to|change to|choose|select) (?:the )?(?P<name>[a-z0-9][a-z0-9 '\-]{0,98}?) voice$"
)

# "forget the trip but keep the budget" is a compound request with its own
# keep-exception semantics; the refusal row below keeps it unsupported rather than silently dropping
# the keep clause and excluding everything it matched.
# A keep clause is structural: after a comma or conjunction ("but I keep the budget"), or "keep the/my/it"
# directly after the target. "where I keep my passport" is a fact about the user, not a keep clause.
_KEEP_CLAUSE = (
    r"(?:(?:[,;]|\b(?:but|and|then|so)\b)\s*(?:(?:i|we|you|they)\s+)?keep\b"
    r"|(?<!\bi )(?<!\bwe )(?<!\byou )(?<!\bthey )(?<!\bwhere )(?<!\bwhat )(?<!\bto )(?<!\bcan )(?<!\bshould )(?<!\bwill )(?<!\bmust )\bkeep (?:the|my|it|that|everything)\b)"
)
_MEMORY_RESTORE = re.compile(
    r"^(?:please )?(?:restore (?:the |my )?(?:excluded )?memories\b.*"
    r"|bring back (?:the |my )?memories\b.*"
    r"|undo (?:that |the )?(?:memory )?exclusion\b.*)$"
)
_MEMORY_UNDO = re.compile(
    r"^(?:please )?(?:undo(?: that| it| the hide)?|bring (?:it|that) back|unhide (?:it|that)|un-?hide)$"
)
_YES = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "ok",
        "okay",
        "sure",
        "confirm",
        "exclude it",
        "exclude that",
        "do it",
        "go ahead",
        "yes please",
    }
)
_NO = frozenset(
    {
        "no",
        "nope",
        "cancel",
        "discard it",
        "dont",
        "don't",
        "do not",
        "never mind",
        "nevermind",
        "no thanks",
        "stop",
    }
)

# "Change the voice to a man", "use a female voice": whole utterances only.
# Checked before the named-voice row so "a male" is never looked up as a name.
_GENDER_WORDS: dict[str, Literal["male", "female"]] = {
    "male": "male",
    "man": "male",
    "guy": "male",
    "gentleman": "male",
    "female": "female",
    "woman": "female",
    "lady": "female",
    "girl": "female",
}
_GENDER = "male|female|man|woman|guy|gentleman|lady|girl"
_VOICE_GENDER = re.compile(
    rf"^(?:(?:change|switch|use|give me|i want|i(?:'d| would) like|let me hear|speak in|talk in)(?: to)? (?:a |an |the )?"
    rf"(?P<a>{_GENDER})(?:'s)? voice"
    rf"|(?:change|switch|set) (?:the|my|your) voice to (?:a |an )?(?P<b>{_GENDER})(?:'s voice)?"
    rf"|(?:speak|talk|sound) like (?:a |an )?(?P<c>{_GENDER})"
    rf"|make (?:the|your) voice (?:a |an )?(?P<d>{_GENDER}))$"
)

# Rows that are deliberately not wired yet.  Recognising them lets the product
# say so once instead of sending a destructive-sounding request to a
# conversational model that cannot perform it.
_UNSUPPORTED_COMMANDS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(
            r"^(?:(?:show|find|search)(?: me)?(?: my| the)? memories(?: about .+)?"
            r"|(?:what do you|do you) remember(?: about .+)?"
            r"|(?:look up|find|search)(?: my| the)? memories (?:about|for) .+)$"
        ),
        "MEMORY_SEARCH_UNSUPPORTED",
        "I can't search your memories by voice yet.",
    ),
    (
        re.compile(
            r"^(?:(?:remove|delete) .+"
            r"|(?:forget|exclude) .*(?:\b(?:but|and) (?:leave|except)\b|\bexcept\b|" + _KEEP_CLAUSE + r").*"
            r"|don't remember .+"
            r"|(?:delete|remove) (?:the )?memory of .+)$"
        ),
        "MEMORY_MUTATION_UNSUPPORTED",
        "I can't delete memories by voice. To delete one permanently, use the trash icon in the Memories "
        "panel, or say forget followed by what to hide. Nothing was changed.",
    ),
    (
        re.compile(r"^clear (?:the )?(?:context|memory)$"),
        "MEMORY_SCOPE_REQUIRED",
        "Clearing context needs an explicit scope and is not available by voice yet. Nothing was changed.",
    ),
    (
        re.compile(
            r"^(?:give (?:me )?(?:shorter|longer|more detailed|more brief) answers"
            r"|(?:use|give) (?:shorter|longer) answers"
            r"|make (?:your )?answers (?:shorter|longer|more detailed|more brief)"
            r"|keep (?:your )?answers (?:short|brief)"
            r"|be (?:more )?(?:concise|brief))\b.*$"
        ),
        "RESPONSE_PREFERENCE_UNSUPPORTED",
        "I can't change answer length by voice yet.",
    ),
)


class CommandKind(StrEnum):
    EXECUTED = "executed"
    UNCHANGED = "unchanged"
    NEEDS_CONFIRMATION = "needs_confirmation"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    # A transport or delivery failure left the committed state genuinely
    # uncertain.  Never report success in this case.
    UNKNOWN = "unknown"


class CommandResult(Contract):
    """The single result the UI applies and the worker speaks once."""

    request_id: str = Field(min_length=1, max_length=100)
    kind: CommandKind
    action: str | None = Field(default=None, max_length=64)
    settings: UserSettings | None = None
    navigation: Literal["history", "memory_explorer"] | None = None
    theme: Literal["light", "dark", "system"] | None = None
    changed: bool = False
    spoken: str = Field(min_length=1, max_length=300)
    detail: str | None = Field(default=None, max_length=100)
    # Opaque handle for the undo endpoint when a command applied a reversible
    # context change.  Existing UI normalisation ignores unknown fields.
    operation_id: str | None = Field(default=None, max_length=36)


_FILLER_LEAD = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|so|well|alright|um|uh|sarjy|and|then)\b[\s,.!]*)+", re.IGNORECASE
)
_POLITE_LEAD = re.compile(
    r"^(?:(?:can|could|would|will) you(?: (?:please|kindly))?(?: just)?|please|kindly"
    r"|i(?:'d| would) like you to|i want you to|i need you to|go ahead and|just)[\s,]+",
    re.IGNORECASE,
)
_POLITE_TAIL = re.compile(r"[\s,]+(?:please|for me|right now|now|thanks|thank you)$", re.IGNORECASE)


def normalize_utterance(text: str, *, fold: bool = True) -> str:
    """Strip case, trailing punctuation and conversational wrappers from a whole utterance.

    "Okay, can you change to light mode, please?" and "change to light mode" are the
    same request. Only wrappers around the whole utterance are removed, so a quoted,
    negated or compound request is still not a command.
    """
    value = " ".join(text.strip().split())
    if fold:
        value = value.lower()
    value = value.rstrip(" .!?")
    previous = None
    while previous != value:
        previous = value
        value = _FILLER_LEAD.sub("", value)
        value = _POLITE_LEAD.sub("", value)
        value = _POLITE_TAIL.sub("", value).rstrip(" .!?")
    return value


def _memory_mode_with_scope(normalized: str) -> SetMemoryMode | None:
    """Strip an explicit account qualifier, then read the base phrase as a mode request."""
    phrase = normalized
    scope: Literal["chat", "account"] = "chat"
    changed = True
    while changed:
        changed = False
        for qualifier in _MEMORY_MODE_ACCOUNT_QUALIFIERS:
            if phrase.startswith(f"{qualifier} "):
                phrase, scope, changed = phrase[len(qualifier) + 1 :], "account", True
            elif phrase.endswith(f" {qualifier}"):
                phrase, scope, changed = phrase[: -(len(qualifier) + 1)], "account", True
    base = _EXACT_COMMANDS.get(phrase)
    if not isinstance(base, SetMemoryMode):
        return None
    if base.mode is None:
        return base
    return SetMemoryMode(mode=base.mode, scope=scope)


def collapse_repetition(normalized: str) -> str:
    """Return the repeated unit when a normalized utterance is one phrase said two or more times, else the input.

    Only an exact repetition of the whole utterance collapses ("help help", "help. help." or "mute, mute, mute");
    "help me help" or "dark mode light mode" stay as they are.
    """
    words = [word for word in _REPEAT_SEPARATORS.split(normalized) if word]
    for size in range(1, len(words) // 2 + 1):
        if len(words) % size == 0 and words == words[:size] * (len(words) // size):
            return normalize_utterance(" ".join(words[:size]))
    return normalized


def _call_control(normalized: str) -> Action | None:
    """A call-control row behind a "we" / "let's" / "can we" lead-in or before "here" / "now"; nothing else."""
    phrase = _CALL_CONTROL_TAIL.sub("", _CALL_CONTROL_LEAD.sub("", normalized, count=1))
    action = _EXACT_COMMANDS.get(phrase)
    return action if isinstance(action, _CALL_CONTROL_ACTIONS) else None


def parse_exact_command(text: str) -> Action | None:
    normalized = collapse_repetition(normalize_utterance(text))
    action = _EXACT_COMMANDS.get(normalized) or _call_control(normalized)
    if action is not None:
        return action
    memory_mode = _memory_mode_with_scope(normalized)
    if memory_mode is not None:
        return memory_mode
    theme = _THEME_SETTING.match(normalized)
    if theme is not None:
        return SetTheme(theme=_THEME_NAMES[theme.group("theme") or theme.group("bare")])
    captions = _CAPTIONS_SETTING.match(normalized)
    if captions is not None:
        shown = captions.group("show") or captions.group("on") or captions.group("on2")
        return SetCaptionsVisible(visible=bool(shown))
    if normalized in {"slow down", "speed up"}:
        return AdjustSpeakingSpeed(delta=-0.1 if normalized == "slow down" else 0.1)
    step = _SPEED_STEP.match(normalized)
    if step is not None:
        slower = step.group("direction") in {"slower", "more slowly"}
        return AdjustSpeakingSpeed(delta=-0.1 if slower else 0.1)
    match = _SPEED_SETTING.match(normalized)
    if match is None:
        return None
    raw = match.group("speed") or match.group("rate")
    return SetSpeakingSpeed(speed=_clamp_speed(float(raw)))


def _clamp_speed(value: float) -> float:
    """Round to the 0.1 step and clamp into the interval the provider accepts."""
    stepped = round(value * 10) / 10
    return min(max(stepped, SPEAKING_SPEED_MIN), SPEAKING_SPEED_MAX)


def parse_voice_gender(text: str) -> Literal["male", "female"] | None:
    normalized = normalize_utterance(text)
    match = _VOICE_GENDER.match(normalized)
    if match is None:
        return None
    return _GENDER_WORDS[match.group("a") or match.group("b") or match.group("c") or match.group("d")]


def parse_voice_selection(text: str) -> str | None:
    """Return the spoken approved-voice name, or ``None``.

    The pattern requires a trailing "voice", so "use the kitchen" is not a
    settings command. Matching is case-insensitive; the returned name keeps the
    user's capitalisation for an honest not-found response.
    """
    normalized = normalize_utterance(text, fold=False)
    match = _VOICE_SELECTION.match(normalized.casefold())
    if match is None:
        return None
    return " ".join(normalized[match.start("name") : match.end("name")].split())


# Renaming the chat (#42): "rename this chat to Paris trip", "call this chat Paris trip", "change the chat's name to
# Paris trip". The phrase must name the chat itself, so "let's call it a day" or "call my mom" never renames anything.
CHAT_TITLE_MAX_CHARS = 120
RENAME_CHAT_ACTION = "RenameConversation"
_CHAT = r"(?:this|the|our|my|current)\s+(?:chat|conversation)"
_RENAME_CHAT = re.compile(
    rf"^(?:(?:let['\u2019]?s|let us|can we|could we)\s+)?(?:rename|retitle)\s+{_CHAT}(?:\s+(?:to|as)\s+(?P<to>.+))?$"
    rf"|^(?:(?:let['\u2019]?s|let us)\s+)?(?:call|name|title)\s+{_CHAT}\s+(?P<named>.+)$"
    rf"|^(?:change|set|update)\s+(?:{_CHAT}['\u2019]?s?\s+(?:name|title)|the\s+(?:name|title)\s+of\s+{_CHAT})"
    r"(?:\s+to\s+(?P<changed>.+))?$",
    re.IGNORECASE,
)
# After a bare "call this chat ..." these words end a conversation, they do not name it: "let's call this chat done".
_NOT_A_TITLE = frozenset({"over", "done", "off", "quits", "a wrap", "finished", "complete", "a day", "a night"})
# Only courtesy words come off the end of a title: "now" or "for me" may be part of the name the user wants.
_TITLE_TAIL = re.compile(r"[\s,]+(?:please|thanks|thank you)$", re.IGNORECASE)
_TITLE_QUOTES = "\"'\u201c\u201d\u2018\u2019"


def clean_chat_title(value: str) -> str:
    """One line of printable text, at most ``CHAT_TITLE_MAX_CHARS``; "" when nothing is left."""
    printable = "".join(" " if unicodedata.category(char).startswith("C") else char for char in value)
    return " ".join(printable.split())[:CHAT_TITLE_MAX_CHARS].strip()


def parse_chat_rename(text: str) -> str | None:
    """The new title of a "rename this chat" request, "" when it names none, ``None`` when the text is not one.

    The title keeps the user's capitalisation; wrapping quotes and end punctuation are dropped.
    """
    value = " ".join(text.strip().split()).rstrip(" .!?")
    previous = None
    while previous != value:
        previous = value
        value = _FILLER_LEAD.sub("", value)
        value = _POLITE_LEAD.sub("", value)
        value = _TITLE_TAIL.sub("", value).rstrip(" .!?")
    match = _RENAME_CHAT.match(value)
    if match is None:
        return None
    named = match.group("named")
    if named is not None and named.casefold().rstrip(" .!?,") in _NOT_A_TITLE:
        return None
    title = match.group("to") or named or match.group("changed") or ""
    return clean_chat_title(title.strip(_TITLE_QUOTES + " ").rstrip(" .!?,").strip(_TITLE_QUOTES + " "))


# "Forget everything about me" as a WHOLE utterance: every memory, no topic. "Forget everything about my trip" or
# "forget everything I just said" name a scope, so they never match and stay on the conversational forget path.
_FORGET_EVERYTHING = re.compile(
    r"^(?:forget|delete|erase|remove|clear|wipe)(?: out)? "
    r"(?:everything|all|all of it|(?:all (?:of )?)?(?:my|your) memor(?:y|ies)|all (?:of )?memories)"
    r"(?: (?:that )?you (?:know|remember|have(?: saved)?)(?: about me)?| about me| (?:you have )?on me"
    r"| from (?:your )?memory)?$"
)


def memory_forget_everything_requested(text: str) -> bool:
    """The whole utterance asks to erase every memory, which voice never does (#314)."""
    return bool(_FORGET_EVERYTHING.match(normalize_utterance(text)))


def memory_restore_requested(text: str) -> bool:
    normalized = normalize_utterance(text)
    return bool(_MEMORY_RESTORE.match(normalized))


def memory_undo_requested(text: str) -> bool:
    """Bare "undo" / "bring it back": unhide the most recent hide."""
    return bool(_MEMORY_UNDO.match(normalize_utterance(text)))


def parse_exclusion_confirmation(text: str) -> bool | None:
    """Return the user's yes/no decision, or ``None`` for ordinary speech."""
    normalized = re.sub(r"[.,!?]+", "", " ".join(text.strip().casefold().split()))
    if normalized in _YES:
        return True
    if normalized in _NO:
        return False
    return None


# Jev-routed call controls ask first (owner decision, 1 Dec): a false positive would end or reset the call, or mute
# a microphone voice cannot unmute. Exact phrases still act at once. The question names the action, so the answer
# "yes" is bound to it; any other reply drops the question.
CALL_CONTROL_QUESTIONS: dict[str, tuple[str, str]] = {
    "EndCall": ("CONFIRM_END_CALL", "End the call?"),
    "NewConversation": ("CONFIRM_NEW_CONVERSATION", "Start a new chat?"),
    "MuteMicrophone": ("CONFIRM_MUTE", "Mute your microphone? You'll need to tap to unmute."),
}
CALL_CONFIRMATION_DETAILS = frozenset(detail for detail, _ in CALL_CONTROL_QUESTIONS.values())
_CALL_DECLINED = {
    "EndCall": "Okay, the call continues.",
    "NewConversation": "Okay, staying in this chat.",
    "MuteMicrophone": "Okay, your microphone stays on.",
}
_CALL_EXPIRED = {
    "EndCall": 'That question timed out, so the call continues. Say "end the call" to end it.',
    "NewConversation": 'That question timed out, so nothing changed. Say "new chat" to start one.',
    "MuteMicrophone": 'That question timed out, so nothing changed. Say "mute" to mute.',
}
# "exclude it" answers a memory question only; it never confirms a call control.
_CALL_YES = _YES - {"exclude it", "exclude that"}
_CALL_YES_LEAD = re.compile(r"^(?:yes|yeah|yep|sure)(?: please)? (?P<rest>.+)$")


def is_call_control(action: Action) -> bool:
    return isinstance(action, _CALL_CONTROL_ACTIONS)


def parse_call_confirmation(text: str, asked: Action | None = None) -> bool | None:
    """The answer to a call-control question: ``True`` yes, ``False`` no, ``None`` for anything else.

    "Yes, end the call" is a yes only when the phrase names the control that was asked about (``asked``; any call
    control when ``None``), so "yes, mute" can never confirm ending the call.
    """
    normalized = re.sub(r"[.,!?]+", "", " ".join(text.strip().casefold().replace("’", "'").split()))
    if normalized in _CALL_YES:
        return True
    if normalized in _NO:
        return False
    match = _CALL_YES_LEAD.match(normalized)
    named = parse_exact_command(match.group("rest")) if match is not None else None
    if named is not None and is_call_control(named) and (asked is None or named == asked):
        return True
    return None


def call_question_result(*, request_id: str, action: Action) -> CommandResult:
    """The spoken question for a Jev-routed call control; nothing is applied and no client effect runs."""
    detail, spoken = CALL_CONTROL_QUESTIONS[action.kind]
    return CommandResult(request_id=request_id, kind=CommandKind.NEEDS_CONFIRMATION, spoken=spoken, detail=detail)


def call_declined_result(*, request_id: str, action: Action) -> CommandResult:
    return CommandResult(
        request_id=request_id, kind=CommandKind.UNCHANGED, spoken=_CALL_DECLINED[action.kind], detail="CONFIRM_DECLINED"
    )


def call_expired_result(*, request_id: str, action: Action) -> CommandResult:
    return CommandResult(
        request_id=request_id, kind=CommandKind.UNCHANGED, spoken=_CALL_EXPIRED[action.kind], detail="CONFIRM_EXPIRED"
    )


def unsupported_command(text: str) -> tuple[str, str] | None:
    """Return ``(detail, spoken)`` for a known-but-unwired §5.7 row."""
    normalized = normalize_utterance(text)
    for pattern, detail, spoken in _UNSUPPORTED_COMMANDS:
        if pattern.match(normalized):
            return detail, spoken
    return None


def is_app_command(text: str) -> bool:
    """A turn the application answers itself, so automatic memory must never read a fact from it.

    The observer and the temporary-fact pass both skip these: "rename this chat to my sister's wedding" is a command,
    not news about the user's sister.
    """
    return (
        parse_exact_command(text) is not None
        or unsupported_command(text) is not None
        or parse_chat_rename(text) is not None
        or parse_tone_command(text) is not None
    )


def command_result(
    *,
    request_id: str,
    action: Action,
    settings: UserSettings | None = None,
    navigation: Literal["history", "memory_explorer"] | None = None,
    theme: ThemeName | None = None,
    changed: bool = False,
    confirmed: bool | None = None,
    spoken: str | None = None,
) -> CommandResult:
    """Describe a committed dispatch outcome.  Never claims an uncommitted effect."""
    if settings is not None:
        kind = CommandKind.EXECUTED if changed else CommandKind.UNCHANGED
    elif confirmed is False:
        kind = CommandKind.NEEDS_CONFIRMATION
    else:
        kind = CommandKind.EXECUTED
    return CommandResult(
        request_id=request_id,
        kind=kind,
        action=action.kind,
        settings=settings,
        navigation=navigation,
        theme=theme,
        changed=changed
        or navigation is not None
        or theme is not None
        or isinstance(action, (EndCall, MuteMicrophone, NewConversation)),
        spoken=spoken or spoken_outcome(action, kind=kind),
    )


def unsupported_result(*, request_id: str, detail: str, spoken: str) -> CommandResult:
    return CommandResult(
        request_id=request_id,
        kind=CommandKind.UNSUPPORTED,
        spoken=spoken,
        detail=detail,
    )


def failed_result(*, request_id: str, detail: str, action: Action | None = None) -> CommandResult:
    return CommandResult(
        request_id=request_id,
        kind=CommandKind.FAILED,
        action=action.kind if action is not None else None,
        spoken="I couldn't apply that. Nothing was changed.",
        detail=detail,
    )


def unknown_result(*, request_id: str, detail: str, action: Action | None = None) -> CommandResult:
    return CommandResult(
        request_id=request_id,
        kind=CommandKind.UNKNOWN,
        action=action.kind if action is not None else None,
        spoken="I'm not sure whether that was applied. Please check before trying again.",
        detail=detail,
    )


def _memory_mode_outcome(action: SetMemoryMode, kind: CommandKind) -> str:
    if action.mode is None:
        return (
            "Memory already follows your default setting."
            if kind is CommandKind.UNCHANGED
            else ("Memory now follows your default setting.")
        )
    if action.scope == "chat":
        if kind is CommandKind.UNCHANGED:
            return {
                "off": "Memory is already off for this chat.",
                "ask": "I already ask before remembering in this chat.",
                "auto": "I already remember automatically in this chat.",
            }[action.mode]
        return {
            "off": "Memory is off for this chat.",
            "ask": "I'll ask before remembering in this chat.",
            "auto": "I'll remember things automatically in this chat.",
        }[action.mode]
    if kind is CommandKind.UNCHANGED:
        return {
            "off": "Memory is already off by default.",
            "ask": "I already ask before remembering by default.",
            "auto": "I already remember automatically by default.",
        }[action.mode]
    return {
        "off": "Memory is off by default.",
        "ask": "I'll ask before remembering by default.",
        "auto": "I'll remember things automatically by default.",
    }[action.mode]


TEMPORARY_MEMORY_OFF_COPY = (
    "Memory off for this chat. I'll still keep facts from this conversation until you delete it."
)

_NAVIGATION_OUTCOMES = {
    "ShowConversationHistory": "Opening your previous conversations.",
    "OpenMemoryExplorer": "Opening the memory explorer.",
    "EndCall": "Ending the call.",
    "MuteMicrophone": "Muted. Tap the microphone to unmute.",
    "NewConversation": "Starting a new conversation.",
}

_HELP_OUTCOMES = {
    "general": (
        "You can say: end the call, mute, start a new conversation, change the theme, speed, or captions, "
        "show my conversations, rename this chat, or open the memory explorer. Say help memory for memory commands."
    ),
    "memory": (
        "You can say: turn memory off, ask before remembering, remember automatically, go back to your "
        "default memory setting, forget a topic, or restore memories. Memory mode changes apply to this chat "
        "unless you say by default. To clear every memory, open the memory explorer."
    ),
}


def spoken_outcome(
    action: Action,
    *,
    kind: CommandKind,
) -> str:
    """One short, truthful sentence per handled command."""
    if isinstance(action, AdjustSpeakingSpeed):
        if kind is CommandKind.UNCHANGED:
            return "I can't speak any slower." if action.delta < 0 else "I can't speak any faster."
        # The provider applies pace at the next turn's synthesis boundary, so the
        # sentence never claims the current sentence changed.
        return "Slower from my next reply." if action.delta < 0 else "Faster from my next reply."
    if isinstance(action, SetSpeakingSpeed):
        if kind is CommandKind.UNCHANGED:
            return f"Speaking speed is already {action.speed:.1f}."
        return f"Speaking speed set to {action.speed:.1f} for the next reply."
    if isinstance(action, SetCaptionsVisible):
        if kind is CommandKind.UNCHANGED:
            return "Captions are already on." if action.visible else "Captions are already hidden."
        return "Captions shown." if action.visible else "Captions hidden."
    if isinstance(action, (SetMemoryMode, SetTone)):
        return _tone_outcome(action, kind) if isinstance(action, SetTone) else _memory_mode_outcome(action, kind)
    if isinstance(action, SetTheme):
        return {
            "dark": "Dark mode on.",
            "light": "Light mode on.",
            "system": "Following the system theme.",
        }[action.theme]
    if isinstance(action, ShowHelp):
        return _HELP_OUTCOMES[action.topic]
    navigation_outcome = _NAVIGATION_OUTCOMES.get(action.kind)
    if navigation_outcome is not None:
        return navigation_outcome
    if isinstance(action, SelectApprovedVoice):
        return "Voice saved."
    return "Done."


# Tones (PERSONA_ENABLED). The exact rows are the instant path and the fallback when Jev is unavailable; Jev's tone
# family (app.domain.ui_routing) hears every other wording. Rows are whole utterances generated from the wheel's own
# words (app.domain.emotion_wheel), never a pattern, so "are you serious?", "I'm so excited" or "my boss is too
# critical" are never a command, and outer-ring words ("be honest with me", "be open with me") are not tone words.
TONE_REFUSED_DETAIL: Final = "TONE_UNSUPPORTED"
_TONE_LEADS: Final = (
    "be",
    "be more",
    "be a bit",
    "be a little",
    "be a bit more",
    "be a little more",
    "be a lot more",
    "be much more",
    "sound",
    "sound more",
    "try to be",
    "try to be more",
)
_TONE_TAILS: Final = ("", " with me", " again", " from now on", " today", " for me")
_TONE_MODES: Final = ("{} mode", "switch to {} mode", "use {} mode", "go {} mode", "turn on {} mode")
_TONE_SERIOUS_ROWS: Final = ("stop joking", "no more jokes", "no jokes", "stop being funny", "stop the jokes")
_TONE_DEFAULT_ROWS: Final = (
    "back to normal",
    "go back to normal",
    "be your usual self",
    "be your normal self",
    "back to your usual self",
    "go back to your usual self",
    "be your old self",
    "drop the tone",
)


@dataclass(frozen=True)
class ToneRefusal:
    """A tone Sarjy will not take on (a negative emotion of the wheel): answered honestly, nothing changes."""

    word: str


def _tone_rows() -> dict[str, SetTone | ToneRefusal]:
    rows: dict[str, SetTone | ToneRefusal] = {}
    for word in spoken_tone_words():
        resolution = resolve(word)
        if resolution is None:
            continue
        outcome: SetTone | ToneRefusal = ToneRefusal(word=word) if resolution.refused else SetTone(tone=resolution.tone)
        phrases = [f"{lead} {word}{tail}" for lead in _TONE_LEADS for tail in _TONE_TAILS]
        phrases += [mode.format(word) for mode in _TONE_MODES]
        rows.update(dict.fromkeys(phrases, outcome))
    rows.update(dict.fromkeys(_TONE_SERIOUS_ROWS, SetTone(tone="serious")))
    rows.update(dict.fromkeys(_TONE_DEFAULT_ROWS, SetTone(tone=None)))
    return rows


_TONE_COMMANDS: Final = _tone_rows()


def parse_tone_command(text: str) -> SetTone | ToneRefusal | None:
    """The tone a whole utterance asks for, an honest refusal, or ``None``. A lookup in the generated rows.

    The command service asks only while tones are on (``PERSONA_ENABLED``); with them off the phrase stays chat.
    """
    return _TONE_COMMANDS.get(collapse_repetition(normalize_utterance(text)))


def tone_refusal_spoken(word: str | None = None) -> str:
    """The honest no: names the refused word when the exact rows heard it, and the tones Sarjy offers instead."""
    offered = ", ".join(OFFERED[:-1]) + f" or {OFFERED[-1]}"
    return (
        f"I can't do {word}, but I can be {offered}." if word else f"I can't take on that tone, but I can be {offered}."
    )


def _tone_outcome(action: SetTone, kind: CommandKind) -> str:
    if action.tone is None:
        if kind is CommandKind.UNCHANGED:
            return "I'm already my usual self."
        return "Back to my usual self from my next reply."
    if kind is CommandKind.UNCHANGED:
        return f"I'm already {action.tone}."
    return f"Okay, {action.tone} from my next reply."


__all__ = [
    "TONE_REFUSED_DETAIL",
    "ToneRefusal",
    "parse_tone_command",
    "tone_refusal_spoken",
    "is_app_command",
    "CHAT_TITLE_MAX_CHARS",
    "RENAME_CHAT_ACTION",
    "clean_chat_title",
    "parse_chat_rename",
    "CALL_CONFIRMATION_DETAILS",
    "CALL_CONTROL_QUESTIONS",
    "CommandKind",
    "CommandResult",
    "TEMPORARY_MEMORY_OFF_COPY",
    "call_declined_result",
    "call_expired_result",
    "call_question_result",
    "collapse_repetition",
    "command_result",
    "is_call_control",
    "failed_result",
    "memory_forget_everything_requested",
    "memory_restore_requested",
    "parse_call_confirmation",
    "parse_exact_command",
    "parse_exclusion_confirmation",
    "normalize_utterance",
    "parse_voice_selection",
    "spoken_outcome",
    "unknown_result",
    "unsupported_command",
    "unsupported_result",
]
