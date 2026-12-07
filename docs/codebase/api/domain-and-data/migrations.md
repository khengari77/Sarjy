# Migrations

The schema chain is `migrations/versions/`, driven by
[`migrations/env.py`](../../../../migrations/env.py). Revision identifiers are
plain strings (`"0001"`, `"0005_day2_context"`, …), not hashes. Every version
file defines `upgrade()` and `downgrade()`; `0020_memory_terms.py` also defines
`_backfill()`.

## env.py behaviour

`run(connection)` configures Alembic with `Base.metadata` and runs the migrations
inside one `context.begin_transaction()`. `migrate()` builds an async engine
from `Settings().database_url`, runs `run` through `connection.run_sync`, and
disposes the engine in `finally`, including on failure, so in-process callers
(the migration tests) do not keep a pool alive. Offline mode configures with
`literal_binds=True` and runs the same migrations without a connection; online
mode calls `asyncio.run(migrate())`.

Because `env.py` reads the URL through `Settings()`, the environment variable
`DATABASE_URL` takes precedence over `.env`. That is how
`tests/alembic_runner.py` points the chain at a temporary SQLite file.

## The twenty-four revisions

| File | Revision | Down revision | What it changes | Tables, columns, indexes touched | Downgrade |
|---|---|---|---|---|---|
| `migrations/versions/0001_initial.py` | `0001` | `None` | Initial identity, conversation and session schema | Creates `identities`, `conversations`, `turns`, `voice_sessions`, `tool_calls`, `session_gate`; indexes `ix_conversations_owner_id`, `ix_turns_conversation_id`, `ix_voice_sessions_conversation_id`, `ix_voice_sessions_owner_id`, `ix_tool_calls_turn_id`; unique `(conversation_id, request_id)` and unique `request_id`; seeds `session_gate (1, 1)` | Drops the six tables children-first: `tool_calls`, `session_gate`, `voice_sessions`, `turns`, `conversations`, `identities` |
| `migrations/versions/0002_development_budgets.py` | `0002` | `0001` | Durable daily budget ledger | Creates `development_budgets` with PK `(day, provider)` | Drops `development_budgets` |
| `migrations/versions/0003_private_backend.py` | `0003` | `0002` | Closes backend tables to the Supabase Data API | PostgreSQL only: enables row-level security on the seven base tables and `alembic_version`; revokes all privileges from `anon` and `authenticated` when those roles exist | `pass`: the access restriction is preserved on purpose, because restoring public grants is never automatic |
| `migrations/versions/0004_voice_cleanup.py` | `0004_voice_cleanup` | `0003` | Tracks confirmed room cleanup | Adds `voice_sessions.room_cleanup_completed_at` (nullable) | Drops the column |
| `migrations/versions/0005_day2_context_schema.py` | `0005_day2_context` | `0004_voice_cleanup` | Adds context, memory, settings and metrics tables | PostgreSQL: `CREATE EXTENSION IF NOT EXISTS vector`; creates `memories`, `context_revisions`, `context_operations`, `context_exclusions`, `context_snapshots`, `turn_metrics`, `user_settings`, `setting_revisions`; indexes `ix_memories_owner_id`, `ix_memories_source_turn_id`, `ix_memories_source_conversation_id`, `ix_memories_status`, `ix_context_revisions_conversation_id`, `ix_context_operations_owner_id`, `ix_context_operations_conversation_id`, `ix_context_exclusions_{owner_id,conversation_id,memory_id,operation_id,active}`, unique `ix_context_snapshots_turn_id`, unique `ix_turn_metrics_turn_id`, `ix_setting_revisions_owner_id`; unique `(conversation_id, revision)`, unique `idempotency_key`, unique `(owner_id, revision)`; RLS and revokes on all eight | Drops the eight tables in reverse order |
| `migrations/versions/0006_memory_versioning.py` | `0006_memory_versioning` | `0005_day2_context` | Memory correction lineage and owner-scoped request identity | Batch-adds `memories.supersedes_id`, `memories.request_key`; FK `fk_memory_supersedes` to `memories.id`; unique `uq_memory_owner_request` `(owner_id, request_key)` | Drops the unique constraint, foreign key and both columns |
| `migrations/versions/0007_memory_write_requests.py` | `0007_memory_write_requests` | `0006_memory_versioning` | Durable write claims before paid inference | Creates `memory_write_requests`; unique `uq_memory_write_owner_request` `(owner_id, request_key)`; index on `owner_id`; RLS and revokes | Drops `memory_write_requests` |
| `migrations/versions/0008_tool_operation_state.py` | `0008_tool_operation_state` | `0007_memory_write_requests` | Durable tool-operation state | Batch-adds `tool_calls.state` (NOT NULL, server default `completed`), `error_code`, `arguments_hash`; alters `result` nullable; index `ix_tool_calls_state`; backfills `state` to `completed` | Drops the index and the three columns, then makes `result` NOT NULL again (fails if a null remains) |
| `migrations/versions/0009_dispatcher_leases.py` | `0009_dispatcher_leases` | `0008_tool_operation_state` | Fenced dispatcher leases | Batch-adds `context_operations.lease_id`, `lease_expires_at`; index `ix_context_operations_lease_id` | Drops the index and both columns |
| `migrations/versions/0010_context_retrieval_indexes.py` | `0010_context_retrieval_indexes` | `0009_dispatcher_leases` | Indexes for bounded context retrieval, no data rewrite | Creates `ix_turns_conversation_status_created`, `ix_memories_owner_status_updated`, `ix_memories_supersedes_id`, `ix_tool_calls_turn_state` | Drops the four indexes in reverse order |
| `migrations/versions/0011_wordle.py` | `0011_wordle` | `0010_context_retrieval_indexes` | Daily Wordle storage | Creates `wordle_puzzles` (PK `puzzle_date`, nullable answer and claim columns), `wordle_games`, `wordle_guesses`; unique `uq_wordle_games_owner_date`, `ix_wordle_games_owner_status`, `ix_wordle_games_puzzle_date`, unique `uq_wordle_guesses_game_attempt`, unique `uq_wordle_guesses_owner_request`, `ix_wordle_guesses_game_id`, `ix_wordle_guesses_owner_id`; RLS and revokes | Drops `wordle_guesses`, `wordle_games`, `wordle_puzzles` |
| `migrations/versions/0012_memory_subject.py` | `0012_memory_subject` | `0011_wordle` | Memory subjects and capture decisions, no memory rewrite | Batch-adds `memories.subject`; index `ix_memories_owner_subject_status`; creates `memory_capture_decisions` with PK `(confirmation_id, revision)` and indexes on `owner_id`, `conversation_id`, `lease_id`; RLS and revokes | PostgreSQL: `DROP POLICY IF EXISTS memory_capture_decisions_private`; drops the three indexes, the table, then the index and `subject` column on `memories` |
| `migrations/versions/0013_setting_write_requests.py` | `0013_setting_write_requests` | `0012_memory_subject` | Owner-scoped settings idempotency | Creates `setting_write_requests`; unique `uq_setting_write_owner_request` `(owner_id, request_key)`; index on `owner_id`; RLS and revokes | Drops the table |
| `migrations/versions/0014_reviewer_access.py` | `0014_reviewer_access` | `0013_setting_write_requests` | Reviewer invitations, admission counters and identity linkage (all dropped again by `0024`) | Creates `reviewer_invitations`, `reviewer_attempt_windows`, `reviewer_source_attempt_windows` (PK `(source, minute)`), `reviewer_creation_windows` (PK `(invitation_id, hour)`, FK to invitations); batch-adds `identities.invitation_id`, FK `fk_identities_invitation_id`, index `ix_identities_invitation_id`; RLS and revokes | Drops the index, FK and column on `identities`, then the four tables in reverse order |
| `migrations/versions/0015_intro_seen.py` | `0015_intro_seen` | `0014_reviewer_access` | First-call introduction marker | Batch-adds `user_settings.intro_seen_at` (nullable) | Drops the column |
| `migrations/versions/0016_accounts.py` | `0016_accounts` | `0015_intro_seen` | Accounts, sessions and attempt counters | Creates `accounts` (unique `auth_user_id`, unique FK `identity_id`), `account_sessions` (PK `token_hash`, FK to accounts, index), `account_attempt_windows` (PK `(key, window)`, index on `window`); RLS and revokes | Drops `account_attempt_windows`, `account_sessions`, `accounts` |
| `migrations/versions/0017_memory_mode.py` | `0017_memory_mode` | `0016_accounts` | Per-identity memory mode | Batch-adds `user_settings.memory_mode` (NOT NULL, server default `auto`) | Drops the column |
| `migrations/versions/0018_conversation_delete_scope.py` | `0018_conversation_delete_scope` | `0017_memory_mode` | Conversation tombstone and per-memory scope | Batch-adds `conversations.deleted_at` (nullable) and `memories.scope` (NOT NULL, server default `global`) | Drops `memories.scope`, then `conversations.deleted_at` |
| `migrations/versions/0019_conversation_memory_mode.py` | `0019_conversation_memory_mode` | `0018_conversation_delete_scope` | Per-chat memory override | Batch-adds `conversations.memory_mode` (nullable) | Drops the column |
| `migrations/versions/0020_memory_terms.py` | `0020_memory_terms` | `0019_conversation_memory_mode` | Lexical memory index and Python backfill | Creates `memory_terms` (PK `(memory_id, term)`, FKs to `memories` and `identities`); index `ix_memory_terms_owner_term`; RLS and revokes; `_backfill()` | Drops the index and `memory_terms`; memory rows are untouched |
| `migrations/versions/0021_memory_write_scope.py` | `0021_memory_write_scope` | `0020_memory_terms` | Records scope on a durable write claim | Batch-adds `memory_write_requests.scope` (NOT NULL, server default `global`) | Drops the column |
| `migrations/versions/0022_usage_windows.py` | `0022_usage_windows` | `0021_memory_write_scope` | Per-user usage windows | Creates `usage_windows` (PK `owner_id`, BIGINT `window_started_at`, BIGINT `tokens_used` server default `0`) | Drops `usage_windows` |
| `migrations/versions/0023_onboarding.py` | `0023_onboarding` | `0022_usage_windows` | First-run onboarding checklist | Adds nullable `user_settings.onboarding_steps` (JSON), `onboarding_done_at` and `onboarding_skipped_at` (VARCHAR(40)) | Drops the three columns |
| `migrations/versions/0024_drop_reviewer_access.py` | `0024_drop_reviewer_access` | `0023_onboarding` | Removes reviewer invitations (replaced by accounts and OAuth) | Batch-drops `ix_identities_invitation_id`, the `fk_identities_invitation_id` foreign key and `identities.invitation_id`, then drops `reviewer_creation_windows`, `reviewer_source_attempt_windows`, `reviewer_attempt_windows` and `reviewer_invitations`; the rows are not kept | Recreates the four empty tables and the nullable column, FK and index, with RLS on PostgreSQL; it cannot restore the rows |
| `migrations/versions/0025_usage_windows_rls.py` | `0025_usage_windows_rls` | `0024_drop_reviewer_access` | Closes `usage_windows` to the Supabase Data API (0022 left it open to the anon key) | On PostgreSQL: enables RLS on `usage_windows`, revokes all from `anon` and `authenticated`, and revokes the default table privileges those roles would get on future tables in `public` | None: re-opening the table is never a safe rollback |
| `migrations/versions/0026_capture_confirmation_width.py` | `0026_capture_confirmation_width` | `0025_usage_windows_rls` | Widens `memory_capture_decisions.confirmation_id` from 36 to 100 characters: PostgreSQL rejected the observer's 43-character `memobs:` key, so no observer save completed from 30 Nov to 2 Dec | `batch_alter_table` alters the column type to `String(100)` | None: narrowing would fail on a stored observer key |
| `migrations/versions/0027_user_tone.py` | `0027_user_tone` | `0026_capture_confirmation_width` | The user's wheel-of-emotions tone | Batch-adds nullable `user_settings.tone` (VARCHAR(20)); no backfill (null is Sarjy's own character) | Drops the column |
| `migrations/versions/0028_lessons.py` | `0028_lessons` | `0027_user_tone` | Teach-me lessons | Creates `lessons`, RLS on ([lessons.md](../platform/lessons.md)) | Drops the table |
| `migrations/versions/0029_wordle_rounds.py` | `0029_wordle_rounds` | `0028_lessons` | Random Wordle rounds | Batch-adds `wordle_games.kind` (server default `daily`) and `answer`; replaces `uq_wordle_games_owner_date` with the partial unique indexes `uq_wordle_games_owner_daily` and `uq_wordle_games_owner_open_round` ([wordle-rounds.md](../platform/wordle-rounds.md)) | Deletes rounds and their guesses, drops the indexes, restores the constraint and drops the columns |
| `migrations/versions/0030_lesson_points.py` | `0030_lesson_points` | `0029_wordle_rounds` | Teach-me review | Creates `lesson_points` (unique `(lesson_id, step_index)`, index `ix_lesson_points_owner_due`), RLS on and Data API roles revoked on PostgreSQL ([lessons.md](../platform/lessons.md)) | Drops the index and the table |

## Tricky details

- **Dialect gates.** `0003`, `0005`, `0007`, `0011`, `0012`, `0013`, `0014`,
  `0016`, `0020`, `0024` (its downgrade) and `0025` gate RLS and `REVOKE` statements on
  `op.get_bind().dialect.name == "postgresql"`; the role checks are wrapped in a
  `DO $$ … END $$` block so ordinary PostgreSQL without the Supabase `anon` and
  `authenticated` roles still migrates.
- **SQLite compatibility.** `0006`, `0008`, `0009`, `0012`, `0014`, `0015`,
  `0017`, `0018`, `0019`, `0021` and `0024` use `op.batch_alter_table`, which is what
  lets the SQLite tests add columns, foreign keys and constraints.
- **The 0020 backfill.** `_backfill()` returns immediately in offline mode; the
  comment says the operator runs the same tokenizer after applying the DDL.
  Online, it reads `memories` in pages of `BACKFILL_BATCH = 500` ordered by id,
  re-checks each page inside the transaction (`status != 'deleted'`), and calls
  the write path's tokenizer `app.services.memory_terms.terms_of` rather than
  SQL `lower()`. Rows with `active`, `hidden` or `superseded` status are indexed;
  `deleted` rows are skipped.
- **0012's downgrade policy.** `0012_memory_subject.py` drops
  `memory_capture_decisions_private` on downgrade even though its upgrade never
  creates that policy; `DROP POLICY IF EXISTS` makes the statement a no-op.
- **Downgrades reverse structure only.** Dropping a table or column loses its
  data. `0008`'s downgrade also re-imposes `NOT NULL` on `tool_calls.result`,
  which fails if a null value remains. No downgrade restores public grants.

## How tests exercise the chain

[`tests/alembic_runner.py`](../../../../tests/alembic_runner.py) runs Alembic
in-process: `_config` sets `script_location` and `prepend_sys_path` from the
repository root, `_database_url` swaps `DATABASE_URL` for the duration of a
command, `_execute` calls the requested `alembic.command` function, and
`run_alembic` moves the work to a worker thread when an event loop is already
running (because `env.py` calls `asyncio.run`) and enforces a 120-second bound.

`tests/test_migrations.py` covers:

- `test_initial_migration_matches_models` — upgrade to head, then `alembic check`
  against `Base.metadata`.
- `test_reviewer_drop_keeps_identities_and_has_one_head` — exactly one head, an
  upgrade from `0023_onboarding` to head that drops the four reviewer tables and
  `identities.invitation_id` but keeps the identity row, then a downgrade that
  recreates the tables empty.
- `test_day2_migration_is_additive_on_existing_sqlite_database` and
  `test_day2_migration_uses_pgvector_1536_and_preserves_seed` — the second needs
  `TEST_POSTGRES_URL` and asserts `vector(1536)`, the extension, RLS and revoked
  privileges.
- `test_retrieval_indexes_upgrade_and_downgrade_on_sqlite` and the PostgreSQL
  variant — the four `0010` indexes appear, disappear and reappear without
  dropping data tables.
- `test_cleanup_migration_preserves_existing_sessions_and_ledger` and
  `test_day2_upgrade_from_cleanup_head_keeps_confirmation` — `0004` and `0005`
  preserve existing sessions, budgets and the cleanup timestamp.
- `test_accounts_migration_is_additive_and_reversible`,
  `test_conversation_delete_scope_migration_is_additive_and_reversible`,
  `test_conversation_memory_mode_migration_is_additive_and_reversible`,
  `test_memory_mode_migration_is_additive_and_reversible` and
  `test_memory_write_scope_migration_defaults_existing_rows_and_drops` — each
  column addition preserves existing rows, backfills the documented default and
  reverses cleanly.
- `test_memory_terms_migration_creates_backfills_and_drops` — the `0020`
  backfill indexes `active`, `hidden` and `superseded` rows and skips `deleted`
  rows, and the downgrade leaves `memories` content intact.

[`tests/test_wordle_migrations.py`](../../../../tests/test_wordle_migrations.py)
pins the Wordle tables, columns and indexes, upgrades and downgrades across
`0010_context_retrieval_indexes` and head, preserves unrelated data, and checks
the two uniqueness rules: one game per owner and puzzle date, one attempt per
game, and per-owner request-id idempotency.

## Schema-evolution timeline

1. `0001`–`0003`: identity, conversation, turn, voice-session, tool-call, gate
   and budget tables, then PostgreSQL access hardening.
2. `0004`–`0005`: room-cleanup tracking and the context, memory, settings and
   metrics schema, with pgvector.
3. `0006`–`0010`: memory lineage, write claims, tool-operation state,
   dispatcher leases and the retrieval indexes.
4. `0011`–`0015`: Wordle storage, memory subjects and capture decisions,
   settings idempotency, reviewer access and the intro marker.
5. `0016`–`0021`: accounts and sessions, memory mode, conversation tombstones,
   per-chat memory mode, the lexical memory index and the memory-write scope.
6. `0022`–`0024`: usage windows, the onboarding checklist and the removal of
   reviewer invitations.

For the current schema, see [data-model.md](data-model.md) and
[data-model-tables.md](data-model-tables.md).
