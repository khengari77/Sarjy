import ast
from pathlib import Path

import pytest
from app.domain.contracts import (
    PREFERENCE_MAX_TIER,
    TIER_CAPS,
    ResponsePolicy,
    ResponsePreference,
    resolve_response_policy,
)
from app.domain.pipeline import PipelineConfig
from app.domain.policy import (
    BASE_INSTRUCTIONS,
    LEGACY_OUTPUT_TOKENS,
    VOICE_RULES,
    WORDLE_CLOSED_RULE,
    WORDLE_MODE_INSTRUCTIONS,
    WORDLE_MODE_NUDGE,
    WORDLE_OPEN_RULES,
    compose_system_message,
    length_guidance,
    normalize_language,
    pipeline_instructions,
    pipeline_policy,
)
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

WORD_TARGETS = {1: 15, 2: 40, 3: 90, 4: 180, 5: 350}
ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_DOMAIN_IMPORTS = {
    "aiohttp",
    "asyncpg",
    "fastapi",
    "httpx",
    "openai",
    "requests",
    "sqlalchemy",
}


def test_policy_module_stays_a_pure_functional_core():
    """The domain layer must not reach into I/O, providers or the database."""
    tree = ast.parse((ROOT / "apps/api/app/domain/policy.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & FORBIDDEN_DOMAIN_IMPORTS


def config(**overrides):
    values = {
        "stt": {"provider": "deepgram_direct", "model": "nova-3", "language": "en"},
        "llm": {"provider": "deepseek_direct", "model": "deepseek-flash", "language": "en"},
        "tts": {"provider": "deepgram_direct", "model": "aura-2", "voice_id": "voice", "language": "en"},
    }
    values.update(overrides)
    return PipelineConfig(**values)


def test_every_tier_derives_its_exact_cap_and_cannot_be_overridden():
    assert TIER_CAPS == (64, 128, 256, 512, 1024)
    for tier, cap in enumerate(TIER_CAPS, start=1):
        built = config(response_tier=tier)
        assert built.max_output_tokens == cap
        assert built.model_dump()["max_output_tokens"] == cap
    # The cap is derived output, never client input.
    with pytest.raises(ValidationError):
        config(max_output_tokens=64)
    with pytest.raises(ValidationError):
        config(max_output_tokens=96)
    with pytest.raises(ValidationError):
        config(response_tier=0)
    with pytest.raises(ValidationError):
        config(response_tier=6)


def test_frozen_config_cannot_drift_after_construction():
    built = config()
    with pytest.raises(ValidationError):
        built.response_tier = 5
    with pytest.raises(ValidationError):
        built.llm.provider = "deepseek_direct"
    assert built.response_tier == 2 and built.max_output_tokens == 128


def test_classified_tiers_are_bounded_by_saved_preference():
    for preference, limit in PREFERENCE_MAX_TIER.items():
        assert resolve_response_policy(preference, classified_tier=5).tier == limit


def test_resolved_configuration_preserves_explicit_preference_overrides():
    assert config(response_tier=5, response_preference="brief").max_output_tokens == 1024
    assert config(response_tier=3, response_preference="balanced").response_tier == 3
    assert config(response_tier=5, response_preference="detailed").max_output_tokens == 1024


def test_complexity_cannot_change_policy_or_reach_the_provider_config():
    # Complexity is deliberately absent from the session config, so it cannot
    # alter reasoning or instructions even by accident.
    with pytest.raises(ValidationError):
        config(complexity="complex")
    for tier in range(1, 6):
        policy = resolve_response_policy(ResponsePreference.AUTOMATIC, tier)
        assert compose_system_message("en", policy) == compose_system_message("en", policy)


def test_guidance_targets_words_and_never_exposes_caps_or_tokens():
    for tier, words in WORD_TARGETS.items():
        guidance = length_guidance(tier, "en")
        assert f"{words} words" in guidance
        assert not any(str(cap) in guidance for cap in TIER_CAPS)
        assert "token" not in guidance.lower()


def test_arabic_guidance_is_authored_separately_and_avoids_encouraging_token_counts():
    for tier in range(1, 6):
        arabic = length_guidance(tier, "ar")
        assert arabic != length_guidance(tier, "en")
        assert arabic.strip() == arabic and arabic
        assert not any(str(cap) in arabic for cap in TIER_CAPS)
    assert normalize_language("ar") == "ar"
    assert normalize_language("fr") == "en"
    assert normalize_language(None) == "en"
    with pytest.raises(ValueError):
        length_guidance(0, "en")
    with pytest.raises(ValueError):
        length_guidance(6, "en")


def test_composed_message_is_complete_and_deterministic():
    policy = resolve_response_policy(ResponsePreference.BALANCED, explicit_tier=3)
    message = compose_system_message("en", policy)
    assert message.startswith(BASE_INSTRUCTIONS["en"])
    assert length_guidance(3, "en") in message
    assert message.endswith(VOICE_RULES["en"])
    assert message == compose_system_message("en", policy)
    arabic = compose_system_message("ar", policy)
    assert arabic.startswith(BASE_INSTRUCTIONS["ar"]) and arabic != message


def test_stored_pipeline_recovers_policy_including_legacy_sessions():
    assert pipeline_policy({}).tier == 2
    assert pipeline_policy({"max_output_tokens": LEGACY_OUTPUT_TOKENS}).max_output_tokens == 128
    assert pipeline_policy({"max_output_tokens": 512}).tier == 4
    assert pipeline_policy({"response_tier": 5}).max_output_tokens == 1024
    # A contradictory or malformed stored value is repaired instead of trusted.
    assert pipeline_policy({"response_tier": 5, "response_preference": "brief"}).tier == 5
    assert pipeline_policy({"response_preference": "nonsense"}).tier == 2
    assert pipeline_policy({"response_tier": "not-a-tier"}).tier == 2
    assert pipeline_policy({"response_tier": 99}).tier == 5
    assert pipeline_policy({"max_output_tokens": 999}).tier == 2
    assert pipeline_instructions({"llm": {"language": "ar"}}) == compose_system_message(
        "ar", ResponsePolicy.for_tier(2)
    )


@given(
    tier=st.integers(min_value=1, max_value=5),
    language=st.sampled_from(["en", "ar"]),
    preference=st.sampled_from(list(ResponsePreference)),
)
def test_policy_properties_hold_for_every_tier_language_and_preference(tier, language, preference):
    policy = resolve_response_policy(preference, tier)
    message = compose_system_message(language, policy)
    assert policy.tier == tier
    assert policy.max_output_tokens == TIER_CAPS[policy.tier - 1]
    assert message == compose_system_message(language, policy)
    assert length_guidance(policy.tier, language) in message
    assert not any(str(cap) in message for cap in TIER_CAPS)


@given(tier=st.integers(1, 5), preference=st.sampled_from(list(ResponsePreference)))
def test_normalized_configuration_is_idempotent_and_does_not_mutate(tier, preference):
    from app.domain.policy import normalize_pipeline

    source = {"response_tier": tier, "response_preference": preference.value}
    before = dict(source)
    resolved = normalize_pipeline(source)
    assert source == before
    assert normalize_pipeline(resolved) == resolved
    assert resolved["max_output_tokens"] == TIER_CAPS[tier - 1]


def test_instructions_deny_unperformed_capabilities():
    """The model must not claim a UI/DB action the application did not perform."""
    policy = ResponsePolicy.for_tier(2)
    english = compose_system_message("en", policy)
    arabic = compose_system_message("ar", policy)
    assert "Never claim to have changed a setting" in english
    assert "لا تدّعِ تغيير إعداد" in arabic


def test_instructions_tell_the_model_the_app_performs_settings_commands():
    # A refusal like "I can't change the theme" was spoken to users although the application can;
    # the model must redirect to a short phrase instead of calling the action impossible.
    for language, phrase in (("en", "dark mode"), ("ar", "الوضع الداكن")):
        text = BASE_INSTRUCTIONS[language]
        assert phrase in text
        assert "did not catch" in text if language == "en" else "لم تفهمه" in text
    english = BASE_INSTRUCTIONS["en"]
    assert "do not say it is impossible" in english and "do not claim it is done" in english
    assert "Never claim to have changed a setting" in english, "the truthfulness rule must remain"


def test_instructions_name_the_panels_the_application_opens():
    # On a real call (1 Dec) the model answered "I can't open panels or menus myself" to "show the help menu".
    english = BASE_INSTRUCTIONS["en"]
    assert "opens the help panel, the Memories panel and the conversation history" in english
    for phrase in ('"show my memories"', '"show my conversations"', '"help"'):
        assert phrase in english, phrase
    assert "did not catch it as a command" in english


def test_instructions_never_deny_memories_that_are_in_context():
    # The model said "I don't have anything saved" while memory records were in its context.
    from app.domain.context import untrusted_data_prefix

    english = BASE_INSTRUCTIONS["en"]
    marker = untrusted_data_prefix("memory", "x").split(",")[0]
    assert f'"{marker}"' in english
    assert "never say you have nothing saved" in english


def test_a_forget_notice_is_not_counted_as_a_saved_memory():
    # Retraction notices share the memory prefix (context_assembly); the rule above must not make the model
    # hint that a forgotten memory still exists.
    english = BASE_INSTRUCTIONS["en"]
    assert "asked you to forget something is not a saved memory" in english
    assert "never hint at what was forgotten" in english


def test_english_instructions_are_english_only():
    english = BASE_INSTRUCTIONS["en"]
    assert "Reply in English." in english
    assert "Arabic" not in english and "bilingual" not in english


CAPABILITY_KEYWORDS = {
    "en": (
        "weather",
        "propose_memory",
        "propose_forget",
        "recall",
        "undo",
        "never done by voice",
        "trash icon",
        "play_wordle",
        "submit_wordle_guess",
        "wordle_status",
        "close_wordle",
        "letter by letter",
        "dark or light",
        "speaking speed",
        "captions",
        "man's or woman's voice",
        "what you can do",
        "warm, concise",
    ),
    "ar": (
        "الطقس",
        "propose_memory",
        "propose_forget",
        "recall",
        "undo",
        "بالصوت أبدًا",
        "سلة المهملات",
        "play_wordle",
        "submit_wordle_guess",
        "wordle_status",
        "close_wordle",
        "حرفًا حرفًا",
        "الوضع الداكن",
        "سرعة الكلام",
        "الترجمة النصية",
        "صوت رجل أو امرأة",
        "عمّا تستطيع",
        "ودود",
    ),
}


@pytest.mark.parametrize("language", ["en", "ar"])
def test_instructions_cover_every_capability(language):
    # A capability added or removed in code must change this list and the persona together.
    # The Wordle rules are part of the prompt while the popup is open.
    text = BASE_INSTRUCTIONS[language] + WORDLE_OPEN_RULES[language]
    for keyword in CAPABILITY_KEYWORDS[language]:
        assert keyword in text, keyword


@pytest.mark.parametrize("language", ["en", "ar"])
def test_instructions_name_the_forget_topic_and_scope_arguments(language):
    # This prompt is also the fallback when Jev is unavailable and nothing is forced.
    text = BASE_INSTRUCTIONS[language]
    assert "propose_forget(topic, scope)" in text
    assert "propose_forget(query)" not in text
    assert "this_chat" in text and "everything" in text


@pytest.mark.parametrize("language", ["en", "ar"])
def test_wordle_rules_follow_the_popup_state(language):
    policy = resolve_response_policy(ResponsePreference.AUTOMATIC, 3)
    opened = compose_system_message(language, policy, wordle_open=True)
    closed = compose_system_message(language, policy, wordle_open=False)
    legacy = compose_system_message(language, policy)
    # Wordle mode: the game prompt replaces the assistant persona and replies use the shortest length.
    assert opened.startswith(WORDLE_MODE_INSTRUCTIONS[language])
    assert BASE_INSTRUCTIONS[language] not in opened and WORDLE_MODE_NUDGE[language] in opened
    assert length_guidance(1, language) in opened
    assert len(opened) < len(closed)
    assert WORDLE_CLOSED_RULE[language] in closed and WORDLE_OPEN_RULES[language] not in closed
    for tool in ("play_wordle", "submit_wordle_guess", "wordle_status", "close_wordle"):
        assert tool not in closed
    # An older worker sends no popup state: it keeps the full rules it was built for.
    assert legacy.startswith(BASE_INSTRUCTIONS[language]) and WORDLE_OPEN_RULES[language] in legacy
    assert pipeline_instructions({"llm": {"language": language}}, wordle_open=True) == compose_system_message(
        language, pipeline_policy({}), wordle_open=True
    )


def test_instructions_stay_compact_because_they_are_sent_every_turn():
    assert len(BASE_INSTRUCTIONS["en"]) < 2700 and len(BASE_INSTRUCTIONS["ar"]) < 2700
    assert "markdown" in VOICE_RULES["en"]
