"""Load job configuration lazily without changing the importing process environment."""

import os
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values

WORKER_KEYS = (
    "API_INTERNAL_URL",
    "AGENT_SERVICE_SECRET",
    "DEEPGRAM_API_KEY",
    "OPENAI_API_KEY",
    "DEEPSEEK_API_KEY",
    "ENDPOINTING_MIN_DELAY_SECONDS",
    "ENDPOINTING_MAX_DELAY_SECONDS",
    "GENERATION_FIRST_EVENT_SECONDS",
    "PREEMPTIVE_GENERATION",
    "VAD_MIN_SILENCE_SECONDS",
    "REASSURANCE_AFTER_SECONDS",
    "GLOBAL_LIMITS_ENABLED",
    "MEMORY_BACKGROUND_SAVE",
    "DEEPGRAM_API_HOST",
    "EARLY_MEMORY_TOOL",
    "SPECULATIVE_START",
)

# Deepgram's global host and its EU host (AWS Frankfurt, same key, same API). Nothing else is accepted: a typo must
# never send audio to an unknown host.
DEEPGRAM_HOSTS = frozenset({"api.deepgram.com", "api.eu.deepgram.com"})

FIRST_EVENT_SECONDS_DEFAULT = 2.5
FIRST_EVENT_SECONDS_MIN = 0.5
FIRST_EVENT_SECONDS_MAX = 30.0

VAD_MIN_SILENCE_MIN = 0.15
VAD_MIN_SILENCE_MAX = 1.0

REASSURANCE_SECONDS_DEFAULT = 1.6
REASSURANCE_SECONDS_MAX = 10.0


def preemptive_generation(values: Mapping[str, str]) -> bool:
    """Read the opt-in preemptive-generation flag; anything other than 1/true leaves it off."""
    return values.get("PREEMPTIVE_GENERATION", "").strip().casefold() in {"1", "true"}


def vad_load_options(values: Mapping[str, str]) -> dict[str, float]:
    """Silero options for the end-of-turn silence.

    The silence the voice activity detector waits for (0.55 s in the plugin) is almost all of the measured
    end-of-turn wait (issue #229). Unset keeps the plugin default; an unusable value is ignored rather than
    failing a worker that must start, so a typo can never take calls down.
    """
    raw = values.get("VAD_MIN_SILENCE_SECONDS", "").strip()
    if not raw:
        return {}
    try:
        seconds = float(raw)
    except ValueError:
        return {}
    if not VAD_MIN_SILENCE_MIN <= seconds <= VAD_MIN_SILENCE_MAX:
        return {}
    return {"min_silence_duration": seconds}


def background_memory_save(values: Mapping[str, str]) -> bool:
    """``MEMORY_BACKGROUND_SAVE`` (default off): finish automatic memory saves after the reply; 1/true turns it on."""
    return values.get("MEMORY_BACKGROUND_SAVE", "").strip().casefold() in {"1", "true"}


def early_memory_tool(values: Mapping[str, str]) -> bool:
    """``EARLY_MEMORY_TOOL`` (default off): start a forced memory call while the end of turn is still being decided."""
    return values.get("EARLY_MEMORY_TOOL", "").strip().casefold() in {"1", "true"}


def speculative_start(values: Mapping[str, str]) -> bool:
    """``SPECULATIVE_START`` (default off): start the model from the predicted context while turn/start runs."""
    return values.get("SPECULATIVE_START", "").strip().casefold() in {"1", "true"}


def global_limits_enabled(values: Mapping[str, str]) -> bool:
    """``GLOBAL_LIMITS_ENABLED`` (default on); "false", "0", "no" or "off" skip every global reservation request."""
    return values.get("GLOBAL_LIMITS_ENABLED", "").strip().lower() not in {"false", "0", "no", "off"}


def reassurance_seconds(values: Mapping[str, str]) -> float:
    """Read the slow-reply threshold; an unset value defaults, anything invalid disables."""
    raw = values.get("REASSURANCE_AFTER_SECONDS", "").strip()
    if not raw:
        return REASSURANCE_SECONDS_DEFAULT
    try:
        seconds = float(raw)
    except ValueError:
        return 0.0
    if not 0.0 <= seconds <= REASSURANCE_SECONDS_MAX:
        return 0.0
    return seconds


def first_event_seconds(values: Mapping[str, str]) -> float:
    """Read the first-event deadline, defaulting when the worker was not configured."""
    raw = values.get("GENERATION_FIRST_EVENT_SECONDS", "").strip()
    if not raw:
        return FIRST_EVENT_SECONDS_DEFAULT
    try:
        seconds = float(raw)
    except ValueError:
        raise ValueError("GENERATION_FIRST_EVENT_SECONDS must be a number between 0.5 and 30") from None
    if not FIRST_EVENT_SECONDS_MIN <= seconds <= FIRST_EVENT_SECONDS_MAX:
        raise ValueError("GENERATION_FIRST_EVENT_SECONDS must be between 0.5 and 30")
    return seconds


def read_worker_environment(env_file: Path | None = None, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    path = env_file if env_file is not None else Path(__file__).resolve().parents[2] / ".env"
    local = dotenv_values(path) if path.exists() else {}
    environment = os.environ if environ is None else environ
    return {key: environment.get(key, local.get(key) or "") for key in WORKER_KEYS}


def require_values(values: Mapping[str, str], *names: str) -> dict[str, str]:
    missing = [name for name in names if not values.get(name)]
    if missing:
        raise ValueError("Missing worker configuration: " + ", ".join(missing))
    return {name: values[name] for name in names}


def deepgram_host(values: Mapping[str, str]) -> str | None:
    """``DEEPGRAM_API_HOST``: unset keeps the plugin's default host; any value outside ``DEEPGRAM_HOSTS`` fails the job."""
    raw = values.get("DEEPGRAM_API_HOST", "").strip().lower()
    if not raw:
        return None
    if raw not in DEEPGRAM_HOSTS:
        raise ValueError("DEEPGRAM_API_HOST must be one of: " + ", ".join(sorted(DEEPGRAM_HOSTS)))
    return raw


def provider_credentials(values: Mapping[str, str], primary_provider: str) -> dict[str, str]:
    """Return the credentials the primary model and speech need; there is no second generation provider.

    A configured Deepgram host travels with them as ``DEEPGRAM_API_HOST``, so the provider factory sees one mapping.
    """
    credentials = require_values(values, "DEEPGRAM_API_KEY", "DEEPSEEK_API_KEY")
    host = deepgram_host(values)
    if host is not None:
        credentials["DEEPGRAM_API_HOST"] = host
    return credentials
