# Voice catalogue, conversation titles and the weather tool

Three services that each adapt one external thing: the server-owned voice
allow-list and static Deepgram Aura-2 catalogue
([`voices.py`](../../../../apps/api/app/services/voices.py)), best-effort
conversation titles behind a sentinel title
([`titles.py`](../../../../apps/api/app/services/titles.py)), and geocoding plus
current weather from Open-Meteo with strict validation
([`weather.py`](../../../../apps/api/app/services/weather.py)). Each keeps
credentials and raw provider data server-side and turns every failure into a
code the routes can map to a status.

---

## `apps/api/app/services/voices.py` — voice catalogue and approval

### Purpose

Owns the server-curated voice allow-list and a static Aura-2 catalogue. It
resolves which voice a call uses (explicit request, saved setting, configured
default), validates that choice against the allow-list, and decides the
language that belongs to a resolved voice.

### Where it sits

Constructed in `main.create_app` as `DeepgramVoices()`. `approved_voice_ids` is
computed once there and passed to the action, system, voice and worker
registrations, so every path checks the same set. Used by:

- `routes/voice.py::_resolve_call_voice` — `resolve_voice`, `require_approved`,
  `catalog.require` and `saved_voice_outcome` on every call start;
- `routes/system.py` — `GET /v1/voices` calls `catalog.list` and keeps only
  approved ids, so the picker offers exactly the voices a save accepts;
- `routes/actions.py` — voice-selection actions use the catalogue and the
  approved set;
- `services/commands.py` — spoken voice changes call `find_by_name` and
  `find_by_trait` through `getattr`, so a catalog that lacks them is tolerated.

Reads no database; the saved voice id is loaded from `user_settings` by the
caller. On every call start, but not on the path to a turn's first audio.

### Types

| Symbol | Behaviour | Fields / invariants |
|---|---|---|
| `VoiceOption` | One frozen catalogue entry. | `id`, `name`, `languages: tuple[str, ...] = ()`, optional `gender`, `accent`, `age`, `description`. The comment: traits are read from provider labels only when they are plain strings; an unknown trait stays `None` and no trait is ever inferred. |
| `VoiceCatalog` | One page of options. | `voices: tuple[VoiceOption, ...]`, `next_page_token: str \| None`. |
| `VoiceCatalogError` | Coded catalogue failure. | `code: str`, `status: int = 503`; routes convert it to `HTTPException(status, detail={"code": code})`. |
| `VoiceProvider` | The protocol the API consumes: `list(search, next_page_token, voice_id)`, `require(voice_id)`, `find_by_name(name)`, `find_by_trait(trait, value, approved)`. | The test seam for a fake catalogue. |

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `approved_voice_ids` | The one allow-list. A non-empty configured list restricts to its ids; an empty list with the static `DeepgramVoices` catalogue approves every catalogue voice. The effective default (`default_voice_id`, else `DEFAULT_DEEPGRAM_VOICE_ID`, as `Settings` resolves it) is always added. | configured `str`, default id, optional catalog -> `frozenset[str]` | Another catalog with an empty list gets only the default. Parsing is `domain.voices.parse_voice_ids`, which raised at startup already. |
| `resolve_voice` | Chooses the call voice by precedence: explicit request, then saved server setting, then configured default. | three optional strings -> `(voice_id, source)` | `source` is `"requested"`, `"saved"` or `"default"`. All empty → `VoiceCatalogError("VOICE_DEFAULT_UNCONFIGURED", 503)`. Precedence lets a browser start a call without a local voice choice. |
| `require_approved` | Rejects an id outside the allow-list. | voice id, approved set -> `None` | `VoiceCatalogError("VOICE_NOT_APPROVED", 422)`. |
| `saved_voice_outcome` | Classifies a catalogue failure of a saved voice. | code -> `"removed"` or `"transient"` | `"removed"` only for `VOICE_NOT_APPROVED` and `VOICE_UNAVAILABLE`; everything else is `"transient"`. The docstring: a catalog outage, access denied or provider missing "says nothing about the voice, so the preference must survive it". Only `removed` makes the route clear the stored preference. |
| `_deepgram_option` | Maps a domain Deepgram voice to a `VoiceOption`. | domain voice -> `VoiceOption` | `languages=("en",)`: Aura-2 is English-only. |
| `DeepgramVoices` | Static catalogue built once from `DEEPGRAM_VOICES`; makes no network call. | — | `_options` is a class attribute tuple, so every instance shares it. |
| `DeepgramVoices.list` | Filters the static tuple by id and by a search string. | search, `next_page_token`, `voice_id` -> `VoiceCatalog` | Only the **query** is casefolded and whitespace-collapsed (`" ".join(search.casefold().split())`); it is matched against `option.name.casefold()` or the raw `option.description`, so the description match is case-sensitive and an internal-whitespace change in a name does not match. `next_page_token` is accepted and ignored; there is one page. |
| `DeepgramVoices.require` | Checks `domain.deepgram_voices.deepgram_voice` and returns the matching option. | voice id -> `VoiceOption` | Unknown id → `VoiceCatalogError("VOICE_UNAVAILABLE", 422)`. |
| `DeepgramVoices.find_by_name` | Exact name match. | name -> `VoiceOption` or `None` | Only the query is casefolded and whitespace-collapsed; `option.name` is only casefolded and is compared to it with `==`. Ambiguous names (more than one match) return `None`. |
| `DeepgramVoices.find_by_trait` | First option, in sorted approved-id order, whose attribute equals the value. | trait, value, approved set -> `VoiceOption` or `None` | Only approved ids are considered; an unknown trait returns `None` via `getattr(..., None)`. With the whole catalogue approved, "a man" resolves to `aura-2-apollo-en` (Apollo) and "a woman" to `aura-2-amalthea-en` (Amalthea). |

### Invariants and gotchas

- `Settings` already refuses a malformed allow-list at startup and rewrites a
  non-Aura-2 `default_voice_id` to `DEFAULT_DEEPGRAM_VOICE_ID`, so this module
  does not have to defend against those shapes in production; it still validates
  each call because tests and scripts construct the helpers directly.
- Credentials and raw provider metadata never leave the server: `VoiceOption`
  carries only the fields listed above, and the catalogue is static.
- `saved_voice_outcome` is the only gate on clearing stored state; a transient
  failure must never delete a user's preference.
- The call-admission route in `routes/voice.py` rejects non-English requests with
  422 `TTS_LANGUAGE_UNSUPPORTED` and stores `language="en"` in the pipeline,
  because Aura-2 speaks English only.
- `routes/voice.py::_voice_error` renames a `VOICE_UNAVAILABLE` raised for the
  configured default to `VOICE_DEFAULT_UNAVAILABLE`; other codes pass through
  with their status.

### Tests

`tests/test_voices.py` (parse and reject, catalog search, unapproved voice
reserves nothing, default-versus-saved precedence, language rules, clearing a
saved voice, `removed` versus `transient`, frozen voice per call, tier and
preference bootstrap, configured Arabic default never stored),
`tests/test_actions.py`, `tests/test_finalized_commands.py`,
`tests/test_voice_ui_commands.py`, `tests/test_deepgram_tts.py`.

---

## `apps/api/app/services/titles.py` — conversation titles

### Purpose

Generates a short title from the first user/assistant exchange and writes it
only while the conversation still carries the sentinel title. It is deliberately
side-effect-free with respect to the reply path: it is scheduled after the
finalizing turn commits, never raises into the caller, and a user rename always
wins.

### Where it sits

Scheduled by `routes/worker.py` in the finalize handler through
`background.add_task(generate_conversation_title, sessions, conversation_id, ...)`
after the assistant turn is committed, with `config.deepseek_api_key` and the
budget options read from `Settings`. Titles always use DeepSeek. `services/memory_producer.py` imports
`DEEPSEEK_TITLE_MODEL`, `DEEPSEEK_TITLE_URL` and `_message_content` for its own
provider call. Reads `conversations` and `turns`; writes `conversations.title`.
Calls `services.budget.reserve` and DeepSeek
over HTTP. Not on the path to first audio or on the reply path.

### Walkthrough

```mermaid
flowchart TD
    S["generate_conversation_title<br/>(background task)"] --> G{"settled, failed twice,<br/>or in flight?"}
    G -->|yes| X["return None"]
    G -->|no| C["claim _IN_FLIGHT (before any await)"]
    C --> T["_title_sources<br/>conversation + first user/assistant turns"]
    T -->|"missing conversation or turn"| N["return None"]
    T -->|"deleted or title != sentinel"| SET["_remember(..., _SETTLED)"]
    T -->|"two texts"| D["optional reserve('deepseek', ...)<br/>then fetch_title"]
    D --> W{"title returned?"}
    W -->|no| F["_record_failure"]
    W -->|yes| U["UPDATE conversations<br/>WHERE title = sentinel AND deleted_at IS NULL"]
    U -->|"rowcount == 1"| OK["_remember(..., _SETTLED); return title"]
    U -->|"rowcount != 1"| LOSE["return None (a rename won)"]
```

The in-flight claim is taken before the first `await`, so two concurrent
finalizes cannot both call the provider; the claim is discarded in `finally`.

### Constants and process-local state

`SENTINEL_TITLE = "New conversation"`, `DEEPSEEK_TITLE_MODEL = "deepseek-flash"`,
`DEEPSEEK_TITLE_URL`, `MAX_SOURCE_CHARS = 600`, `MAX_TITLE_CHARS = 60`,
`TITLE_TIMEOUT_SECONDS = 4.0`, `MAX_TRACKED_CONVERSATIONS = 1000`,
`MAX_FAILED_ATTEMPTS = 2`, `_SETTLED = -1`.

- `_STATE: OrderedDict[str, int]` — conversation id to failed attempts so far, or
  `_SETTLED` once titled or renamed; trimmed to 1000 entries (oldest first).
- `_IN_FLIGHT: set[str]` — the concurrency claim.
- Regexes `_MARKDOWN`, `_ARABIC` (Arabic block), `_LATIN`, and
  `_SYSTEM_PROMPT`, which asks for "3 to 6 words in {language}" and "only the
  title, without quotes, markdown or a trailing period".

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `_remember` | Stores the state and moves the id to the end; pops the oldest while over 1000. | conversation id, value -> `None` | Bounded process memory; LRU by recency. |
| `_record_failure` | Increments the failure count unless the entry is settled. | conversation id -> `None` | A settled conversation is never un-settled. |
| `_language_for` | Counts Arabic versus Latin characters; returns `"Arabic"` only when Arabic strictly outnumbers Latin. | user text -> `str` | Character-class heuristic, no model call. |
| `_truncate` | Prefix truncation. | text, limit (default 600) -> `str` | Bounds the prompt. |
| `build_title_messages` | Builds the system prompt plus one user message `"User: …\nAssistant: …"`, each source truncated. | user text, assistant text -> `list[dict]` | The exact provider messages, pinned by `tests/test_conversation_titles.py`. |
| `sanitize_title` | Strips markdown characters, collapses whitespace, strips edge quotes, removes one trailing period, caps at 60 characters, strips again. | object -> `str` or `None` | Returns `None` for non-strings, empty results and the sentinel itself, so a sentinel or blank title is never written. |
| `_message_content` | Defensive extraction of `choices[0].message.content`. | payload -> content or `None` | Any shape mismatch returns `None`; reused by `memory_producer`. |
| `fetch_title` | Builds the DeepSeek payload and POSTs it once. | user text, assistant text, keyword `api_key`, `transport`, `timeout` -> `str` or `None` | Returns `None` when the key is blank. Payload: `temperature=0`, `max_tokens=24`, `thinking={"type": "disabled"}`, `stream=False`. Any `TimeoutError`, `httpx.HTTPError` or `ValueError` returns `None`. The answer is sanitized. |
| `_first_turn` | First turn of one role, ordered by `(created_at, id)`. | session, conversation id, role -> `Turn` or `None` | — |
| `_title_sources` | Opens a session and decides whether a title can be attempted. | session factory, conversation id -> `(user_text, assistant_text)` \| `False` \| `None` | `None` when the conversation is missing or either first turn is missing; `False` when the conversation is deleted or the title is no longer the sentinel. The comment: "A user rename is authoritative forever: no provider call, no write." |
| `_generate_title` | Checks sources, performs the optional budget reservation, calls `fetch_title`, then writes the title under the sentinel predicate. | session factory, conversation id, keyword `api_key` and options incl. `reserve_budget`, `budget_units`, `budget_limit`, `timeout` -> `str` or `None` | No connection is held across the provider call. Records `_SETTLED` when the conversation is already titled or renamed, and after a successful write (`rowcount == 1`); a budget denial or a `None` title records a failure. Catches every exception at the boundary and records a failure instead of raising. |
| `rename_conversation` | The user's rename (#42), from the sidebar route or the rename command. | db, keyword `owner_id`, `conversation_id`, `title` -> `(Conversation, changed)` | Locks the owner's live chat (`owned_conversation`, 404 otherwise), sets the title and commits even when unchanged, to release the lock. The revision is untouched: the title is not in the model's context. Once the title is not the sentinel, auto-titling never writes again. |
| `generate_conversation_title` | Public entry point: skips settled, failed-twice and in-flight conversations, takes the in-flight claim and delegates. | session factory, conversation id, `**options` -> `str` or `None` | Never raises at the background boundary; the claim is released in `finally`. |

### Invariants and gotchas

- The sentinel predicate is repeated in the `UPDATE`, not only checked up front,
  so a rename that lands while the provider call is in flight beats the model.
- No connection is held across the HTTP call: `_title_sources` and the final
  update each open their own session and the provider call happens between them.
- A failed attempt costs a budget reservation and a provider call, which is why
  the process keeps a small failure count instead of retrying on every turn;
  after `MAX_FAILED_ATTEMPTS` the conversation is skipped until process restart.
- The state is per process and bounded: a title attempted in one API process is
  not known to another, but the sentinel `UPDATE` keeps the outcome correct.
- `fetch_title` sanitizes, so a provider answering with markdown, quotes or more
  than 60 characters still produces a storable title or `None`.
- Titles reserve DeepSeek budget only when `reserve_budget` is true, and a
  denial sends nothing. A blank key returns `None` before any work.

### Tests

`tests/test_conversation_titles.py` (persist once, never overwrite a rename,
rename during the call wins, provider failure or timeout keeps the sentinel,
sanitization cases including the length cap, Arabic first message, truncated
sources, finalize schedules after commit, titles always use DeepSeek, finalize
passes the DeepSeek key and never the OpenAI key, failure bound,
concurrent finalizes make one call, no assistant turn is not marked attempted, a
missing key means no title, a settled title is not re-read).

---

## `apps/api/app/services/weather.py` — Open-Meteo weather

### Purpose

Geocodes a city, caches the coordinates in-process, and fetches current weather
from Open-Meteo with strict numeric and shape validation. Every failure is a
coded `WeatherError`, never a partial or fabricated result.

### Where it sits

Called by the weather tool route in
`routes/worker.py` (`POST /internal/agent/tool/weather`, after the durable tool
operation claim). `close_weather_client` is called by `main._shutdown`. No
database.

### Constants and module state

`GEOCODE_CACHE_MAX_ENTRIES = 256`, `GEOCODE_CACHE_TTL_SECONDS = 86_400`,
`WEATHER_TIMEOUT_SECONDS = 8`, and
`WEATHER_LIMITS = httpx.Limits(max_keepalive_connections=4, keepalive_expiry=60)`.
Module state: `_client`, `_client_factory` and `_geocode_cache`
(`OrderedDict[(city, country), (expires_monotonic, location)]`).

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `WeatherError` | Coded weather failure; the message *is* the code; `places` names the candidates of an `AMBIGUOUS_LOCATION`. | code, places -> exception | `GET /v1/weather` maps `WEATHER_UNAVAILABLE` to 503 and the other codes to 422; the worker tool route turns it into `weather_error_body`. |
| `split_city` | Reads `"Riyadh, SA"` as city `Riyadh`, country `SA` when no country was passed separately. | city, country -> `(city, country)` | Strips whitespace; an explicit country wins. |
| `_place_label` | `name, admin1, country` of one geocoding result, for the ambiguity message. | result -> `str` | Skips missing parts. |
| `_geocode_key` | Casefolds and whitespace-normalizes city and country. | city, country -> `tuple` | The cache key; `None` country becomes the empty string. |
| `_cached_location` | Returns a non-expired cached location; drops it when expired and moves it to the end on a hit. | key -> `dict` or `None` | Uses `time.monotonic`, not wall time. |
| `_cache_location` | Stores a location with a 24 h expiry, moves it to the end and evicts the oldest above 256 entries. | key, location -> `None` | Bounded LRU. |
| `clear_weather_cache` | Clears the geocode cache. | -> `None` | Test seam; no production caller. |
| `_weather_client` | Returns the process-wide `httpx.AsyncClient`. | -> client | Rebuilds when the client is missing or closed, or when `httpx.AsyncClient` was replaced since the cached client was built: "A patched constructor owns a different transport; never reuse the old client with it." Timeout 8 s and the keep-alive limits above. |
| `close_weather_client` | Atomically takes the client and closes it. | -> `None` | Idempotent; a second call sees `None`. |
| `select_location` | Filters the geocoding results by country name or ISO code (casefolded) when a country is given; among several, a result whose name is exactly the city wins over fuzzy matches. A city plus its country pins the place. | results, country, city -> `dict` | Non-list or non-dict entries → `WEATHER_UNAVAILABLE`; no match → `LOCATION_NOT_FOUND`; still more than one → `AMBIGUOUS_LOCATION` carrying the place labels. |
| `_validate_location` | Requires `name` to be a string, `country` (when present) to be a string, and latitude/longitude to be finite non-bool numbers. | location -> `None` | A violation raises `WEATHER_UNAVAILABLE`; `bool` is rejected explicitly because it is an `int` subclass. |
| `get_current_weather` | Splits a qualified city (`split_city`), uses the cached location or geocodes (`count=5`, plus `countryCode` when the country is a two-letter code), validates and caches a four-field copy, then fetches current weather with `current=temperature_2m,wind_speed_10m,weather_code` and `timezone=auto`. | city, country -> `dict` with `city`, `country`, `current`, `units`, `timezone`, `source: "Open-Meteo"`, `source_url` | Validates `current` values (finite non-bool numbers), `current_units` (a dict) and `timezone` (a string). Any `httpx.HTTPError`, `KeyError`, `ValueError` or `OverflowError` → `WeatherError("WEATHER_UNAVAILABLE")`. The result is built only from validated values. |

### Invariants and gotchas

- `raise_for_status()` means any non-2xx answer becomes `WEATHER_UNAVAILABLE`,
  not a partial result.
- The geocode cache is per process and keyed by normalized city/country, so two
  API processes each geocode once; it is not shared state.
- The cached copy keeps only `latitude`, `longitude`, `name` and `country`, so
  the cache cannot accumulate provider payloads.
- This module is not idempotent beyond the cache; the weather tool route claims
  the tool operation before calling it and records the failure afterwards, so a
  retry does not duplicate a side effect.
- `current_units` is defaulted to `{}` in the response but must be a dict when
  present, so a provider that sends a list is rejected.

### Tests

`tests/test_weather_route_statements.py` (the session guard and turn lookup are
one joined read, and every rejection still happens),
`tests/test_properties.py`
(`select_location` and validation properties),
`tests/test_tool_operation_routes.py`, `tests/test_weather_authorization.py`
(authorization of model-chosen cities, refusals with messages and their replay,
country disambiguation and the `countryCode` search).
