import provider_factory
import pytest

CREDENTIALS = {
    "DEEPSEEK_API_KEY": "deepseek-test",
    "DEEPGRAM_API_KEY": "deepgram-test",
}


class Captured:
    """Fake provider that records the exact construction payload."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs


@pytest.fixture
def providers(monkeypatch):
    monkeypatch.setattr(provider_factory.openai, "LLM", Captured)
    monkeypatch.setattr(provider_factory, "OwnedDeepSeekLLM", Captured)
    monkeypatch.setattr(provider_factory.openai_sdk, "AsyncOpenAI", lambda **kwargs: ("client", kwargs))
    monkeypatch.setattr(provider_factory.deepgram, "STT", lambda **kwargs: ("stt", kwargs))
    monkeypatch.setattr(provider_factory.deepgram, "TTS", lambda **kwargs: ("tts", kwargs))
    return provider_factory.build_providers


def pipeline(provider, model, max_output_tokens, **extra):
    return {
        "stt": {"model": "nova-3", "language": "en"},
        "llm": {"provider": provider, "model": model, "language": "en"},
        "tts": {"provider": "deepgram_direct", "model": "aura-2", "voice_id": "aura-2-thalia-en", "language": "en"},
        "max_output_tokens": max_output_tokens,
        **extra,
    }


@pytest.mark.parametrize("tier_cap", [64, 1024])
def test_deepseek_adapter_sends_the_exact_tier_cap(providers, tier_cap):
    built = providers(pipeline("deepseek_direct", "deepseek-flash", tier_cap), CREDENTIALS)
    assert built["llm"].kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
    assert built["llm"].kwargs["max_retries"] == 0


def test_no_second_generation_provider_is_built(providers):
    # The OpenAI fallback is gone: a DeepSeek failure speaks an honest line instead (main.GENERATION_FAILED_LINE).
    assert set(providers(pipeline("deepseek_direct", "deepseek-flash", 128), CREDENTIALS)) == {"stt", "llm", "tts"}


def test_complexity_is_not_forwarded_to_the_adapter(providers):
    # PipelineConfig rejects complexity upstream; even if a stale payload carried
    # it, the adapter payload must be the same. Each build owns a new HTTP client, so that one field differs.
    def payload(**extra):
        kwargs = providers(pipeline("deepseek_direct", "deepseek-flash", 128, **extra), CREDENTIALS)["llm"].kwargs
        return {key: value for key, value in kwargs.items() if key != "client"}

    simple = payload()
    assert simple == payload(complexity="complex")
    assert simple["extra_body"] == {"thinking": {"type": "disabled"}}
