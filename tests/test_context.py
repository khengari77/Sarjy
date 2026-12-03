from app.domain.context import ContextCandidate, compile_turn_context
from app.domain.pipeline import PipelineConfig, validate_pipeline


def test_exclusions_preserve_system_and_determinism():
    history = (ContextCandidate("m", "user", "Riyadh", "history"),)
    result = compile_turn_context(revision=3, instructions="Rules", history=history, excluded_ids=frozenset({"m"}))
    assert result.included_ids == ("system",)
    assert result == compile_turn_context(
        revision=3, instructions="Rules", history=history, excluded_ids=frozenset({"m"})
    )


def test_arabic_deepgram_tts_rejected():
    config = PipelineConfig(
        stt={"provider": "deepgram_direct", "model": "nova-3"},
        llm={"provider": "deepseek_direct", "model": "deepseek-flash"},
        tts={"provider": "deepgram_direct", "model": "aura-2", "voice_id": "x"},
    )
    assert {"role": "tts", "code": "TTS_LANGUAGE_UNSUPPORTED"} in validate_pipeline(config, set())


def test_deepseek_default_and_independent_deepseek_key_validation():
    from app.domain.pipeline import PRESET

    assert PRESET["llm"] == ("deepseek_direct", "deepseek-flash")
    base = {
        "stt": {"provider": "deepgram_direct", "model": "nova-3"},
        "tts": {"provider": "deepgram_direct", "model": "aura-2", "voice_id": "voice", "language": "en"},
    }
    config = PipelineConfig(**base, llm={"provider": "deepseek_direct", "model": "deepseek-flash"})
    # The OpenAI key serves memory embeddings only; it never stands in for the generation key.
    keys = {"DEEPGRAM_API_KEY", "OPENAI_API_KEY"}
    assert {"role": "llm", "code": "MISSING_CREDENTIAL"} in validate_pipeline(config, keys)
    assert validate_pipeline(config, keys | {"DEEPSEEK_API_KEY"}) == []
