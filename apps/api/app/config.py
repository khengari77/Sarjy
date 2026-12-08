import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.budget import DEEPSEEK_MINIMUM_REQUEST_MICRO_USD, MEMORY_PRODUCER_DAILY_UNITS
from app.domain.deepgram_voices import DEFAULT_DEEPGRAM_VOICE_ID, deepgram_voice
from app.domain.voices import parse_voice_ids


def async_database_url(url: str) -> str:
    """The asyncpg form of a Postgres URL; any other URL is returned unchanged.

    Hosting platforms hand out plain ``postgres://`` / ``postgresql://`` URLs, often with libpq's ``sslmode``.
    SQLAlchemy's asyncpg dialect needs the ``postgresql+asyncpg`` scheme and takes the same modes as ``ssl``.
    """
    scheme, separator, rest = url.partition("://")
    if not separator or scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}:
        return url
    address, question, query = rest.partition("?")
    if question:
        query = "&".join(
            f"ssl={part.partition('=')[2]}" if part.startswith("sslmode=") else part for part in query.split("&")
        )
    return f"postgresql+asyncpg://{address}{question}{query}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite+aiosqlite:///./sarjy.db"
    cookie_secure: bool = False
    development_protected: bool = False
    web_service_secret: str = ""
    context_proposal_secret: str = ""
    demo_ttl_hours: int = 24
    deepgram_api_key: str = ""
    deepseek_api_key: str = ""
    openai_api_key: str = ""
    deepseek_budget_enabled: bool = True
    deepseek_daily_micro_usd: int = 250_000
    deepseek_request_micro_usd: int = 7_000
    # Shared daily Deepgram Aura-2 character reservation. Application guard, not a provider quota.
    deepgram_daily_characters: int = Field(default=50_000, ge=1)
    # Jev UI-command classifier (#168). An empty key or a false flag disables the feature.
    jev_api_key: str = ""
    jev_commands_enabled: bool = True
    jev_daily_requests: int = Field(default=2000, ge=1)
    # Automatic conversation-scoped facts after every reply (#302). Off by default; independent of memory mode.
    temporary_memory_producer_enabled: bool = False
    memory_observer_enabled: bool = False
    memory_producer_daily_units: int = Field(default=MEMORY_PRODUCER_DAILY_UNITS, ge=1)
    # Sarjy's playful character in English replies (app.domain.persona). Off sends exactly the earlier prompt.
    persona_enabled: bool = False
    # The web_search tool through DeepSeek's search API (app.domain.web_search). Off offers no tool, sends exactly
    # the earlier prompt and leaves the route unregistered.
    web_search_enabled: bool = False
    # Teach-me mode (app.domain.lessons): the start_lesson tool, the lesson block and the stop command. Off offers
    # no tool, sends exactly the earlier prompt and Jev request, and leaves the lesson routes unregistered.
    lessons_enabled: bool = False
    # Adaptive greeting timing: the browser starts the pre-recorded greeting so it ends near the moment Sarjy is ready
    # (from its own connect history and a probe of the LiveKit edge), instead of at a fixed 1.5 s. Off keeps the
    # fixed rule, and the connect hint names no URL, so the browser runs no probe.
    adaptive_greeting_enabled: bool = False
    # Daily latency drift check (app.services.latency_watch): at 04:00 UTC, yesterday's per-stage medians against the
    # week before, one ERROR line per stage that became slower. Off starts no task and reads nothing.
    latency_watch_enabled: bool = False
    # Per-user usage window (Sarjy tokens = completion tokens + prompt tokens / divisor). Off by default.
    usage_limit_enabled: bool = False
    usage_tokens_per_window: int = Field(default=40_000, ge=1)
    usage_window_hours: int = Field(default=6, ge=1, le=168)
    usage_input_divisor: int = Field(default=50, ge=1)
    # The global daily ledgers (development_budgets). False skips every global reservation without a ledger write.
    global_limits_enabled: bool = True
    # How long one call may last; also the LiveKit token's lifetime. The worker closes the call at expires_at.
    call_max_minutes: int = Field(default=60, ge=1, le=240)
    # Calls running at once across all users; 0 means no system-wide cap. One call per user always applies.
    max_concurrent_calls: int = Field(default=0, ge=0)
    # SQLAlchemy pool size for Postgres (overflow stays at the default 10); must fit the pooler's client limit.
    db_pool_size: int = Field(default=15, ge=1, le=100)
    approved_voice_ids: str = ""
    default_voice_id: str = Field(default="", pattern=r"^$|^[A-Za-z0-9_-]{1,100}$")
    livekit_url: str = ""
    # Worker name the API dispatches to; a local test worker uses its own so it never takes hosted calls.
    livekit_agent_name: str = "sarjy"
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    agent_service_secret: str = ""
    # Accounts are the way in outside local development (demo cookie). Credentials live in Supabase Auth.
    account_access_enabled: bool = False
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    # Daily Wordle kill switch.  Off by default so an unconfigured deployment
    # never reaches the external source.
    wordle_enabled: bool = False
    wordle_source_url: str = "https://www.nytimes.com/svc/wordle/v2/{date}.json"
    # The *publisher's* publication schedule, not the player's local zone.  The
    # answer for date D is only published once D begins in this zone; resolving
    # "today" in a player zone would request an unpublished future date for the
    # first hours of every local day.
    wordle_timezone: str = "America/New_York"
    # Optional pre-warm hour (0-23) in ``wordle_timezone``.  When unset only
    # the protected refresh endpoint and lazy request-time fetch run.
    wordle_refresh_hour: int | None = Field(default=None, ge=0, le=23)
    # Random rounds after today's daily (app.services.wordle_rounds). Off sends exactly the earlier Wordle responses,
    # Jev request and prompts; it does nothing while Wordle itself is off.
    wordle_random_enabled: bool = False

    @property
    def wordle_rounds(self) -> bool:
        return self.wordle_enabled and self.wordle_random_enabled

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        return async_database_url(value)

    @field_validator("approved_voice_ids")
    @classmethod
    def validate_approved_voice_ids(cls, value: str) -> str:
        # Fail at startup rather than admitting a malformed allow-list later.
        parse_voice_ids(value)
        return value

    @model_validator(mode="after")
    def default_deepgram_voice(self):
        # Deepgram Aura-2 is the only TTS, so its model string is the only valid
        # default; an empty or previously saved non-Deepgram id falls back to it.
        if deepgram_voice(self.default_voice_id) is None:
            if self.default_voice_id:
                logging.getLogger(__name__).warning(
                    "DEFAULT_VOICE_ID is not an Aura-2 voice; using %s", DEFAULT_DEEPGRAM_VOICE_ID
                )
            self.default_voice_id = DEFAULT_DEEPGRAM_VOICE_ID
        return self

    @model_validator(mode="after")
    def validate_wordle_timezone(self):
        # A disabled feature must never prevent boot; an empty value is the
        # ordinary compose/TZ interpolation case.
        if not self.wordle_enabled:
            return self
        try:
            ZoneInfo(self.wordle_timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("WORDLE_TIMEZONE_INVALID") from exc
        return self

    @model_validator(mode="after")
    def validate_deepseek_budget(self):
        if self.deepseek_budget_enabled and not (
            DEEPSEEK_MINIMUM_REQUEST_MICRO_USD <= self.deepseek_request_micro_usd <= self.deepseek_daily_micro_usd
        ):
            raise ValueError("DEEPSEEK_BUDGET_CONFIGURATION_INVALID")
        return self

    @model_validator(mode="after")
    def validate_account_access(self):
        if not self.account_access_enabled:
            return self
        if not self.cookie_secure:
            raise ValueError("ACCOUNT_ACCESS_REQUIRES_SECURE_COOKIES")
        if not (self.development_protected and self.web_service_secret):
            raise ValueError("ACCOUNT_ACCESS_REQUIRES_API_PROTECTION")
        if not (self.supabase_url.startswith("https://") and self.supabase_publishable_key):
            raise ValueError("ACCOUNT_ACCESS_REQUIRES_SUPABASE")
        if not self.supabase_publishable_key.startswith("sb_publishable_"):
            # Refuses secret keys and legacy JWT keys, which may carry the service role.
            raise ValueError("ACCOUNT_ACCESS_REQUIRES_PUBLISHABLE_KEY")
        return self
