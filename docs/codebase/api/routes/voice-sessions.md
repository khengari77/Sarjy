# Voice sessions (start, end, intro)

Three routes own the life of a call from the API side: start admits the call,
dispatches the worker and mints the browser's LiveKit token; end marks the
session terminal and deletes the room; intro-complete records that the browser
played the one-time greeting. They are warm paths (once per call), not per turn,
but they decide whether a call can exist at all.

Source: [`apps/api/app/routes/voice.py`](../../../../apps/api/app/routes/voice.py),
registered by `register_voice_routes`.

## Where it sits

The browser calls `POST /v1/voice/sessions`; the API writes a `VoiceSession`,
dispatches the agent into a new LiveKit room and returns a room-scoped JWT. The
worker then connects and calls `/internal/agent/bootstrap`. Ending the call goes
through `POST /v1/voice/sessions/{id}/end`, which uses
`cleanup_room` ([`apps/api/app/services/session_cleanup.py`](../../../../apps/api/app/services/session_cleanup.py))
to delete the room. Start is behind the `/v1/` middleware gates and its own
identity dependency. End uses the cleanup identity and is still behind the
web-service and account gates. Neither involves an `/internal/` secret.

## Starting a call

### `POST /v1/voice/sessions` — `start_voice` (201)

Request `StartVoice`:

| Field | Rule |
|---|---|
| `conversation_id` | required string; must be an owned, non-deleted conversation (`owned` → 404) |
| `language` | `"ar"` or `"en"`, default `"en"` |
| `voice_id` | optional, `^[A-Za-z0-9_-]+$`, ≤100 |
| `response_tier` | optional 1–`len(TIER_CAPS)` |
| `response_preference` | response-preference enum, default automatic |
| `intro_delivery` | `"worker"` (default) or `"browser"` |

The order of checks, and why each is where it is:

1. `owned(body.conversation_id, user, db)` — a foreign or deleted chat is 404
   before anything is spent.
2. `language != "en"` → 422 `TTS_LANGUAGE_UNSUPPORTED`. Aura-2 has no Arabic
   voice and the code deliberately does not fall back silently (comment in the
   handler).
3. `livekit_url`, `livekit_api_key`, `livekit_api_secret` and
   `agent_service_secret` are required; missing names are returned upper-cased in
   a 503 `PIPELINE_NOT_CONFIGURED` together with validation `errors`.
4. `resolve_response_policy` turns the tier/preference into the response policy.
5. The `PipelineConfig` is built from `default_llm(config)` and `default_tts()`
   (STT is always `deepgram_direct/nova-3`), then `validate_pipeline` checks the
   configured keys. Every error except `VOICE_REQUIRED` blocks the start (503);
   the voice is resolved next, so `VOICE_REQUIRED` cannot be decided yet.
6. `_resolve_call_voice` resolves the voice: explicit request → saved setting →
   configured default (`resolve_voice`). The shared allow-list from `main` must contain it
   (`require_approved` → 422 `VOICE_NOT_APPROVED`) and the catalog must accept it
   (`catalog.require`). If the **saved** voice fails, the call falls back to the
   default and reports `saved_voice_unavailable`:
   - `VOICE_NOT_APPROVED`/`VOICE_UNAVAILABLE` → outcome `"removed"` and the
     saved preference is cleared later in the request;
   - any other catalog error → outcome `"transient"`, preference kept.
   `_voice_error` renames a default-voice `VOICE_UNAVAILABLE` to
   `VOICE_DEFAULT_UNAVAILABLE`; a missing default is
   `VOICE_DEFAULT_UNCONFIGURED`.
7. The stored TTS language is forced to `"en"` even if the configured default
   language is `"ar"`, so the worker never receives a config it would refuse.
8. `UPDATE session_gate SET marker=1 WHERE id=1` runs in the same transaction as
   the admission scan; that row is the cross-process serialization point for
   reservations on both SQLite and PostgreSQL.
9. A `"removed"` saved voice calls `clear_saved_voice`, which nulls
   `user_settings.approved_voice_id`, bumps the settings revision and writes
   `setting_revisions`.
10. `_admission_rejection` first flips expired `starting|active` sessions to
    `ended`, then scans every live session and applies
    `admission_error(active_owner_ids, user.id, max_calls=settings.max_concurrent_calls)`: **one live call per owner and
    `MAX_CONCURRENT_CALLS` system-wide (default 0 = no system-wide cap)**. A refusal is 429 `CALL_LIMIT_REACHED`.
11. `_plan_intro` decides the greeting. Only `intro_delivery="browser"` changes
    the stored pipeline (`intro_delivery`, `intro_kind`) and adds the response
    `intro` with an `asset` path (`<voice_id>/<kind>.mp3`) when the voice id
    matches `VOICE_ID_PATTERN`. `intro_for` returns `full` until
    `user_settings.intro_seen_at` is set, then `short`; Arabic on Deepgram gets
    no intro.
12. A `VoiceSession` is inserted: random UUID, owner, conversation, room name
    `"sarjy-" + uuid4`, `status="starting"`, `expires_at = now + CALL_MAX_MINUTES` (default 60),
    and the pipeline JSON. Commit.
13. Dispatch reuses one LiveKit control-plane client per event loop through
    `LiveKitClients` (a `WeakKeyDictionary` keyed by loop; `get` creates on first
    use and `aclose` closes the loop's client). `agent_dispatch.create_dispatch`
    targets `config.livekit_agent_name` (default `sarjy`) with metadata
    `{"session_id": <id>}`.
14. The token is a JWT for `user.id` with a 10-minute TTL and room grants
    (`room_join`, `can_publish`, `can_subscribe`, `can_publish_data`) for the new
    room only.
15. Any dispatch/token exception marks the session `failed`, commits, refreshes,
    best-effort `cleanup_room` (ignoring `ValueError`) and returns 503
    `VOICE_DISPATCH_FAILED`. A failed session no longer counts as active, so the
    capacity is released.
16. `_log_session_created` writes one structured line with pre-commit, commit,
    dispatch and server milliseconds; logging exceptions are suppressed so
    timing can never fail a call.

Response:

```json
{
  "id": "…", "url": "…", "token": "…", "expires_at": "…",
  "voice": {"id": "…", "name": "…", "languages": [], "gender": "…",
            "accent": "…", "age": "…", "description": "…"},
  "voice_language": "en", "voice_source": "requested|saved|default",
  "saved_voice_unavailable": null,
  "intro": {"kind": "full", "text": "…", "asset": "…"}   // browser delivery only
}
```

Tables: `conversations` (ownership), `user_settings` (read; written when a
removed saved voice is cleared), `setting_revisions`, `session_gate`,
`voice_sessions`.

**Idempotency: none.** Each successful call creates a session; the only
protection against a retried POST creating a second call is the admission cap.
The notes record that whether the browser deduplicates above the API was not
verified.

## Ending a call

### `POST /v1/voice/sessions/{session_id}/end` — `end_voice`

Auth is the `cleanup_identity` dependency: the account session in account mode and
the demo cookie otherwise. The account gate has no exemption for this path, so in
account mode a live account session is required.

The handler loads the session, requires `owner_id == user.id` (else 404), and if
the status is `starting` or `active` performs a conditional update to `ended`
with `expires_at=now`. Other statuses are left alone. It then calls
`cleanup_room`:

1. Only `ended`/`failed` may be cleaned; anything else raises
   `SESSION_NOT_TERMINAL` (which the route does not produce, because it ends the
   session first).
2. `room_cleanup_completed_at` already set → `"already_complete"`, no provider
   call.
3. `db.commit()` happens **before** the network wait, so no transaction is held
   across LiveKit.
4. Missing LiveKit config → `ROOM_CLEANUP_NOT_CONFIGURED`.
5. Room delete runs under a 10-second total timeout. A Twirp `not_found` counts
   as success (absence is evidence at observation time); any other provider or
   transport failure raises `ROOM_CLEANUP_FAILED`.
6. A `failed` session whose expiry is still in the future returns `"pending"`:
   a dispatch that timed out may still materialise a room later. Otherwise
   `room_cleanup_completed_at` is written and the result is `"complete"`.

Response `{"status": <session status>, "cleanup": "already_complete"|"complete"|"pending"}`.
A cleanup `ValueError` becomes 503 with `{"code": <code>, "cleanup": "pending"}`.

Idempotency: a second end does not reset the budget or ledger, and cleanup is
skipped after completion. Tables: `voice_sessions`.

## Browser greeting acknowledgement

### `POST /v1/voice/sessions/{session_id}/intro-complete` — `intro_complete` (204)

Registered by `_register_intro_complete_route`; auth is plain `identity` plus an
owner check (404). It calls `_browser_intro_is_complete` before writing: the
session must still be live (`call_is_live` at the current time), the frozen
pipeline must say `intro_delivery == "browser"`, `intro_kind == "full"`, and
`bootstrapped is True`. When all hold it calls `mark_intro_seen`; otherwise it
does nothing. Either way the response is 204.

- Tables: `voice_sessions` (read), `user_settings` (insert-ignore + conditional
  update of `intro_seen_at`).
- Idempotency: `mark_intro_seen` sets the timestamp only while it is null, and
  the insert-ignore lets the worker and browser paths race without an
  integrity error.
- This is stricter than the worker's `/internal/agent/intro-played`, which trusts
  the worker; see [`worker-routes.md`](worker-routes.md).

### `GET /v1/voice/connect-hint` and `POST /v1/voice/sessions/{session_id}/start-timing` (adaptive greeting)

Both are registered by `_register_greeting_timing_routes`.

**`connect_hint`** returns a `ConnectHint`.
- While `adaptive_greeting_enabled` is off, it returns `{"enabled": false}` and
  names no URL, so the browser runs no probe.
- While it is on, it also returns `livekit_url`, the same URL every session
  response already carries, so the browser can time HEAD requests to the
  LiveKit edge (`connectProbe.ts`).

**`start_timing`** takes a `StartTiming`: millisecond offsets from the
greeting hold's start, keyed by `START_TIMING_FIELDS`, plus the greeting kind
and the estimate's source.
- It returns 404 for a missing session or another person's.
- It writes one `voice_start_timing` log line, with each value clamped to
  0–600 000 ms.
- Nothing is stored. The numbers exist to tune `PROBE_BASE_MS` and
  `PROBE_ROUND_TRIPS` from real calls.

## Invariants and gotchas

- **Two is the system cap, one is the owner cap**; "live" means status
  `starting|active` with `expires_at > now`. Expired sessions are reaped to
  `ended` at admission, but reaping is not room cleanup: `room_cleanup_completed_at`
  stays null and no room delete is invented.
- **`session_gate` is the lock.** The marker update must stay in the same
  transaction as the scan, or two API processes could both admit the second call.
- **Language is always English.** Arabic is refused at start and the stored TTS
  language is forced to `en` even when configuration says otherwise.
- **Only a definitive `removed` clears the saved voice**; a transient catalog
  failure falls back for this call and keeps the preference.
- **Dispatch failure frees capacity.** The session is marked `failed`, which is
  not an active status, and best-effort cleanup runs.
- **The 60-second post-end window** in the worker guard (see
  [`worker-routes.md`](worker-routes.md)) exists because this route sets
  `expires_at=now`; finalize/metrics/confirm still have a minute to write.
- **`LiveKitClients` is per process and per loop**, never shared across event
  loops, because `LiveKitAPI` owns an `aiohttp` session bound to its loop.

## Symbol map

| Symbol | Role | Inputs → outputs |
|---|---|---|
| `register_voice_routes` | composition point | app, config, catalog, approved voice ids, db, identity, cleanup identity, `owned`, optional `LiveKitClients` → registers start/end/intro |
| `LiveKitClients` | per-loop LiveKit client cache | factory → client; `get` returns or creates, `aclose` closes the current loop's client |
| `LiveKitClients.get` | reuse the control-plane client | callable factory → client |
| `LiveKitClients.aclose` | close the loop's client | None → None |
| `_log_session_created` | timing log line | fields dict → None (exceptions suppressed) |
| `StartVoice` | start request model | body validation → conversation, language, voice, tier, preference, intro delivery |
| `_admission_rejection` | reaper + admission policy | db, user, now → `CALL_LIMIT_REACHED` or None |
| `_voice_error` | catalog error → HTTP error | exception, source → `HTTPException` |
| `_resolve_call_voice` | voice precedence and fallback | config, catalog, requested, saved → `(voice, source, saved_unavailable|null)` |
| `_plan_intro` | greeting plan | body, seen, TTS provider, voice id → `(pipeline extras, response extras)` |
| `_browser_intro_is_complete` | strict browser-intro gate | session → bool |
| `_register_intro_complete_route` | intro route | app, db, identity → registers `intro_complete` |

## Tests

`tests/test_session_lifecycle.py` covers the two-call cap, same-owner refusal,
expired reaping, failed dispatch releasing capacity, idempotent double end, room
absence vs provider errors, the timeout, no ledger reset, and SQLite/PostgreSQL
serialization. Greeting delivery: `tests/test_intro_delivery.py`,
`tests/test_intro_greeting.py`. Voice resolution: `tests/test_voices.py`.
End-to-end call start: `tests/test_day2_integration.py`,
`tests/test_identity.py`.
