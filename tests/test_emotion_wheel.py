"""The wheel of emotions handout as data, and the tone grammar built on it (pure)."""

import pytest
from app.domain.commands import (
    CommandKind,
    ToneRefusal,
    parse_exact_command,
    parse_tone_command,
    spoken_outcome,
    tone_refusal_spoken,
)
from app.domain.contracts import SetTone
from app.domain.emotion_wheel import (
    ALIASES,
    OFFERED,
    TONES,
    WHEEL,
    ToneResolution,
    all_wheel_words,
    resolve,
)
from app.domain.persona import PERSONA, TONE_COMMAND_RULE, TONE_MANNER, persona_text

KEPT_SECOND_RING = {
    "joyful", "interested", "proud", "accepted", "powerful", "peaceful", "intimate", "optimistic",  # happy
    "excited", "amazed",  # surprise
    "critical",  # anger: kept by owner decision although its core is negative
}  # fmt: skip


def test_the_handout_has_six_cores_and_two_outer_words_per_second_ring_emotion():
    assert set(WHEEL) == {"happy", "surprise", "fear", "anger", "disgust", "sad"}
    assert sum(len(second) for second in WHEEL.values()) == 36
    assert all(len(outer) == 2 for second in WHEEL.values() for outer in second.values())


def test_tones_are_the_kept_second_ring_plus_serious():
    assert set(TONES) == KEPT_SECOND_RING | {"serious"}


def test_every_second_ring_word_resolves_to_exactly_one_outcome_and_outer_words_to_none():
    second_ring = {parent for second in WHEEL.values() for parent in second}
    for word in all_wheel_words() - set(WHEEL):  # a core word such as "fear" is not said as "be fear"
        resolution = resolve(word)
        if word not in second_ring:
            # Outer-ring words are everyday words in other senses ("be open with me"): never a tone request.
            assert resolution is None or word in ALIASES or resolution.default_self or resolution.refused, word
            continue
        assert isinstance(resolution, ToneResolution), word
        outcomes = [resolution.tone is not None, resolution.default_self, resolution.refused]
        assert outcomes.count(True) == 1, word


@pytest.mark.parametrize(
    ("word", "tone"),
    [
        ("critical", "critical"),
        ("peaceful", "peaceful"),
        ("skeptical", "critical"),
        ("curious", "interested"),
        ("happy", "joyful"),
        ("calm", "peaceful"),
    ],
)
def test_tone_names_and_unambiguous_everyday_words_resolve_to_their_tone(word, tone):
    assert resolve(word) == ToneResolution(tone=tone)


@pytest.mark.parametrize("word", ["scared", "sarcastic", "angry", "lonely", "aggressive", "insecure", "bored"])
def test_negative_words_are_refused(word):
    assert resolve(word) == ToneResolution(refused=True)


def test_playful_and_yourself_go_back_to_sarjys_own_character():
    for word in ("playful", "yourself", "normal"):
        assert resolve(word) == ToneResolution(default_self=True)


def test_rejected_second_ring_emotions_are_refused_and_outer_words_are_conversation():
    for core in ("fear", "disgust", "sad"):
        for parent in WHEEL[core]:
            assert resolve(parent) == ToneResolution(refused=True), parent
    # Everyday words in other senses: "be open with me", "be honest", "be confident", "be vulnerable with me".
    for word in ("open", "honest", "confident", "hopeful", "vulnerable", "terrified", "inspired"):
        assert resolve(word) is None, word


def test_aliases_only_point_at_real_tones_and_offers_are_tones():
    assert set(ALIASES.values()) <= set(TONES)
    assert set(OFFERED) <= set(TONES)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Be more critical.", SetTone(tone="critical")),
        ("Can you be a bit calmer, please?", SetTone(tone="peaceful")),
        ("be more curious with me", SetTone(tone="interested")),
        ("be serious", SetTone(tone="serious")),
        ("Stop joking.", SetTone(tone="serious")),
        ("serious mode", SetTone(tone="serious")),
        ("be yourself again", SetTone(tone=None)),
        ("Back to normal.", SetTone(tone=None)),
        ("be playful", SetTone(tone=None)),
        ("be scared", ToneRefusal(word="scared")),
        ("be sarcastic with me", ToneRefusal(word="sarcastic")),
    ],
)
def test_whole_utterance_tone_requests(text, expected):
    assert parse_tone_command(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "are you serious?",
        "I'm so excited today",
        "that's critical for my exam",
        "my boss is too critical",
        "be careful",
        "be less serious",
        "dark mode",
        "seriously",
        "I feel peaceful",
        "Be honest.",
        "Be honest with me.",
        "Be open with me.",
        "be confident",
        "be more hopeful",
        "be vulnerable with me",
    ],
)
def test_ordinary_sentences_are_never_tone_requests(text):
    assert parse_tone_command(text) is None


def test_tone_phrases_are_not_part_of_the_exact_grammar():
    """With the persona off the command service never parses tones, so these stay ordinary conversation."""
    for text in ("be more critical", "be serious", "stop joking", "be yourself again"):
        assert parse_exact_command(text) is None


def test_spoken_outcomes_are_truthful_and_short():
    assert spoken_outcome(SetTone(tone="critical"), kind=CommandKind.EXECUTED) == "Okay, critical from my next reply."
    assert spoken_outcome(SetTone(tone="critical"), kind=CommandKind.UNCHANGED) == "I'm already critical."
    assert spoken_outcome(SetTone(tone=None), kind=CommandKind.EXECUTED) == "Back to my usual self from my next reply."
    assert tone_refusal_spoken("scared") == "I can't do scared, but I can be peaceful, joyful, interested or serious."


def test_every_tone_has_its_own_manner_and_the_persona_carries_it():
    assert set(TONE_MANNER) == set(TONES)
    assert len(set(TONE_MANNER.values())) == len(TONES)
    for tone in TONES:
        text = persona_text("en", tone)
        assert text is not None and text.startswith(PERSONA["en"]) and TONE_MANNER[tone] in text
        assert "never what you may do or claim" in text
    assert "never romantic" in TONE_MANNER["intimate"]
    assert "without sarcasm" in TONE_MANNER["critical"]


def test_no_tone_or_an_unknown_one_leaves_the_persona_unchanged():
    own = f"{PERSONA['en']} {TONE_COMMAND_RULE['en']}"
    assert persona_text("en") == own
    assert persona_text("en", None) == own
    assert persona_text("en", "grumpy") == own
    assert persona_text("ar", "critical") is None
