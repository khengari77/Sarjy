# Database schema

[`apps/api/app/infrastructure/database.py`](../../../../apps/api/app/infrastructure/database.py)
is the single source of truth for the durable schema: it declares the SQLAlchemy
`Base` and every ORM model, one class per table, with the columns, primary keys,
foreign keys, unique constraints and indexes the rest of the API relies on. The
engine and session factory are built in
[`main.create_app`](composition-and-lifecycle.md); migrations live in
`migrations/` and are checked against these models by the migration tests. This
module is HOT: the per-request session returns these classes and every turn,
tool, memory and platform write maps to one of these tables.

## Where it sits

Imported by essentially every service and route. Two module-level helpers are
used everywhere:

| Symbol | Behaviour | Invariants |
|---|---|---|
| `Base` | The declarative base (`DeclarativeBase`). `main.py` runs `Base.metadata.create_all` for the SQLite bootstrap only. | One metadata object for the whole app. |
| `now` | `datetime.now(UTC).isoformat()`, the Python-side `default` on most `created_at`/`updated_at` columns. | Returns a string, never a datetime; the column type is `String(40)`. Four `created_at` columns have no default — `ReviewerInvitation`, `MemoryCaptureDecision`, `Account` and `AccountSession` — so their writers pass the value explicitly. |
| `EMBEDDING_DIMENSIONS` | `1536`. | Matches the embedding model's output width. |
| `EMBEDDING_TYPE` | `Vector(1536).with_variant(JSON(), "sqlite")`. | pgvector on PostgreSQL, a JSON placeholder on SQLite so local dev and CI exercise the same ORM without the extension. |

Conventions:

- Every timestamp is an ISO-8601 UTC **string** in `String(40)`; there is no
  server-side `now()`. Windows and expiries are therefore compared as strings
  only where the format is fixed (the code that needs real ordering parses the
  value first).
- Foreign keys are logical constraints. SQLite gets `PRAGMA foreign_keys=ON` per
  connection from `main.py`; PostgreSQL enforces them natively.
- `default=` is an ORM-side default applied on insert; `server_default=` also
  exists in the DDL. Both appear below where present.
- A column with `index=True` has its own index; `unique=True` creates a unique
  constraint. Named constraints and composite indexes are listed per model.

## Identity and admission

### `ReviewerInvitation` / `reviewer_invitations`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | UUID string. |
| `token_hash` | `String(64)` | not null, unique | SHA-256 of the invitation token; the token is never stored. |
| `created_at` | `String(40)` | not null | ISO UTC. |
| `expires_at` | `String(40)` | not null | The comment: "A reviewer credential is always bounded: the service rejects a missing or past expiry, and the column is NOT NULL as a second line of defence." |
| `revoked_at` | `String(40)` | null | Set once by `revoke_invitation`. |
| `max_identities` | `Integer` | default 8 | Lifetime identity cap. |
| `identities_created` | `Integer` | default 0 | Incremented atomically by `_claim_creation`. |
| `max_calls` | `Integer` | default 24 | "Default retained only to satisfy the NOT NULL column; admission no longer enforces a call cap (#208)." |

Written and read by [`reviewer_access.py`](reviewer-access.md).

### `ReviewerAttemptWindow` / `reviewer_attempt_windows`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `minute` | `String(40)` | primary key | UTC minute key. |
| `attempts` | `Integer` | default 0 | Global admission-attempt backstop. |

### `ReviewerSourceAttemptWindow` / `reviewer_source_attempt_windows`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `source` | `String(64)` | primary key | Per-source attempt counter key (an IP address string). |
| `minute` | `String(40)` | primary key | Composite PK `(source, minute)`. |
| `attempts` | `Integer` | default 0 | Incremented while `< 60`. |

### `ReviewerCreationWindow` / `reviewer_creation_windows`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `invitation_id` | `String(36)` | primary key, FK `reviewer_invitations.id` | Composite PK `(invitation_id, hour)`. |
| `hour` | `String(40)` | primary key | UTC hour key. |
| `created` | `Integer` | default 0 | Incremented while `< 30`. |

### `Identity` / `identities`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(64)` | primary key | UUID string for accounts, standalone id for demo/reviewer identities. |
| `token_hash` | `String(64)` | not null, unique | SHA-256 of the cookie token. |
| `expires_at` | `String(40)` | not null | Demo identities get `demo_ttl_hours`; reviewer identities 7 days; account identities the far-future `IDENTITY_EXPIRY`. |
| `invitation_id` | `String(36)` | null, FK `reviewer_invitations.id`, indexed | Non-null marks a reviewer identity; legacy demo identities have `NULL` and never authorize reviewer access. |

Every owner-scoped table points here through `owner_id`.

### `Account` / `accounts`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | Internal account id. |
| `auth_user_id` | `String(64)` | not null, unique | The credential provider's user id; the unique constraint is the "one account per person" guarantee. |
| `identity_id` | `String(64)` | not null, FK `identities.id`, unique | Exactly one durable identity per account. The column declares only the foreign key; SQLAlchemy inherits the target's `String(64)` type from `identities.id`. |
| `created_at` | `String(40)` | not null | ISO UTC. |
| `disabled_at` | `String(40)` | null | Non-null closes all sign-ins and session reads. |

### `AccountSession` / `account_sessions`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `token_hash` | `String(64)` | primary key | SHA-256 of the `sarjy_account` cookie; no separate id. |
| `account_id` | `String(36)` | not null, FK `accounts.id`, indexed | Cascade is app-level: `open_session` deletes dead sessions. |
| `created_at` | `String(40)` | not null | — |
| `expires_at` | `String(40)` | not null | `now + SESSION_TTL` (30 days). |
| `revoked_at` | `String(40)` | null | Set by sign-out or by signing in again. |

### `AccountAttemptWindow` / `account_attempt_windows`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `key` | `String(64)` | primary key | HMAC digest of the limit name and the counted value; never a raw email or address. |
| `window` | `String(40)` | primary key, indexed | UTC window start for that limit. |
| `attempts` | `Integer` | default 0 | Composite PK `(key, window)` is the counter identity. |

## Conversations, turns and voice sessions

### `Conversation` / `conversations`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | The only ownership column; `owned_conversation` matches on it. |
| `title` | `String(120)` | default `"New conversation"` | The sentinel title; `titles.py` only writes while it still holds. |
| `revision` | `Integer` | default 0 | Optimistic-concurrency counter, incremented by the mode-change action and by soft delete. |
| `memory_mode` | `String(10)` | null | Per-conversation override of the settings default. |
| `created_at` | `String(40)` | default `now` | — |
| `deleted_at` | `String(40)` | null | Soft delete; default reads and `owned_conversation` exclude it. |

### `Turn` / `turns`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `conversation_id` | `String(36)` | not null, FK `conversations.id`, indexed | — |
| `request_id` | `String(100)` | not null | Client/worker idempotency key, unique per conversation. |
| `role` | `String(20)` | not null | `"user"` or `"assistant"` in practice. |
| `text` | `Text` | not null | The stored message. |
| `status` | `String(20)` | default `"completed"` | — |
| `created_at` | `String(40)` | default `now` | Ordering key with `id` for "first turn of a role". |
| `snapshot` | `JSON` | null | Derivation/context snapshot metadata. |

Constraints and indexes: `UniqueConstraint(conversation_id, request_id)` (the
idempotency guarantee) and the index `ix_turns_conversation_status_created` on
`(conversation_id, status, created_at)` for window and status reads.

### `VoiceSession` / `voice_sessions`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `conversation_id` | `String(36)` | not null, FK `conversations.id`, indexed | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `room_name` | `String(100)` | not null, unique | One live row per LiveKit room. |
| `status` | `String(20)` | default `"starting"` | `starting`, `active`, `ended`, `failed`. |
| `expires_at` | `String(40)` | not null | Bounds a call and decides whether a failed dispatch can still materialize. |
| `pipeline` | `JSON` | not null | The frozen provider/pipeline configuration for the call. |
| `room_cleanup_completed_at` | `String(40)` | null | Written once by `cleanup_room`. |

### `SessionGate` / `session_gate`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `Integer` | primary key | The SQLite bootstrap inserts `id=1`. |
| `marker` | `Integer` | default 1 | A single row the voice call admission locks to serialize concurrent starts. |

`main.py` creates row `(id=1, marker=1)` during the SQLite lifespan bootstrap.

### `ToolCall` / `tool_calls`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `turn_id` | `String(36)` | not null, FK `turns.id`, indexed | — |
| `request_id` | `String(100)` | not null, unique | "Stable operation identity: one model tool call maps to exactly one row." |
| `name` | `String(50)` | not null | Tool name. |
| `state` | `String(20)` | default `"completed"`, server default `"completed"`, indexed | Lifecycle state of the tool operation. |
| `result` | `JSON` | null | Stored result for replay. |
| `error_code` | `String(80)` | null | Coded failure. |
| `arguments_hash` | `String(64)` | null | Detects a replayed request id with different arguments. |

Index: `ix_tool_calls_turn_state` on `(turn_id, state)`.

## Memory

### `Memory` / `memories`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `supersedes_id` | `String(36)` | null, FK `memories.id`, indexed | Lineage to the replaced memory. |
| `request_key` | `String(100)` | null | Owner-scoped idempotency key. |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `subject` | `String(120)` | null | Optional topic. |
| `content` | `Text` | not null | The remembered fact. |
| `embedding` | `EMBEDDING_TYPE` | null, **deferred** | "About 1,500 numbers per row that only semantic search reads (#81); `undefer` it there." |
| `embedding_model` | `String(60)` | default `"text-embedding-3-small"` | Which model produced the vector. |
| `source_turn_id` | `String(36)` | null, FK `turns.id`, indexed | — |
| `source_conversation_id` | `String(36)` | not null, FK `conversations.id`, indexed | — |
| `version` | `Integer` | default 1 | Bumped on replacement. |
| `status` | `String(20)` | default `"active"`, indexed | `active`, `hidden`, `deleted` or `superseded`; the memory services apply the visibility and lineage rules. |
| `scope` | `String(12)` | default `SCOPE_GLOBAL`, server default `SCOPE_GLOBAL` | Global or conversation scope. |
| `created_at`, `updated_at` | `String(40)` | default `now` | — |

Constraints and indexes: `UniqueConstraint(owner_id, request_key)` (nulls do not
collide), `ix_memories_owner_subject_status` on `(owner_id, subject, status)`,
`ix_memories_owner_status_updated` on `(owner_id, status, updated_at, id)`.

### `MemoryTerm` / `memory_terms`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `memory_id` | `String(36)` | primary key, FK `memories.id` | Composite PK `(memory_id, term)` *is* the unique constraint; there is no separate unique index. |
| `term` | `String(64)` | primary key | Derived lexical term. |
| `owner_id` | `String(64)` | not null, FK `identities.id` | Denormalized for the owner-scoped lookup. |

Index: `ix_memory_terms_owner_term` on `(owner_id, term)`.

### `MemoryWriteRequest` / `memory_write_requests`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `conversation_id` | `String(36)` | not null, FK `conversations.id` | — |
| `request_key` | `String(100)` | not null | Idempotency key. |
| `fingerprint` | `String(64)` | not null | Hash of the request payload. |
| `scope` | `String(12)` | default `SCOPE_GLOBAL`, server default `SCOPE_GLOBAL` | — |
| `state` | `String(20)` | not null | Write lifecycle. |
| `embedding` | `JSON` | null | Stored vector (JSON, not pgvector). |
| `result` | `JSON` | null | Replay payload. |
| `error_code` | `String(80)` | null | — |
| `error_status` | `Integer` | null | HTTP status to replay. |
| `created_at`, `updated_at` | `String(40)` | default `now` | — |

Unique constraint: `uq_memory_write_owner_request` on `(owner_id, request_key)`.

### `MemoryCaptureDecision` / `memory_capture_decisions`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `confirmation_id` | `String(36)` | primary key | Composite PK `(confirmation_id, revision)`. |
| `revision` | `Integer` | primary key | One row per proposal revision. |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `conversation_id` | `String(36)` | not null, FK `conversations.id`, indexed | — |
| `token_hash` | `String(64)` | not null | Digest of the confirmation token. |
| `decision` | `String(16)` | not null | The stored decision. |
| `outcome` | `String(32)` | not null | The applied outcome. |
| `target_id` | `String(36)` | null | Affected memory. |
| `target_version` | `Integer` | null | Expected version at claim time. |
| `result` | `JSON` | null | Replay payload. |
| `lease_id` | `String(36)` | null, indexed | Fenced claim identity. |
| `lease_expires_at` | `String(40)` | null | Lease timestamp written by `leases.lease_expiry`. |
| `created_at` | `String(40)` | not null | — |
| `expires_at` | `String(40)` | not null | Confirmation lifetime. |

## Context

### `ContextRevision` / `context_revisions`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `conversation_id` | `String(36)` | not null, FK `conversations.id`, indexed | — |
| `revision` | `Integer` | not null | Unique per conversation. |
| `created_by` | `String(64)` | not null, FK `identities.id` | — |
| `created_at` | `String(40)` | default `now` | — |

Unique constraint on `(conversation_id, revision)`.

### `ContextOperation` / `context_operations`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `conversation_id` | `String(36)` | not null, FK `conversations.id`, indexed | — |
| `command_type` | `String(40)` | not null | Which operation. |
| `payload` | `JSON` | default `dict` | Serialized command. |
| `revision_before`, `revision_after` | `Integer` | null | Revision transition. |
| `idempotency_key` | `String(100)` | not null, unique | One row per key. |
| `outcome` | `String(20)` | default `"pending"` | Lifecycle outcome; the services write `proposed`, `applied`, `superseded`, `undone`, `completed` and `deleted`. |
| `lease_id` | `String(36)` | null, indexed | Fenced preparation lease. |
| `lease_expires_at` | `String(40)` | null | Lease timestamp. |
| `created_at` | `String(40)` | default `now` | — |

### `ContextExclusion` / `context_exclusions`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `conversation_id` | `String(36)` | not null, FK `conversations.id`, indexed | — |
| `memory_id` | `String(36)` | not null, FK `memories.id`, indexed | The excluded memory. |
| `operation_id` | `String(36)` | not null, FK `context_operations.id`, indexed | The operation that created it (undo target). |
| `scope` | `String(20)` | default `"conversation"` | — |
| `active` | `Boolean` | default `True`, indexed | Undo flips it to false. |
| `created_at` | `String(40)` | default `now` | — |

### `ContextSnapshot` / `context_snapshots`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `turn_id` | `String(36)` | not null, FK `turns.id`, unique, indexed | One snapshot per turn. |
| `revision` | `Integer` | not null | Context revision compiled into the snapshot. |
| `canonical_messages` | `JSON` | not null | The exact messages sent. |
| `manifest` | `JSON` | not null | Block/selection inventory. |
| `pipeline_config` | `JSON` | not null | Frozen pipeline configuration. |
| `created_at` | `String(40)` | default `now` | — |

## Settings, budgets and metrics

### `UserSetting` / `user_settings`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `owner_id` | `String(64)` | primary key, FK `identities.id` | One row per owner. |
| `speaking_speed` | `Float` | default 1.0 | — |
| `captions_visible` | `Boolean` | default `True` | — |
| `approved_voice_id` | `String(100)` | null | The saved voice preference; only a definitive catalog failure clears it. |
| `response_preference` | `String(20)` | default `"automatic"` | — |
| `memory_mode` | `String(10)` | default `"auto"`, server default `"auto"` | — |
| `revision` | `Integer` | default 0 | Bumped by settings writes; the introduction mark does not touch it. |
| `updated_at` | `String(40)` | default `now` | — |
| `intro_seen_at` | `String(40)` | null | "Not a user setting: it never bumps `revision` and is not part of UserSettings." |

### `SettingRevision` / `setting_revisions`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `revision` | `Integer` | not null | Unique per owner. |
| `settings` | `JSON` | not null | Full settings snapshot at that revision. |
| `created_at` | `String(40)` | default `now` | — |

Unique constraint on `(owner_id, revision)`.

### `SettingWriteRequest` / `setting_write_requests`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | Owner-scoped replay: no conversation is needed. |
| `request_key` | `String(100)` | not null | Idempotency key. |
| `fingerprint` | `String(64)` | not null | Hash of the request payload. |
| `result` | `JSON` | not null | Replay payload. |
| `created_at` | `String(40)` | default `now` | — |

Unique constraint: `uq_setting_write_owner_request` on `(owner_id, request_key)`.

### `DevelopmentBudget` / `development_budgets`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `day` | `String(10)` | primary key | UTC date. |
| `provider` | `String(20)` | primary key | Composite PK `(day, provider)`. |
| `reserved_units` | `Integer` | default 0 | Units reserved for that `(day, provider)` row. |

### `TurnMetric` / `turn_metrics`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `turn_id` | `String(36)` | not null, FK `turns.id`, unique, indexed | One metrics row per turn. |
| `stt_ms`, `eot_ms`, `llm_ttft_ms`, `tts_ttfb_ms`, `ttfa_ms` | `Integer` | null | Stage latencies. |
| `usage` | `JSON` | null | Token/character usage reported by providers. |

## Wordle

### `WordlePuzzle` / `wordle_puzzles`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `puzzle_date` | `String(10)` | primary key | The fetch-once guarantee: "the primary key on `puzzle_date` plus the claim columns guarantee that concurrent requests make at most one source call." |
| `answer` | `String(5)` | null | Null while the row is a claim; a claim row has no answer. |
| `source` | `String(200)` | not null | Source label persisted for provenance. |
| `fetched_at` | `String(40)` | null | — |
| `payload_hash` | `String(64)` | null | SHA-256 of the canonical source payload. |
| `claim_id` | `String(36)` | null | Set by the caller that may fetch; cleared when stored or released. |
| `claim_expires_at` | `String(40)` | null | Lease expiry; an expired in-flight claim may be reclaimed. |
| `retry_after` | `String(40)` | null | Cooldown after a failed fetch. |
| `last_failure` | `String(80)` | null | Preserved failure code so a cooled-down row keeps reporting why. |
| `last_attempt_at` | `String(40)` | null | — |

### `WordleGame` / `wordle_games`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `owner_id` | `String(64)` | not null, FK `identities.id` | — |
| `puzzle_date` | `String(10)` | not null | — |
| `status` | `String(20)` | default `"in_progress"` | `in_progress`, `won`, `lost`. |
| `created_at`, `updated_at` | `String(40)` | default `now` | — |

Constraints and indexes: `uq_wordle_games_owner_date` on `(owner_id,
puzzle_date)`, `ix_wordle_games_owner_status` on `(owner_id, status)`,
`ix_wordle_games_puzzle_date` on `(puzzle_date)`.

### `WordleGuess` / `wordle_guesses`

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | `String(36)` | primary key | — |
| `game_id` | `String(36)` | not null, FK `wordle_games.id`, indexed | — |
| `owner_id` | `String(64)` | not null, FK `identities.id`, indexed | — |
| `attempt` | `Integer` | not null | 1-based attempt number. |
| `word` | `String(5)` | not null | Upper-case guess. |
| `marks` | `JSON` | not null | List of per-letter marks. |
| `request_id` | `String(100)` | not null | Client/tool idempotency key. |
| `created_at` | `String(40)` | default `now` | — |

Constraints: `uq_wordle_guesses_game_attempt` on `(game_id, attempt)` — the
concurrent-attempt guard — and `uq_wordle_guesses_owner_request` on `(owner_id,
request_id)`. "Idempotency is per owner: two owners may reuse a client-generated
id."

## Invariants and gotchas

- The `embedding` vector is deferred on the ORM model, so an ordinary `SELECT *`
  of memories does not load ~1,500 numbers; only semantic search undefer`s it.
- `MemoryTerm` encodes uniqueness in the composite primary key instead of a
  separate unique constraint.
- Reviewer invitations are always bounded: the service refuses a missing expiry
  and the column is `NOT NULL` as a second line of defence. `max_calls` exists
  only to satisfy the column.
- `WordlePuzzle.puzzle_date` is both the answer key and the lock: a claim row is
  inserted before the outbound fetch, and only the caller holding the claim may
  call the source. That is one **concurrent** fetch, not one per date forever: a
  caller may steal an in-flight lease whose expiry has passed, and once a
  released row's 60 s `retry_after` has passed it may be re-claimed and fetched
  again (up to three attempts per fetch).
- `Turn` and `WordleGuess` idempotency are enforced by unique constraints, not by
  a read-then-write check, so two concurrent requests cannot both insert.
- Changing any of this requires a matching Alembic revision: `tests/test_migrations.py`
  runs `alembic check` and the reviewer migration test,
  `tests/test_wordle_migrations.py` covers the Wordle tables and indexes, and the
  memory migration tests cover terms and embeddings.

## Tests

`tests/test_migrations.py`, `tests/test_wordle_migrations.py`,
`tests/test_accounts.py`, `tests/test_reviewer_access.py`,
`tests/test_reviewer_access_postgres.py`, `tests/test_wordle_postgres.py`,
`tests/test_memory_terms.py`, `tests/test_contracts_drift.py`.
