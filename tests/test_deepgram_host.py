"""Deepgram host for speech to text and text to speech (#264): unset keeps today's default; only known hosts."""

import provider_factory
import pytest
from config import deepgram_host, provider_credentials

VALUES = {"DEEPGRAM_API_KEY": "dg-test", "DEEPSEEK_API_KEY": "ds-test"}
PIPELINE = {
    "stt": {"model": "nova-3", "language": "en"},
    "llm": {"provider": "deepseek_direct", "model": "deepseek-flash", "language": "en"},
    "tts": {"provider": "deepgram_direct", "model": "aura-2", "voice_id": "aura-2-thalia-en", "language": "en"},
}


@pytest.fixture
def built(monkeypatch):
    calls = {}
    monkeypatch.setattr(provider_factory.deepgram, "STT", lambda **kw: calls.setdefault("stt", kw))
    monkeypatch.setattr(provider_factory.deepgram, "TTS", lambda **kw: calls.setdefault("tts", kw))
    monkeypatch.setattr(provider_factory, "build_llm", lambda config, credentials: None)
    return calls


def test_unset_keeps_the_plugin_default(built):
    credentials = provider_credentials(VALUES, "deepseek_direct")
    assert "DEEPGRAM_API_HOST" not in credentials
    provider_factory.build_providers(PIPELINE, credentials)
    assert "base_url" not in built["stt"] and "base_url" not in built["tts"]


def test_the_eu_host_is_used_for_listen_and_speak(built):
    credentials = provider_credentials({**VALUES, "DEEPGRAM_API_HOST": " API.EU.deepgram.com "}, "deepseek_direct")
    provider_factory.build_providers(PIPELINE, credentials)
    assert built["stt"]["base_url"] == "https://api.eu.deepgram.com/v1/listen"
    assert built["tts"]["base_url"] == "https://api.eu.deepgram.com/v1/speak"
    assert built["stt"]["api_key"] == built["tts"]["api_key"] == "dg-test"


@pytest.mark.parametrize("host", ["api.deepgram.com", "api.eu.deepgram.com"])
def test_known_hosts_are_accepted(host):
    assert deepgram_host({"DEEPGRAM_API_HOST": host}) == host


@pytest.mark.parametrize("host", ["api.eu.deepgram.co", "evil.example.com", "https://api.eu.deepgram.com", "eu"])
def test_any_other_host_fails_the_job_instead_of_sending_audio_there(host):
    with pytest.raises(ValueError, match="DEEPGRAM_API_HOST"):
        provider_credentials({**VALUES, "DEEPGRAM_API_HOST": host}, "deepseek_direct")
