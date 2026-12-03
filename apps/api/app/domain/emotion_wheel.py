"""The ISU "Wheel of Emotions" handout as data, and which of its words Sarjy can take on as a speaking tone.

Pure. Tones are the wheel's second ring, keeping the positive and neutral emotions and judging each one on its own,
not by its core: ``critical`` stays although its core is Anger (owner decision, 2026-12-01). ``serious`` is the one
tone that is not on the wheel, because "be serious" is the most likely thing a user asks for. A tone changes how
Sarjy talks, never what it may do or claim, and Sarjy never claims to feel it.

Only the second ring is spoken grammar: a kept emotion is a tone, a rejected one is refused honestly. Outer-ring
words ("open", "confident", "hopeful") are ordinary words people use in other senses ("be open with me"), so they are
not tone requests at all; a few unambiguous everyday words are aliases ("calm" is peaceful).
"""

from dataclasses import dataclass
from typing import Final, Literal, get_args

Tone = Literal[
    "serious",
    "joyful",
    "interested",
    "proud",
    "accepted",
    "powerful",
    "peaceful",
    "intimate",
    "optimistic",
    "excited",
    "amazed",
    "critical",
]
TONES: Final[tuple[Tone, ...]] = get_args(Tone)

# core -> second ring -> outer ring, transcribed from the handout (source unknown on the handout itself).
WHEEL: Final[dict[str, dict[str, tuple[str, str]]]] = {
    "happy": {
        "joyful": ("liberated", "ecstatic"),
        "interested": ("inquisitive", "amused"),
        "proud": ("confident", "important"),
        "accepted": ("fulfilled", "respected"),
        "powerful": ("courageous", "provocative"),
        "peaceful": ("loving", "hopeful"),
        "intimate": ("sensitive", "playful"),
        "optimistic": ("open", "inspired"),
    },
    "surprise": {
        "startled": ("shocked", "dismayed"),
        "confused": ("disillusioned", "perplexed"),
        "amazed": ("astonished", "awe"),
        "excited": ("eager", "energetic"),
    },
    "fear": {
        "humiliated": ("ridiculed", "disrespected"),
        "rejected": ("alienated", "inadequate"),
        "submissive": ("insignificant", "worthless"),
        "insecure": ("inferior", "inadequate"),
        "anxious": ("worried", "overwhelmed"),
        "scared": ("frightened", "terrified"),
    },
    "anger": {
        "hurt": ("embarrassed", "devastated"),
        "threatened": ("insecure", "jealous"),
        "hateful": ("resentful", "violated"),
        "mad": ("furious", "enraged"),
        "aggressive": ("provoked", "hostile"),
        "frustrated": ("infuriated", "irritated"),
        "distant": ("withdrawn", "suspicious"),
        "critical": ("skeptical", "sarcastic"),
    },
    "disgust": {
        "disapproval": ("judgmental", "loathing"),
        "disappointed": ("repugnant", "revolted"),
        "awful": ("revulsion", "detestable"),
        "avoidance": ("aversion", "hesitant"),
    },
    "sad": {
        "guilty": ("remorseful", "ashamed"),
        "abandoned": ("ignored", "victimized"),
        "despair": ("powerless", "vulnerable"),
        "depressed": ("inferior", "empty"),
        "lonely": ("abandoned", "isolated"),
        "bored": ("apathetic", "indifferent"),
    },
}

# "Playful" is Sarjy's own default character, so asking for it means going back to that, not "intimate".
DEFAULT_SELF_WORDS: Final[frozenset[str]] = frozenset({"playful", "yourself", "normal", "funny", "fun"})
# Spoken spellings and core words that name a tone directly.
ALIASES: Final[dict[str, Tone]] = {
    "happy": "joyful",
    "happier": "joyful",
    "cheerful": "joyful",
    "curious": "interested",
    "calm": "peaceful",
    "calmer": "peaceful",
    "warm": "intimate",
    "warmer": "intimate",
    "supportive": "accepted",
    "accepting": "accepted",
    "positive": "optimistic",
    "surprised": "amazed",
    "sceptical": "critical",
    "skeptical": "critical",
}
# Core words of the rejected sectors, spoken as adjectives.
REFUSED_ALIASES: Final[frozenset[str]] = frozenset(
    {"angry", "sad", "afraid", "fearful", "disgusted", "grumpy", "rude", "mean", "annoyed", "sarcastic"}
)
# What Sarjy offers when it refuses a word.
OFFERED: Final[tuple[Tone, ...]] = ("peaceful", "joyful", "interested", "serious")


@dataclass(frozen=True)
class ToneResolution:
    """``tone`` set: switch to it. ``default_self``: go back to Sarjy's own character. ``refused``: honest no."""

    tone: Tone | None = None
    default_self: bool = False
    refused: bool = False


def _second_ring_parent(word: str) -> str | None:
    for second in WHEEL.values():
        if word in second:
            return word
        for parent, outer in second.items():
            if word in outer:
                return parent
    return None


def resolve(word: str) -> ToneResolution | None:
    """What one spoken tone word asks for, or ``None`` when it is not a tone word at all."""
    word = word.strip().casefold()
    if word in DEFAULT_SELF_WORDS:
        return ToneResolution(default_self=True)
    if word == "serious":
        return ToneResolution(tone="serious")
    if word in ALIASES:
        return ToneResolution(tone=ALIASES[word])
    if word in REFUSED_ALIASES:
        return ToneResolution(refused=True)
    parent = _second_ring_parent(word)
    if parent != word:  # not a word at all, or an outer-ring word: ordinary conversation
        return None
    tone = next((candidate for candidate in TONES if candidate == parent), None)
    return ToneResolution(tone=tone) if tone is not None else ToneResolution(refused=True)


def spoken_tone_words() -> tuple[str, ...]:
    """Every single word ``resolve`` answers, sorted: tones, aliases, default-self words and refused words."""
    words = {"serious", *DEFAULT_SELF_WORDS, *ALIASES, *REFUSED_ALIASES}
    for second in WHEEL.values():
        words.update(second)
    return tuple(sorted(word for word in words if resolve(word) is not None))


def all_wheel_words() -> frozenset[str]:
    """Every word printed on the handout (cores, second ring and outer ring)."""
    words: set[str] = set(WHEEL)
    for second in WHEEL.values():
        for parent, outer in second.items():
            words.add(parent)
            words.update(outer)
    return frozenset(words)


__all__ = [
    "ALIASES",
    "DEFAULT_SELF_WORDS",
    "OFFERED",
    "REFUSED_ALIASES",
    "TONES",
    "WHEEL",
    "Tone",
    "ToneResolution",
    "all_wheel_words",
    "resolve",
    "spoken_tone_words",
]
