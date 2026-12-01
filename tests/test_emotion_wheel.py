"""The wheel of emotions handout as data, and the tone grammar built on it (pure)."""

import pytest
from app.domain.commands import (
    CommandKind,
    parse_exact_command,
    parse_tone_request,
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
from app.domain.persona import PERSONA, TONE_MANNER, persona_text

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


def test_every_word_on_the_handout_resolves_to_exactly_one_outcome():
    for word in all_wheel_words():
        resolution = resolve(word)
        if word in WHEEL:  # a core word such as "fear" is not said as "be fear"
            continue
        assert isinstance(resolution, ToneResolution), word
        outcomes = [resolution.tone is not None, resolution.default_self, resolution.refused]
        assert outcomes.count(True) == 1, word


@pytest.mark.parametrize(
    ("word", "tone"),
    [
        ("hopeful", "peaceful"),
        ("inquisitive", "interested"),
        ("skeptical", "critical"),
        ("energetic", "excited"),
        ("confident", "proud"),
        ("happy", "joyful"),
        ("calm", "peaceful"),
    ],
)
def test_outer_ring_and_everyday_words_resolve_to_their_tone(word, tone):
    assert resolve(word) == ToneResolution(tone=tone)


@pytest.mark.parametrize("word", ["terrified", "sarcastic", "angry", "lonely", "hostile", "insecure", "bored"])
def test_negative_words_are_refused(word):
    assert resolve(word) == ToneResolution(refused=True)


def test_playful_and_yourself_go_back_to_sarjys_own_character():
    for word in ("playful", "yourself", "normal"):
        assert resolve(word) == ToneResolution(default_self=True)


def test_words_under_rejected_parents_are_all_refused_and_the_duplicates_agree():
    for core in ("fear", "disgust", "sad"):
        for parent, outer in WHEEL[core].items():
            for word in (parent, *outer):
                assert resolve(word) == ToneResolution(refused=True), word
    # Printed twice on the handout; every placement is under a refused parent.
    for word in ("inadequate", "insecure", "inferior", "abandoned"):
        assert resolve(word) == ToneResolution(refused=True)


def test_aliases_only_point_at_real_tones_and_offers_are_tones():
    assert set(ALIASES.values()) <= set(TONES)
    assert set(OFFERED) <= set(TONES)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Be more critical.", SetTone(tone="critical")),
        ("Can you be a bit more hopeful, please?", SetTone(tone="peaceful")),
        ("be serious", SetTone(tone="serious")),
        ("Stop joking.", SetTone(tone="serious")),
        ("serious mode", SetTone(tone="serious")),
        ("be yourself again", SetTone(tone=None)),
        ("Back to normal.", SetTone(tone=None)),
        ("be playful", SetTone(tone=None)),
        ("be terrified", "terrified"),
        ("be sarcastic with me", "sarcastic"),
    ],
)
def test_whole_utterance_tone_requests(text, expected):
    assert parse_tone_request(text) == expected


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
    ],
)
def test_ordinary_sentences_are_never_tone_requests(text):
    assert parse_tone_request(text) is None


def test_tone_phrases_are_not_part_of_the_exact_grammar():
    """With the persona off the command service never parses tones, so these stay ordinary conversation."""
    for text in ("be more critical", "be serious", "stop joking", "be yourself again"):
        assert parse_exact_command(text) is None


def test_spoken_outcomes_are_truthful_and_short():
    assert spoken_outcome(SetTone(tone="critical"), kind=CommandKind.EXECUTED) == "Okay, critical from my next reply."
    assert spoken_outcome(SetTone(tone="critical"), kind=CommandKind.UNCHANGED) == "I'm already critical."
    assert spoken_outcome(SetTone(tone=None), kind=CommandKind.EXECUTED) == "Back to my usual self from my next reply."
    assert (
        tone_refusal_spoken("terrified")
        == "I can't do terrified, but I can be peaceful, joyful, interested or serious."
    )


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
    assert persona_text("en") == PERSONA["en"]
    assert persona_text("en", None) == PERSONA["en"]
    assert persona_text("en", "grumpy") == PERSONA["en"]
    assert persona_text("ar", "critical") is None
