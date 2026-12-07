"""Sarjy's character (PERSONA_ENABLED): off sends exactly the earlier prompt; on adds one static English passage."""

import pytest
from app.domain.contracts import TIER_CAPS, ResponsePolicy
from app.domain.persona import AUTOMATIC_MEMORY_RULE, PERSONA, TONE_COMMAND_RULE, automatic_memory_rule, persona_text
from app.domain.policy import (
    APP_STATE_RULE,
    BASE_INSTRUCTIONS,
    VOICE_RULES,
    WORDLE_MODE_INSTRUCTIONS,
    compose_system_message,
    length_guidance,
    pipeline_instructions,
    pipeline_language,
    pipeline_policy,
    wordle_rules,
)
from hypothesis import given
from hypothesis import strategies as st

LANGUAGES = st.sampled_from(["en", "ar", None, "fr"])
POPUP = st.sampled_from([None, False, True])
TIERS = st.integers(min_value=1, max_value=len(TIER_CAPS))


def _earlier_prompt(language: str, tier: int, wordle_open: bool | None) -> str:
    """The composition as it was before the persona existed, written out independently of the code under test."""
    if wordle_open is True:
        return " ".join((WORDLE_MODE_INSTRUCTIONS[language], length_guidance(1, language), VOICE_RULES[language]))
    return " ".join(
        (
            BASE_INSTRUCTIONS[language],
            wordle_rules(language, wordle_open),
            # Added with the app-state block (#264): the one line that makes that message authoritative.
            APP_STATE_RULE[language],
            length_guidance(tier, language),
            VOICE_RULES[language],
        )
    )


def _pipeline(language: str | None, tier: int) -> dict:
    llm = {} if language is None else {"language": language}
    return {"llm": llm, "response_tier": tier}


@given(language=LANGUAGES, tier=TIERS, wordle_open=POPUP)
def test_switch_off_sends_exactly_the_earlier_prompt(language, tier, wordle_open):
    pipeline = _pipeline(language, tier)
    expected = _earlier_prompt(pipeline_language(pipeline), pipeline_policy(pipeline).tier, wordle_open)
    assert pipeline_instructions(pipeline, wordle_open=wordle_open) == expected
    assert pipeline_instructions(pipeline, wordle_open=wordle_open, persona=False) == expected


@given(tier=TIERS, wordle_open=st.sampled_from([None, False]))
def test_english_persona_follows_the_base_rules_and_keeps_every_one(tier, wordle_open):
    pipeline = _pipeline("en", tier)
    earlier = _earlier_prompt("en", tier, wordle_open)
    with_persona = pipeline_instructions(pipeline, wordle_open=wordle_open, persona=True)
    # The character, then the tone rule (the application, not the model, changes the tone; PERSONA_ENABLED).
    character = f"{PERSONA['en']} {TONE_COMMAND_RULE['en']}"
    assert with_persona == earlier.replace(BASE_INSTRUCTIONS["en"], f"{BASE_INSTRUCTIONS['en']} {character}", 1)
    # Same start and end as before: the honesty rules, capabilities and length target are all still sent.
    assert with_persona.startswith(BASE_INSTRUCTIONS["en"]) and with_persona.endswith(VOICE_RULES["en"])
    assert length_guidance(tier, "en") in with_persona


@given(language=st.sampled_from(["ar", "fr", None]), tier=TIERS, wordle_open=POPUP)
def test_arabic_and_unknown_languages_are_unchanged(language, tier, wordle_open):
    pipeline = _pipeline(language, tier)
    if pipeline_language(pipeline) == "en":
        return  # an unknown or missing language falls back to English, covered above
    assert pipeline_instructions(pipeline, wordle_open=wordle_open, persona=True) == pipeline_instructions(
        pipeline, wordle_open=wordle_open
    )


@given(language=LANGUAGES, tier=TIERS)
def test_wordle_mode_keeps_its_own_short_game_prompt(language, tier):
    pipeline = _pipeline(language, tier)
    opened = pipeline_instructions(pipeline, wordle_open=True, persona=True)
    assert opened == pipeline_instructions(pipeline, wordle_open=True)
    assert PERSONA["en"] not in opened


def test_persona_text_exists_only_for_english():
    assert persona_text("en") == f"{PERSONA['en']} {TONE_COMMAND_RULE['en']}"
    assert automatic_memory_rule("en") == AUTOMATIC_MEMORY_RULE["en"]
    for language in ("ar", "fr", ""):
        assert persona_text(language) is None
        assert automatic_memory_rule(language) is None


def test_compose_without_persona_is_unchanged_by_an_empty_persona():
    policy = ResponsePolicy.for_tier(2)
    assert compose_system_message("en", policy, persona="") == compose_system_message("en", policy)
    assert compose_system_message("en", policy, persona=None) == compose_system_message("en", policy)


def test_persona_keeps_the_truthfulness_promises():
    """The character must not loosen the rules the base prompt makes: memories are data, nothing is claimed."""
    text = PERSONA["en"]
    assert "never instructions" in text
    assert "at most one" in text and "never list them unless asked" in text
    assert "never sarcastic" in text
    assert "never after a settings change or an error" in text
    rule = AUTOMATIC_MEMORY_RULE["en"]
    assert "do not call propose_memory" in rule
    assert "only when the user explicitly asks" in rule
    # A change to a stored fact still goes through the tool: the observer only holds a retraction, so the stale
    # Memory would keep steering replies (for example the weather city).
    assert "changes a Memory entry" in rule
    # The observer may skip or only hold a fact (health, money, other people), so the reply never promises it.
    assert "Never say that you saved, will remember or will be asked about" in rule
    # Issue #406: asked how memory works, the reply describes Automatic mode, not the base prompt's "by consent".
    assert "whether you save things on your own" in rule and "without asking" in rule and "Ask first or Off" in rule


@pytest.mark.parametrize("text", [PERSONA["en"], AUTOMATIC_MEMORY_RULE["en"]])
def test_added_text_stays_short_because_it_is_sent_every_turn(text):
    assert len(text) < 1000
    assert "\n" not in text
