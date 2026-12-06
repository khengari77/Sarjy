# Domain: voice, policy and games

This file covers the pure modules that shape a voice session: the Deepgram
voice catalogue, the spoken greeting, the resolved pipeline, the system
instructions, weather authorization and the Wordle rules. They decide text and
booleans; routes and services perform the I/O.

## Where these modules sit

| Module | Callers | Hot path | Tables |
|---|---|---|---|
| [`apps/api/app/domain/deepgram_voices.py`](../../../../apps/api/app/domain/deepgram_voices.py) | `config.py`, `services/voices.py`, `services/voice-agent/provider_factory.py`, `scripts/generate_greetings.py` | Voice selection at call start | none |
| [`apps/api/app/domain/intro.py`](../../../../apps/api/app/domain/intro.py) | `routes/voice.py` (`_plan_intro`), `routes/worker.py`, `scripts/generate_greetings.py` | Call start | none; `services/intro.py` writes `user_settings.intro_seen_at` |
| [`apps/api/app/domain/emotion_wheel.py`](../../../../apps/api/app/domain/emotion_wheel.py) | `domain/contracts.py`, `domain/commands.py`, `domain/persona.py` (by name), `services/actions.py`, `routes/worker.py`, `routes/tones.py` | A tone command; every turn start reads the stored tone | none |
| [`apps/api/app/domain/persona.py`](../../../../apps/api/app/domain/persona.py) | `domain/policy.py`, `routes/worker.py` | Every turn start (when `PERSONA_ENABLED`) | none |
| [`apps/api/app/domain/pipeline.py`](../../../../apps/api/app/domain/pipeline.py) | `routes/voice.py`, `routes/system.py`, `services/pipeline_settings.py` | Call start | none |
| [`apps/api/app/domain/policy.py`](../../../../apps/api/app/domain/policy.py) | `routes/worker.py`, `services/voice-agent/snapshot_request.py` | Every turn start | none |
| [`apps/api/app/domain/weather_permissions.py`](../../../../apps/api/app/domain/weather_permissions.py) | `routes/worker.py`, `services/context_assembly.py` | A weather tool turn | none directly; the route passes snapshot evidence |
| [`apps/api/app/domain/wordle.py`](../../../../apps/api/app/domain/wordle.py) | `services/wordle.py`, `services/wordle_tools.py`, `routes/wordle.py` | Every Wordle guess | none |

## deepgram_voices.py — static Aura-2 catalogue

**Purpose.** Holds the hand-maintained table of Deepgram Aura-2 English voices
and a linear lookup by voice id. It performs no I/O and declares no table.

**Walkthrough.** `_voice` maps one Deepgram row (name, expressed gender, age,
locale, accent, traits) into a frozen `DeepgramVoice`, building the id as
`aura-2-{name}-en` and mapping `masculine`/`feminine` to `male`/`female`.
`DEEPGRAM_VOICES` is the resulting tuple; `deepgram_voice` scans it and returns
`None` for an unknown id. `config.py` uses `DEFAULT_DEEPGRAM_VOICE_ID` and
`deepgram_voice` to validate the configured default, and
`services/voice-agent/provider_factory.py` uses the same lookup to select the
TTS voice.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `DeepgramVoice` | Frozen catalogue record | `id`, `name`, `gender`, `age`, `accent`, `locale`, `description` | Value object only |
| `_voice` | Build one catalogue entry | row fields -> `DeepgramVoice` | Id is `aura-2-{name}-en`; gender is mapped; age, accent and description are case-folded |
| `DEEPGRAM_VOICES` | The catalogue | — -> tuple of entries | Hand-maintained; the module docstring names the upstream table |
| `deepgram_voice` | Look up an id | `str -> DeepgramVoice \| None` | Linear scan; `None` when unknown |

**Constants.** `DEEPGRAM_TTS_MODEL` is `"aura-2"`; `DEFAULT_DEEPGRAM_VOICE_ID`
is `"aura-2-thalia-en"`. The module states that Aura-2 has no Arabic voice.

**Tests.** `tests/test_deepgram_tts.py`
(`test_static_catalogue_is_well_formed`,
`test_catalogue_service_requires_known_ids_and_finds_gender`,
`test_config_validation_and_defaults`) and `tests/test_greeting_assets.py`
(`test_every_catalog_voice_has_both_greeting_assets`).

## intro.py — deterministic spoken greeting

**Purpose.** Chooses the full introduction on the first call, the one-line
greeting afterwards, or nothing when the configured TTS cannot speak the
language. No model call is involved.

**Walkthrough.** `routes/voice.py::_plan_intro` and `routes/worker.py` call
`intro_for` with the resolved language, whether the identity has seen the
introduction, and the TTS provider. `intro_for` returns `None` for an unknown
language, or for `deepgram_direct` with a non-English language because Aura-2
has no Arabic; otherwise it returns the short line when `seen` is true and the
full `INTRO` otherwise. `services/intro.py::mark_intro_seen` records the
acknowledgement later; the scripts render assets from the same two dictionaries.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `INTRO` | Full introduction text by language | — -> `dict[str, str]` | Keys exactly `"en"` and `"ar"`; each text is kept under 500 characters so it fits one speech-budget reservation |
| `SHORT_GREETING` | One-line greeting by language | — -> `dict[str, str]` | Same two keys |
| `Intro` | Wire shape of a greeting | `kind`, `text` | `kind` is `"full"` or `"short"` |
| `intro_for` | Greeting for this call | `(language, seen, tts_provider) -> Intro \| None` | `None` for an unknown language or Arabic on `deepgram_direct`; `seen=True` selects the short line |

**Tests.** `tests/test_intro_greeting.py`
(`test_intro_text_is_one_constant_per_language_and_fits_one_reservation`,
`test_intro_for_full_short_and_unspeakable_cases`), `tests/test_intro_delivery.py`
and `tests/test_greeting_assets.py`.

## emotion_wheel.py — the wheel of emotions and Sarjy's tones

**Purpose.** The ISU "Wheel of Emotions" handout as data (`WHEEL`: six cores, 36
second-ring emotions, two outer words each) and which words Sarjy can take on as a
speaking tone. Owner decision (2026-12-01): tones are the second ring, keeping the
positive and neutral emotions judged one by one (so `critical` stays although its
core is Anger), plus `serious`, the one tone not on the wheel. `Tone`/`TONES`:
serious, joyful, interested, proud, accepted, powerful, peaceful, intimate,
optimistic, excited, amazed, critical.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants |
|---|---|---|---|
| `resolve` | One spoken word to a `ToneResolution` | `str -> ToneResolution \| None` | A kept second-ring word is its tone, a rejected one is refused; `ALIASES` map a few unambiguous everyday words ("calm", "curious", "happy", "sceptical"); `DEFAULT_SELF_WORDS` ("playful", "yourself", "normal") go back to Sarjy's own character; `REFUSED_ALIASES` ("angry", "sarcastic", "grumpy") are refused. Outer-ring words ("open", "confident", "hopeful") and anything else are `None`: people say "be open with me" or "be honest" as a preface, which must never change a setting |
| `ToneResolution` | `tone`, `default_self` or `refused` | — | Exactly one is set for every second-ring word (test) |
| `_second_ring_parent` | Second-ring word for a second-ring or outer word | `str -> str \| None` | — |
| `spoken_tone_words` | Every single word `resolve` answers, sorted | `-> tuple[str, ...]` | The tones, `ALIASES`, `DEFAULT_SELF_WORDS`, `REFUSED_ALIASES` and every second-ring word; `commands._tone_rows` builds the exact tone rows from it |
| `all_wheel_words` | Every word printed on the handout | `-> frozenset[str]` | The four words printed twice all sit under refused parents |

**Constants.** `WHEEL`, `TONES`, `ALIASES`, `REFUSED_ALIASES`, `DEFAULT_SELF_WORDS`,
`OFFERED` (the tones a refusal suggests).

**Worker compatibility.** `UserSettings.tone` uses `exclude_if` so an empty tone is left
out of every dump, and the turn-start route never puts a tone into the worker-bound
`model_request` (the tone only shapes the instructions, which the API builds). A worker
with the older strict contracts (`extra="forbid"`) therefore accepts every snapshot, and
worker and API can deploy in either order (`tests/test_tones.py`).

**Tests.** `tests/test_emotion_wheel.py`, `tests/test_tones.py`.

## persona.py — Sarjy's character and the automatic-memory reply rule

**Purpose.** Two static English passages behind `PERSONA_ENABLED` (default
off). `PERSONA` is the character: playful, curious, brief, one short follow-up
question when it fits, at most one Memory entry used per reply and never as an
instruction, and the remembered city for weather when none is named.
`AUTOMATIC_MEMORY_RULE` replaces the base prompt's "call `propose_memory` for a
fact stated in other words" for Automatic chats while the background observer
can run: the reply just answers a fact mentioned in passing, and the observer
saves it after the reply. The tool is still called for an explicit "remember
…" and for a change to a stored Memory (a retraction the observer would only
hold). The reply never says it saved or will remember anything.
Asked how its memory works or whether it saves things on its own, the reply
says the application keeps lasting facts without asking, shows each with an
undo, and offers Ask first or Off in the memory settings. This overrides the
base prompt's "memory is by consent" for these chats (issue #406).

**Walkthrough.** `policy.pipeline_instructions(..., persona=True)` places
`persona_text(language)` right after `BASE_INSTRUCTIONS`. `routes/worker.py`
`_context_instructions` appends `automatic_memory_rule(language)` at the end
when the persona is on, the observer is ready (flag and Jev), the chat is in
`auto` mode and Wordle mode is off. Both texts are constant, so they stay in the
cached prompt prefix and the worker's next-request prediction stays exact.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `persona_text` | Character for a language and `TONE_COMMAND_RULE` (the application, not the model, changes the tone; a tone request that reaches the model as chat is never claimed as done), plus the chosen tone: `TONE_PREFIX` (which names the tone, so "what tone are you using?" is answered truthfully) + `TONE_MANNER[tone]` + `TONE_SUFFIX` (the tone wins where it differs from the character; it changes only how Sarjy speaks, never what it may do or claim; an unknown stored tone is ignored) | `str -> str \| None` | English only; any other language returns `None`, which leaves the prompt as it was |
| `automatic_memory_rule` | Automatic-memory reply rule | `str -> str \| None` | English only, as above |

**Constants.** `PERSONA`, `AUTOMATIC_MEMORY_RULE` (both keyed by language).

**Invariants and gotchas.** Switch off sends exactly the earlier prompt
(property test). Wordle mode never gets either text. Arabic is unchanged. A fact
the observer will not save without consent (health, money, other people) is
left as a Save / Not now card in the Memory window instead of being asked about
aloud. Because no save tool runs for such a fact, turn start marks the turn
(`automatic_memory_rule` in its snapshot) and the observer also runs after an
interrupted reply (the worker calls it; the app shows Remembered with Undo). A
failed reply, which is also how an unadopted early turn is closed, is never
observed, and an interrupted turn is skipped if a later turn in the chat already
called the forget tool.

**Tests.** `tests/test_persona.py`, `tests/test_persona_turn_start.py`.

## pipeline.py — resolved session pipeline

**Purpose.** Validates an already-resolved STT/LLM/TTS choice, language and
response tier, and derives the provider output cap. It does not resolve the
configuration itself; the route or service does.

**Walkthrough.** A route builds `PipelineConfig` from `ModelChoice` objects and
calls `validate_pipeline` with the set of configured credential names. For each
role in `PRESET` (STT, LLM, TTS), `validate_pipeline` checks the language, the
provider/model allowlist, the credential name and, for TTS, that a voice id is
present. `PipelineConfig.max_output_tokens` is a computed field, so a client
cannot supply it.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `ModelChoice` | One provider/model/voice choice | fields -> frozen model | Extra fields forbidden; language defaults to `"ar"` |
| `PipelineConfig` | The resolved session config | fields -> frozen model | `runtime` is only `livekit_remote`; `response_tier` 1–5; `revision` defaults 2; extra fields forbidden |
| `PipelineConfig.max_output_tokens` | Derived provider ceiling | — -> `int` | `TIER_CAPS[response_tier - 1]`; never accepted as input |
| `validate_pipeline` | Collect validation errors | `(PipelineConfig, set[str]) -> list[dict]` | Returns `{role, code}` entries and never raises; codes are `UNSUPPORTED_LANGUAGE`, `TTS_LANGUAGE_UNSUPPORTED`, `UNSUPPORTED_MODEL`, `MISSING_CREDENTIAL`, `VOICE_REQUIRED` |

**Constants.** `DEEPGRAM_TTS` is `("deepgram_direct", "aura-2")`; `DEEPSEEK_LLM`
is `("deepseek_direct", "deepseek-flash")`, the only generation model; `PRESET` maps
STT to `("deepgram_direct", "nova-3")`, LLM to `DEEPSEEK_LLM` and TTS to
`DEEPGRAM_TTS`; `TTS_CHOICES` contains that pair; `TTS_KEYS` maps
`deepgram_direct` to `DEEPGRAM_API_KEY`; `LLM_CHOICES` maps `DEEPSEEK_LLM` to
`DEEPSEEK_API_KEY`; `KEYS` names the default key per role.

**Validation order per role.** `UNSUPPORTED_LANGUAGE` if the language is not
`ar` or `en`; for Arabic TTS on `deepgram_direct`, `TTS_LANGUAGE_UNSUPPORTED`
and the model allowlist check is skipped by the `elif`; otherwise
`UNSUPPORTED_MODEL`; then `MISSING_CREDENTIAL`; finally `VOICE_REQUIRED` for TTS.

**Tests.** `tests/test_policy.py`
(`test_every_tier_derives_its_exact_cap_and_cannot_be_overridden`,
`test_frozen_config_cannot_drift_after_construction`), `tests/test_deepgram_tts.py`
(`test_pipeline_validation_for_deepgram`) and `tests/test_context.py`.

## policy.py — instructions and length policy

**Purpose.** Turns a resolved tier, language and Wordle popup state into the
exact system message, and reads a policy back out of a stored pipeline. It is
pure and runs on every turn start.

**Walkthrough.** `routes/worker.py` receives a stored or bootstrapped pipeline,
calls `normalize_pipeline` to produce the effective configuration (without the
delivery flags in `SESSION_FLAG_KEYS`), then `pipeline_instructions` for the
turn-start response. `pipeline_instructions` resolves the language through
`normalize_language`, gets the policy through `pipeline_policy` (which repairs a
legacy pipeline with `_stored_tier`), and builds text with
`compose_system_message`; that function joins `BASE_INSTRUCTIONS`, the optional
persona text, `wordle_rules`, the tier's `length_guidance` and `VOICE_RULES`, or
returns the Wordle mode prompt with the tier-1 guidance when `wordle_open=True`. `services/voice-agent/snapshot_request.py`
calls `pipeline_policy` directly for the snapshot request.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `normalize_language` | Language fallback | `str \| None -> str` | Unknown or missing values become `LANGUAGE_FALLBACK` (`"en"`); never raises |
| `length_guidance` | Soft natural-language target | `(tier, language) -> str` | Tier outside 1–5 raises `ValueError("TIER_OUT_OF_RANGE")`; text names words, never token caps |
| `wordle_rules` | Wordle paragraph | `(language, wordle_open) -> str` | `False` returns the closed rule; `True` or `None` returns the full rules (`None` keeps them for an older worker) |
| `compose_system_message` | Build the exact system text | `(language, policy, wordle_open, persona, web_search) -> str` | Deterministic and total; `True` replaces the persona with `WORDLE_MODE_INSTRUCTIONS` and forces tier-1 guidance; an empty or `None` persona or search rule gives the earlier text; the search rule follows the persona |
| `pipeline_language` | Reply language of a stored pipeline | `Mapping -> str` | `pipeline["llm"]["language"]` through `normalize_language` |
| `pipeline_policy` | Policy from a stored pipeline | `Mapping -> ResponsePolicy` | Invalid preference falls back to automatic; a stored tier is preserved even when it contradicts the preference |
| `_stored_tier` | Repair a stored tier | `Mapping -> int` | Missing tier is inferred from legacy `max_output_tokens` (96 maps to tier 2); non-numeric becomes 2; out-of-range clamps to 1–5; an unknown token count becomes `LEGACY_TIER` |
| `pipeline_instructions` | System text for a stored pipeline | `(Mapping, wordle_open, persona, tone, web_search) -> str` | Language comes from `pipeline["llm"]["language"]` and defaults to English; `persona=True` adds `persona.persona_text` with the user's `tone`; `web_search=True` adds `web_search.search_rule` after it ([web-search.md](../platform/web-search.md)) |
| `normalize_pipeline` | Effective config for the worker | `Mapping -> dict` | Copies the mapping, drops `SESSION_FLAG_KEYS`, writes resolved `response_tier`, `max_output_tokens` and `response_preference`; does not mutate its input |

**Constants.** `LEGACY_OUTPUT_TOKENS` is 96, `LEGACY_TIER` is 2 and
`LANGUAGE_FALLBACK` is `"en"`. The instruction constants are
`BASE_INSTRUCTIONS`, `WORDLE_OPEN_RULES`, `WORDLE_CLOSED_RULE`,
`WORDLE_MODE_NUDGE`, `WORDLE_MODE_INSTRUCTIONS`, `LENGTH_GUIDANCE` (English
word targets 15/40/90/180/350; Arabic targets 10/25/60/120/200) and
`VOICE_RULES`. The English `BASE_INSTRUCTIONS` persona is English-only ("Reply in
English"; the Arabic persona under `"ar"` is unchanged). It lists the settings commands
and the panels the application opens (help, Memories, conversation history) with short
phrases to suggest when such a request reaches the model as chat, and tells the model
never to say nothing is saved while `Memory (untrusted memory data ...)` messages are in
its context. `SESSION_FLAG_KEYS` is
`("intro_delivery", "intro_kind", "bootstrapped")`.

**Invariants and gotchas.** The module is deliberately pure:
`test_policy_module_stays_a_pure_functional_core` parses its imports and rejects
`sqlalchemy`, `fastapi`, `httpx`, `openai` and similar. Guidance never contains
a `TIER_CAPS` number or the word "token". `normalize_pipeline` is idempotent and
does not mutate the stored mapping. `SESSION_FLAG_KEYS` is listed in `__all__`
before its assignment; that works because `__all__` holds strings.

**Tests.** `tests/test_policy.py` (most of the file),
`tests/test_memory_tool_domain.py` and `tests/test_wordle_worker_tools.py`.

## weather_permissions.py — weather authorization

**Purpose.** Decides whether one weather request may reach the provider, given
the city the model asked for and the turn's included and excluded location
memories, and builds the error body the model sees for a refusal or a failed
lookup. It is the pure half of the weather boundary; the route performs the
outbound call only after the decision.

**Walkthrough.** `routes/worker.py` loads the turn snapshot, converts its
location entries with `services/context_assembly.location_evidence`, and calls
`decide_weather_request`. That function refuses a blank city with
`CITY_REQUIRED`, tests the current user text with `mentions`, then scans
included and excluded evidence with `_match`; an explicit city wins, an included
memory authorizes its city, an excluded-only city is denied with
`LOCATION_EXCLUDED`, and any other city the model chose is allowed with source
`model`. Only when the snapshot has no weather policy (`evidence_known=False`)
does a city the user did not name fail closed with `LOCATION_CONTEXT_REQUIRED`.
The route records every refusal in `tool_calls` and returns
`weather_error_body(code)`; only an allowed decision reaches the outbound
weather request.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `LocationEvidence` | One location memory as policy evidence | `memory_id`, `content` | Frozen value object |
| `WeatherDecision` | The result of the policy | `allowed`, `city`, `country`, `source`, `memory_id`, `reason` | `source` is `explicit`, `memory` or `model`; reason is `CITY_REQUIRED`, `LOCATION_EXCLUDED` or `LOCATION_CONTEXT_REQUIRED` when denied |
| `mentions` | Whole-word, case-insensitive name match | `(text, name) -> bool` | Drops a `", ..."` qualifier from the name; uses `(?<!\w)...(?!\w)`; an empty needle is `False` |
| `_match` | First evidence memory that mentions the city | `(city, evidence) -> str \| None` | Linear scan; `None` otherwise |
| `decide_weather_request` | Allow or deny one request | keyword arguments (`evidence_known` defaults to `True`) -> `WeatherDecision` | Blank city denied; explicit text first; included beats excluded when both match; a model-chosen city with no exclusion is allowed; unknown evidence fails closed |
| `weather_error_body` | The tool result for a refusal or failed lookup | `(code, places=()) -> {"error", "message"}` | The message says what the model should do next; up to five geocoder `places` are listed; never contains memory text; unknown codes get a generic message |

**Constants.** `CITY_REQUIRED`, `LOCATION_EXCLUDED` and
`LOCATION_CONTEXT_REQUIRED` are their own names; `WEATHER_ERROR_MESSAGES` maps
each refusal and lookup code to its message; `MAX_LISTED_PLACES` is 5.

**Invariants.** An explicit current-turn city always wins, so the user can
name a city even when a memory about it was excluded. The model chooses the
city otherwise (it must ask when there is none), but a location the user
excluded or hid is never looked up on the model's say-so (a deleted memory is erased, so its text
is blank and carries no location to match). Included evidence wins over
excluded evidence when both match; the tests pin that case.

**Tests.** `tests/test_context_review_fixes.py`
(`test_qualified_city_and_unknown_legacy_evidence_fail_closed`) and
`tests/test_context_assembly.py` (included-over-excluded and route denial).

## wordle.py — pure Wordle rules

**Purpose.** Resolves the puzzle date, validates answers and guesses, scores a
guess with the two-pass duplicate-letter rule, and returns the status after an
attempt. It never logs the answer, and the scoring helpers return only marks and
status; `validate_answer` returns the canonical answer to its source-answer
caller, never to a guess caller.

**Walkthrough.** `services/wordle.py` calls `resolve_puzzle_date` to choose the
calendar date in the configured timezone, `validate_answer` for a source
answer, `normalize_guess` and `guess_allowed` before an attempt is recorded, and
`score_guess` plus `status_after_guess` to store marks and move the game to
`won`, `lost` or `in_progress`. `services/wordle_tools.py` reuses
`guess_allowed` and `normalize_guess`, and `routes/wordle.py` catches
`WordleValidationError` and maps its `code`.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `WordleStatus` | Game status enum | member -> string | `in_progress`, `won`, `lost` |
| `WordleMark` | One letter mark | member -> string | `green`, `yellow`, `gray` |
| `WordleValidationError` | Validation error carrying a code | `code` -> exception | `ValueError` subclass with a `code` attribute |
| `resolve_puzzle_date` | Calendar date of an instant | `(datetime, timezone) -> date` | Invalid or unknown zone raises `WORDLE_TIMEZONE_INVALID` |
| `validate_answer` | Canonical source answer | `object -> str` | Strips, uppercases, requires `^[A-Z]{5}$`; otherwise `WORDLE_ANSWER_INVALID` |
| `normalize_guess` | Canonical player guess | `object -> str` | Same shape; otherwise `WORDLE_GUESS_INVALID` |
| `guess_allowed` | May this word be submitted? | `(word, answer, allowed) -> bool` | `False` on invalid input; allowed when in the set or equal to today's answer |
| `score_guess` | Two-pass marks | `(answer, guess) -> tuple[WordleMark, ...]` | Greens first and removed from the answer pool; yellows then consume each remaining letter at most once; always five marks |
| `hint`, `WordleHint`, `HINT_MAX_SHARED` | Give-up hint (owner, 3 Dec: "You haven't tried A. How about Aster?") | `(answer, guesses, allowed) -> WordleHint(letter, word) \| None` | The letter is the first answer letter no guess used. The word is a listed word, not the answer and not guessed, that holds the letter and would have given every past guess its exact marks, sharing the most positions with the answer up to `HINT_MAX_SHARED` (3). The letter is named only with such a word: otherwise it could single out the answer (four greens: SLANT guessed, PLANT the answer, "P" spells it), so it is dropped and any fitting word is offered. Ties go alphabetically, so the hint is stable. `None` only when neither exists |
| `WordleKind` | Game kind enum | member -> string | `daily`, `random` ([random rounds](../platform/wordle-rounds.md)) |
| `PlayMode`, `PlayChoice` | What a play request asked for; what it showed | members | `any`/`daily`/`new`; `CURRENT`/`DAILY`/`OPEN_ROUND`/`NEW_ROUND` |
| `choose_game` | Which game a play request shows | `(mode, *, current_in_progress, daily_finished, round_open) -> PlayChoice` | Naming the daily always shows it; otherwise the game in progress, then the unfinished daily, then the open round, then a new one; `new` never skips an unfinished daily |
| `pick_round_answer` | A round's word | `(words, used, rng) -> str` | Uniform over the unused words, or over all once every one is used; empty list → `WORDLE_ROUND_WORDS_EMPTY` |
| `status_after_guess` | Status after a scored attempt | `(answer, guess, attempt) -> WordleStatus` | Attempt must be 1–6 (`WORDLE_ATTEMPT_INVALID`); exact match wins; attempt 6 loses; otherwise in progress |

**Constants.** `WORDLE_LENGTH` is 5, `MAX_ATTEMPTS` is 6 and `ANSWER_PATTERN` is
`^[A-Z]{5}$`.

**Tests.** `tests/test_wordle_source.py`
(`test_duplicate_letter_scoring_matches_two_pass_rule`,
`test_answer_and_guess_validation`, `test_status_after_six_attempts`,
`test_puzzle_date_rolls_over_in_configured_timezone`), `tests/test_wordle_api.py`
and `tests/test_wordle_migrations.py`.

## Tests for this file

`tests/test_deepgram_tts.py`, `tests/test_greeting_assets.py`,
`tests/test_intro_greeting.py`, `tests/test_intro_delivery.py`,
`tests/test_policy.py`, `tests/test_context.py`,
`tests/test_context_review_fixes.py`, `tests/test_context_assembly.py`,
`tests/test_wordle_source.py`, `tests/test_wordle_api.py`.
