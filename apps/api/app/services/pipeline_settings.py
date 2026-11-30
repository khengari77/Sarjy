"""Read provider configuration without leaking Settings into the domain."""

from app.config import Settings
from app.domain.pipeline import DEEPGRAM_TTS, DEEPSEEK_LLM, KEYS, TTS_KEYS


def configured_keys(config: Settings) -> set[str]:
    return {key for key in KEYS.values() if getattr(config, key.lower())}


def default_tts() -> tuple[str, str]:
    return DEEPGRAM_TTS


def tts_credential_key(config: Settings) -> str:
    return TTS_KEYS[default_tts()[0]]


def default_llm(config: Settings) -> tuple[str, str]:
    return DEEPSEEK_LLM
