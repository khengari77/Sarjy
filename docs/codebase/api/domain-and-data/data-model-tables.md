# Data model: table inventory

This file is the column-by-column companion to [data-model.md](data-model.md).
Types, nullability and Python defaults come from
[`apps/api/app/infrastructure/database.py`](../../../../apps/api/app/infrastructure/database.py);
keys and indexes are cross-checked against `migrations/versions/`. No foreign
key declares `ondelete` or `onupdate`, and no `CHECK` constraint is declared.
Unless a row says "server default", the default is Python-side and a raw SQL
insert must supply the value.

This area owns the authoritative column inventory derived from
`apps/api/app/infrastructure/database.py` and `migrations/versions/`, with
[data-model.md](data-model.md) as its overview; [../platform/database-schema.md](../platform/database-schema.md)
is a second view of the same models.

Notation: `PK` primary key, `FK -> table.column`, `U` unique, `Ix` index,
`sd` server default.

## Identity, reviewer and account tables

### `identities` (`Identity`)

Principal writers: `services/accounts.py`, `services/reviewer_access.py`,
`routes/system.py`. Readers: `dependencies.py`, the same services and
`routes/system.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(64) | no | — | PK |
| `token_hash` | VARCHAR(64) | no | — | U |
| `expires_at` | VARCHAR(40) | no | — | ISO-8601 string |
| `invitation_id` | VARCHAR(36) | yes | — | FK -> `reviewer_invitations.id`, Ix |

### `reviewer_invitations` (`ReviewerInvitation`)

Writers and readers: `services/reviewer_access.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `token_hash` | VARCHAR(64) | no | — | U |
| `created_at` | VARCHAR(40) | no | — | — |
| `expires_at` | VARCHAR(40) | no | — | NOT NULL is a schema guarantee after the service check |
| `revoked_at` | VARCHAR(40) | yes | — | — |
| `max_identities` | INTEGER | no | 8 | — |
| `identities_created` | INTEGER | no | 0 | — |
| `max_calls` | INTEGER | no | 24 | Python default only; admission does not enforce the cap |

### `reviewer_attempt_windows` (`ReviewerAttemptWindow`)

Writers and readers: `services/reviewer_access.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `minute` | VARCHAR(40) | no | — | PK, one UTC minute |
| `attempts` | INTEGER | no | 0 | — |

### `reviewer_source_attempt_windows` (`ReviewerSourceAttemptWindow`)

Writers and readers: `services/reviewer_access.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `source` | VARCHAR(64) | no | — | PK |
| `minute` | VARCHAR(40) | no | — | PK, one UTC minute |
| `attempts` | INTEGER | no | 0 | — |

### `reviewer_creation_windows` (`ReviewerCreationWindow`)

Writers and readers: `services/reviewer_access.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `invitation_id` | VARCHAR(36) | no | — | PK, FK -> `reviewer_invitations.id` |
| `hour` | VARCHAR(40) | no | — | PK, one UTC hour |
| `created` | INTEGER | no | 0 | — |

### `accounts` (`Account`)

Writer: `services/accounts.py`. Readers: `services/accounts.py`,
`routes/accounts.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `auth_user_id` | VARCHAR(64) | no | — | U |
| `identity_id` | VARCHAR(64) | no | — | U, FK -> `identities.id` (one-to-one) |
| `created_at` | VARCHAR(40) | no | — | — |
| `disabled_at` | VARCHAR(40) | yes | — | — |

### `account_sessions` (`AccountSession`)

Writer: `services/accounts.py`. Readers: `services/accounts.py`,
`routes/accounts.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `token_hash` | VARCHAR(64) | no | — | PK |
| `account_id` | VARCHAR(36) | no | — | FK -> `accounts.id`, Ix |
| `created_at` | VARCHAR(40) | no | — | — |
| `expires_at` | VARCHAR(40) | no | — | — |
| `revoked_at` | VARCHAR(40) | yes | — | — |

### `account_attempt_windows` (`AccountAttemptWindow`)

Writers and readers: `services/accounts.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `key` | VARCHAR(64) | no | — | PK, keyed digest rather than a raw address or email |
| `window` | VARCHAR(40) | no | — | PK, Ix |
| `attempts` | INTEGER | no | 0 | — |

## Conversation, turn and session tables

### `conversations` (`Conversation`)

Principal writers: `routes/system.py` (create and per-chat memory mode),
`services/conversation_delete.py`, `services/titles.py`, `services/actions.py`.
Readers: `services/memory_mode.py`, `memory_visibility.py`,
`conversation_delete.py`, `titles.py`, `authorization.py`, `actions.py`,
`context_actions.py`, `routes/system.py`, `routes/worker.py`, `routes/voice.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `title` | VARCHAR(120) | no | "New conversation" | — |
| `revision` | INTEGER | no | 0 | Optimistic version |
| `memory_mode` | VARCHAR(10) | yes | — | Per-chat override; NULL follows the account setting |
| `created_at` | VARCHAR(40) | no | `now` | — |
| `deleted_at` | VARCHAR(40) | yes | — | Tombstone; reads filter it |

### `turns` (`Turn`)

Principal writers: `routes/worker.py` (user and assistant rows),
`services/conversation_delete.py` (text and snapshot scrub). Readers:
`routes/system.py`, `routes/worker.py`, `services/context_assembly.py`,
`context_blocks.py`, `turn_context_receipt.py`, `memory_visibility.py`,
`memory_capture.py`, `memory_producer.py`, `memory.py`, `titles.py`,
`conversation_delete.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id`, Ix |
| `request_id` | VARCHAR(100) | no | — | U with `conversation_id` |
| `role` | VARCHAR(20) | no | — | User or assistant role |
| `text` | TEXT | no | — | — |
| `status` | VARCHAR(20) | no | "completed" | — |
| `created_at` | VARCHAR(40) | no | `now` | — |
| `snapshot` | JSON | yes | — | — |

Constraints/indexes: `U(conversation_id, request_id)` (unnamed);
`Ix(conversation_id, status, created_at)` named
`ix_turns_conversation_status_created`; `ix_turns_conversation_id`.

### `voice_sessions` (`VoiceSession`)

Writer: `routes/voice.py`. Readers: `routes/voice.py`, `routes/worker.py`,
`services/conversation_delete.py`, `services/session_cleanup.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id`, Ix |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `room_name` | VARCHAR(100) | no | — | U |
| `status` | VARCHAR(20) | no | "starting" | — |
| `expires_at` | VARCHAR(40) | no | — | — |
| `pipeline` | JSON | no | — | — |
| `room_cleanup_completed_at` | VARCHAR(40) | yes | — | Set after a confirmed room cleanup |

Constraints/indexes: unique `room_name`; `ix_voice_sessions_conversation_id`;
`ix_voice_sessions_owner_id`.

### `session_gate` (`SessionGate`)

Seeded by `migrations/versions/0001_initial.py` and re-created on the SQLite
bootstrap in `main.py`. Writers execute
`UPDATE session_gate SET marker = 1 WHERE id = 1` to take the row lock;
`routes/voice.py`, `services/actions.py` and `services/context_operations.py`
use it.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | INTEGER | no | — | PK |
| `marker` | INTEGER | no | 1 | One row, id 1 |

### `tool_calls` (`ToolCall`)

Writer: `services/tool_operations.py` (insert claim, state updates). Readers:
`routes/system.py`, `services/turn_context_receipt.py`, `tool_operations.py`,
`memory_visibility.py`, `context_assembly.py`, `context_blocks.py`,
`conversation_delete.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `turn_id` | VARCHAR(36) | no | — | FK -> `turns.id`, Ix |
| `request_id` | VARCHAR(100) | no | — | U; one model tool call maps to one row |
| `name` | VARCHAR(50) | no | — | — |
| `state` | VARCHAR(20) | no | "completed" (sd "completed") | Ix |
| `result` | JSON | yes | — | Nullable after `0008` |
| `error_code` | VARCHAR(80) | yes | — | — |
| `arguments_hash` | VARCHAR(64) | yes | — | — |

Constraints/indexes: `U(request_id)`; `Ix(turn_id, state)` named
`ix_tool_calls_turn_state`; `ix_tool_calls_state`; `ix_tool_calls_turn_id`.

### `turn_metrics` (`TurnMetric`)

Writer: `routes/worker.py` (`_record_turn_metrics`, insert-ignore on `turn_id`).
Readers: `scripts/turn_latency_report.py`, `scripts/latency_charts.py` and their
tests.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `turn_id` | VARCHAR(36) | no | — | FK -> `turns.id`, U, unique Ix |
| `stt_ms` | INTEGER | yes | — | — |
| `eot_ms` | INTEGER | yes | — | — |
| `llm_ttft_ms` | INTEGER | yes | — | — |
| `tts_ttfb_ms` | INTEGER | yes | — | — |
| `ttfa_ms` | INTEGER | yes | — | — |
| `usage` | JSON | yes | — | — |

Index: unique `ix_turn_metrics_turn_id`. When the worker sends `usage_calls`, `usage` also
holds `"calls"`: one `{prompt, completion}` per model call.

### `usage_windows` (`UsageWindow`)

One rolling usage window per owner (migration `0022_usage_windows`). Writer:
`services/usage.charge` (one atomic upsert, called from `_record_turn_metrics`). Readers:
`services/usage.current` and `check`. Times are epoch seconds so the rollover compares
numbers on SQLite and PostgreSQL alike.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `owner_id` | VARCHAR(36) | no | — | PK |
| `window_started_at` | BIGINT | no | — | epoch seconds |
| `tokens_used` | BIGINT | no | `0` | Sarjy tokens in the window |

## Settings tables

### `user_settings` (`UserSetting`)

Writers: `services/actions.py`, `services/intro.py`, `services/onboarding.py`. Readers:
`routes/voice.py`, `routes/worker.py`, `routes/actions.py`,
`services/memory_mode.py`, `services/intro.py`, `services/onboarding.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `owner_id` | VARCHAR(64) | no | — | PK, FK -> `identities.id` |
| `speaking_speed` | FLOAT | no | 1.0 | — |
| `captions_visible` | BOOLEAN | no | true | — |
| `approved_voice_id` | VARCHAR(100) | yes | — | — |
| `response_preference` | VARCHAR(20) | no | "automatic" | — |
| `memory_mode` | VARCHAR(10) | no | "auto" (sd "auto") | — |
| `revision` | INTEGER | no | 0 | — |
| `updated_at` | VARCHAR(40) | no | `now` | — |
| `intro_seen_at` | VARCHAR(40) | yes | — | Not a setting; never bumps `revision` |
| `onboarding_steps` | JSON | yes | — | Ticked checklist steps (migration `0023_onboarding`); never bumps `revision` |
| `onboarding_done_at` | VARCHAR(40) | yes | — | Set once when the last step ticks; never bumps `revision` |
| `onboarding_skipped_at` | VARCHAR(40) | yes | — | Set once on skip; never bumps `revision` |

### `setting_revisions` (`SettingRevision`)

Writers and readers: `services/actions.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `revision` | INTEGER | no | — | U with `owner_id` |
| `settings` | JSON | no | — | — |
| `created_at` | VARCHAR(40) | no | `now` | — |

Constraints/indexes: `U(owner_id, revision)` (unnamed);
`ix_setting_revisions_owner_id`.

### `setting_write_requests` (`SettingWriteRequest`)

Writers and readers: `services/actions.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `request_key` | VARCHAR(100) | no | — | U with `owner_id` |
| `fingerprint` | VARCHAR(64) | no | — | — |
| `result` | JSON | no | — | Stored response for replay |
| `created_at` | VARCHAR(40) | no | `now` | — |

Constraints/indexes: `uq_setting_write_owner_request`
`(owner_id, request_key)`; `ix_setting_write_requests_owner_id`.

## Memory tables

### `memories` (`Memory`)

Principal writers: `services/memory.py`, `temporary_memory.py`,
`memory_capture.py`, `memory_auto.py`, `context_operations.py`,
`conversation_delete.py`. Readers: `memory_visibility.py`,
`conversation_delete.py`, `temporary_memory.py`, `memory_terms.py`,
`context_assembly.py`, `memory_auto.py`, `context_operations.py`,
`voice_exclusions.py`, `memory.py`, `memory_capture.py`,
`memory_eligibility.py`, `memory_tools.py`, `authorization.py`,
`routes/worker.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `subject` | VARCHAR(120) | yes | — | NULL on rows written before `0012`; legacy fallback |
| `content` | TEXT | no | — | — |
| `embedding` | VECTOR(1536) / JSON on SQLite | yes | — | `deferred=True` |
| `embedding_model` | VARCHAR(60) | no | "text-embedding-3-small" | — |
| `source_turn_id` | VARCHAR(36) | yes | — | FK -> `turns.id`, Ix |
| `source_conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id`, Ix |
| `version` | INTEGER | no | 1 | — |
| `status` | VARCHAR(20) | no | "active" | Ix |
| `scope` | VARCHAR(12) | no | "global" (sd "global") | `global` or `conversation` |
| `created_at` | VARCHAR(40) | no | `now` | — |
| `updated_at` | VARCHAR(40) | no | `now` | — |
| `supersedes_id` | VARCHAR(36) | yes | — | FK -> `memories.id`, Ix |
| `request_key` | VARCHAR(100) | yes | — | U with `owner_id` |

Constraints/indexes: `U(owner_id, request_key)` (unnamed; migration names it
`uq_memory_owner_request`); `Ix(owner_id, subject, status)` named
`ix_memories_owner_subject_status`; `Ix(owner_id, status, updated_at, id)` named
`ix_memories_owner_status_updated`; `ix_memories_owner_id`;
`ix_memories_source_turn_id`; `ix_memories_source_conversation_id`;
`ix_memories_status`; `ix_memories_supersedes_id`.

### `memory_terms` (`MemoryTerm`)

Writer: `services/memory_terms.py`; the `0020_memory_terms.py` migration
backfills. Reader: `services/memory_terms.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `memory_id` | VARCHAR(36) | no | — | PK, FK -> `memories.id` |
| `term` | VARCHAR(64) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id` |

Index: `ix_memory_terms_owner_term` on `(owner_id, term)`.

### `memory_write_requests` (`MemoryWriteRequest`)

Writers: `services/memory.py`, `memory_capture.py`, `temporary_memory.py`.
Readers: `memory_visibility.py`, `conversation_delete.py`,
`temporary_memory.py`, `memory.py`, `memory_capture.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id` |
| `request_key` | VARCHAR(100) | no | — | U with `owner_id` |
| `fingerprint` | VARCHAR(64) | no | — | — |
| `scope` | VARCHAR(12) | no | "global" (sd "global") | Added by `0021_memory_write_scope.py` |
| `state` | VARCHAR(20) | no | — | Durable claim state |
| `embedding` | JSON | yes | — | — |
| `result` | JSON | yes | — | — |
| `error_code` | VARCHAR(80) | yes | — | — |
| `error_status` | INTEGER | yes | — | — |
| `created_at` | VARCHAR(40) | no | `now` | — |
| `updated_at` | VARCHAR(40) | no | `now` | — |

Constraints/indexes: `uq_memory_write_owner_request`
`(owner_id, request_key)`; `ix_memory_write_requests_owner_id`.

### `memory_capture_decisions` (`MemoryCaptureDecision`)

Writer: `services/memory_capture.py`. Readers: `memory_visibility.py`,
`conversation_delete.py`, `memory_capture.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `confirmation_id` | VARCHAR(36) | no | — | PK |
| `revision` | INTEGER | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id`, Ix |
| `token_hash` | VARCHAR(64) | no | — | — |
| `decision` | VARCHAR(16) | no | — | — |
| `outcome` | VARCHAR(32) | no | — | — |
| `target_id` | VARCHAR(36) | yes | — | — |
| `target_version` | INTEGER | yes | — | — |
| `result` | JSON | yes | — | — |
| `lease_id` | VARCHAR(36) | yes | — | Ix |
| `lease_expires_at` | VARCHAR(40) | yes | — | — |
| `created_at` | VARCHAR(40) | no | — | — |
| `expires_at` | VARCHAR(40) | no | — | — |

Indexes: `ix_memory_capture_decisions_owner_id`,
`ix_memory_capture_decisions_conversation_id`,
`ix_memory_capture_decisions_lease_id`.

## Context tables

### `context_revisions` (`ContextRevision`)

Writers and readers: `services/context_operations.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id`, Ix |
| `revision` | INTEGER | no | — | U with `conversation_id` |
| `created_by` | VARCHAR(64) | no | — | FK -> `identities.id` |
| `created_at` | VARCHAR(40) | no | `now` | — |

Constraints/indexes: `U(conversation_id, revision)` (unnamed);
`ix_context_revisions_conversation_id`.

### `context_operations` (`ContextOperation`)

Writers: `services/context_operations.py`, `memory_auto.py`, `actions.py`,
`voice_exclusions.py`. Readers: `memory_visibility.py`,
`conversation_delete.py`, `memory_auto.py`, `context_operations.py`,
`voice_exclusions.py`, `actions.py`, `domain/memory_changes.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id`, Ix |
| `command_type` | VARCHAR(40) | no | — | — |
| `payload` | JSON | no | `dict` | — |
| `revision_before` | INTEGER | yes | — | — |
| `revision_after` | INTEGER | yes | — | — |
| `idempotency_key` | VARCHAR(100) | no | — | U |
| `outcome` | VARCHAR(20) | no | "pending" | — |
| `lease_id` | VARCHAR(36) | yes | — | Ix |
| `lease_expires_at` | VARCHAR(40) | yes | — | — |
| `created_at` | VARCHAR(40) | no | `now` | — |

Constraints/indexes: `U(idempotency_key)`; `ix_context_operations_owner_id`;
`ix_context_operations_conversation_id`; `ix_context_operations_lease_id`.

### `context_exclusions` (`ContextExclusion`)

Writer: `services/context_operations.py`. Readers:
`conversation_delete.py`, `context_operations.py`, `voice_exclusions.py`,
`memory_eligibility.py`, `context_blocks.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `conversation_id` | VARCHAR(36) | no | — | FK -> `conversations.id`, Ix |
| `memory_id` | VARCHAR(36) | no | — | FK -> `memories.id`, Ix |
| `operation_id` | VARCHAR(36) | no | — | FK -> `context_operations.id`, Ix |
| `scope` | VARCHAR(20) | no | "conversation" | — |
| `active` | BOOLEAN | no | true | Ix |
| `created_at` | VARCHAR(40) | no | `now` | — |

Indexes: `ix_context_exclusions_owner_id`,
`ix_context_exclusions_conversation_id`, `ix_context_exclusions_memory_id`,
`ix_context_exclusions_operation_id`, `ix_context_exclusions_active`.

### `context_snapshots` (`ContextSnapshot`)

No production writer in `apps/api/app`; tests insert rows directly.
`services/conversation_delete.py` deletes by turn id.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `turn_id` | VARCHAR(36) | no | — | FK -> `turns.id`, U, unique Ix |
| `revision` | INTEGER | no | — | — |
| `canonical_messages` | JSON | no | — | — |
| `manifest` | JSON | no | — | — |
| `pipeline_config` | JSON | no | — | — |
| `created_at` | VARCHAR(40) | no | `now` | — |

Index: unique `ix_context_snapshots_turn_id`.

## Tool, budget and Wordle tables

### `development_budgets` (`DevelopmentBudget`)

Writers and readers: `services/budget.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `day` | VARCHAR(10) | no | — | PK |
| `provider` | VARCHAR(20) | no | — | PK |
| `reserved_units` | INTEGER | no | 0 | — |

### `wordle_puzzles` (`WordlePuzzle`)

Writers and readers: `services/wordle.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `puzzle_date` | VARCHAR(10) | no | — | PK |
| `answer` | VARCHAR(5) | yes | — | NULL while the row is a fetch claim |
| `source` | VARCHAR(200) | no | — | — |
| `fetched_at` | VARCHAR(40) | yes | — | — |
| `payload_hash` | VARCHAR(64) | yes | — | — |
| `claim_id` | VARCHAR(36) | yes | — | — |
| `claim_expires_at` | VARCHAR(40) | yes | — | — |
| `retry_after` | VARCHAR(40) | yes | — | — |
| `last_failure` | VARCHAR(80) | yes | — | — |
| `last_attempt_at` | VARCHAR(40) | yes | — | — |

### `wordle_games` (`WordleGame`)

Writers and readers: `services/wordle.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`; no single-column index |
| `puzzle_date` | VARCHAR(10) | no | — | U with `owner_id` |
| `status` | VARCHAR(20) | no | "in_progress" | — |
| `created_at` | VARCHAR(40) | no | `now` | — |
| `updated_at` | VARCHAR(40) | no | `now` | — |

Constraints/indexes: `uq_wordle_games_owner_date` `(owner_id, puzzle_date)`;
`ix_wordle_games_owner_status` `(owner_id, status)`;
`ix_wordle_games_puzzle_date` `(puzzle_date)`.

### `wordle_guesses` (`WordleGuess`)

Writers and readers: `services/wordle.py`.

| Column | Type | Null | Default | Key / notes |
|---|---|---|---|---|
| `id` | VARCHAR(36) | no | — | PK |
| `game_id` | VARCHAR(36) | no | — | FK -> `wordle_games.id`, Ix |
| `owner_id` | VARCHAR(64) | no | — | FK -> `identities.id`, Ix |
| `attempt` | INTEGER | no | — | U with `game_id` |
| `word` | VARCHAR(5) | no | — | — |
| `marks` | JSON | no | — | — |
| `request_id` | VARCHAR(100) | no | — | U with `owner_id` |
| `created_at` | VARCHAR(40) | no | `now` | — |

Constraints/indexes: `uq_wordle_guesses_game_attempt` `(game_id, attempt)`;
`uq_wordle_guesses_owner_request` `(owner_id, request_id)` (idempotency is per
owner by design); `ix_wordle_guesses_game_id`; `ix_wordle_guesses_owner_id`.

## Cross-table notes

- `services/conversation_delete.py` orders the deletes because no foreign key
  has an `ondelete` rule: it refuses a live call, tombstones
  conversation-scoped memories and scrubs their copies, blanks `turns.text` and
  nulls `turns.snapshot`, deletes `context_snapshots` and `context_exclusions`,
  nulls `tool_calls.result`, scrubs `context_operations.payload`, deletes
  `memory_write_requests` and `memory_capture_decisions`, then sets the
  conversation tombstone (`title`, `deleted_at`, `revision + 1`).
- `migrations/env.py` uses `Base.metadata` as the target, so
  `tests/test_migrations.py::test_initial_migration_matches_models` runs
  `alembic check` against a database at head. See
  [migrations.md](migrations.md).
