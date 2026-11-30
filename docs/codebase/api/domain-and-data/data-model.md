# Data model

The durable layer is one SQLAlchemy 2.0 declarative module,
[`apps/api/app/infrastructure/database.py`](../../../../apps/api/app/infrastructure/database.py).
Every table is a class with `__tablename__`; there are no ORM relationships,
lazy loads or cascade rules. Foreign keys declare no `ondelete`, so deletion
order is the service's job.

This area owns the authoritative column inventory derived from
`apps/api/app/infrastructure/database.py` and `migrations/versions/`, set out in
[data-model-tables.md](data-model-tables.md); [../platform/database-schema.md](../platform/database-schema.md)
is a second view of the same models.

## Relationships

Every edge below is a foreign key on the child table. `||--o{` means one parent
to zero or more children; `|o--o{` marks a nullable foreign key, so the child
may have no parent; `||--o|` marks a child column that is unique or a primary
key and therefore one-to-one.

```mermaid
erDiagram
    reviewer_invitations |o--o{ identities : "identities.invitation_id"
    reviewer_invitations ||--o{ reviewer_creation_windows : "reviewer_creation_windows.invitation_id"
    identities ||--o| accounts : "accounts.identity_id (unique)"
    identities ||--o{ conversations : "conversations.owner_id"
    identities ||--o{ voice_sessions : "voice_sessions.owner_id"
    identities ||--o{ memories : "memories.owner_id"
    identities ||--o{ memory_terms : "memory_terms.owner_id"
    identities ||--o{ memory_write_requests : "memory_write_requests.owner_id"
    identities ||--o{ memory_capture_decisions : "memory_capture_decisions.owner_id"
    identities ||--o{ context_revisions : "context_revisions.created_by"
    identities ||--o{ context_operations : "context_operations.owner_id"
    identities ||--o{ context_exclusions : "context_exclusions.owner_id"
    identities ||--o| user_settings : "user_settings.owner_id (PK)"
    identities ||--o{ setting_revisions : "setting_revisions.owner_id"
    identities ||--o{ setting_write_requests : "setting_write_requests.owner_id"
    identities ||--o{ wordle_games : "wordle_games.owner_id"
    identities ||--o{ wordle_guesses : "wordle_guesses.owner_id"
    accounts ||--o{ account_sessions : "account_sessions.account_id"
    conversations ||--o{ turns : "turns.conversation_id"
    conversations ||--o{ voice_sessions : "voice_sessions.conversation_id"
    conversations ||--o{ memories : "memories.source_conversation_id"
    conversations ||--o{ memory_write_requests : "memory_write_requests.conversation_id"
    conversations ||--o{ memory_capture_decisions : "memory_capture_decisions.conversation_id"
    conversations ||--o{ context_revisions : "context_revisions.conversation_id"
    conversations ||--o{ context_operations : "context_operations.conversation_id"
    conversations ||--o{ context_exclusions : "context_exclusions.conversation_id"
    turns ||--o{ tool_calls : "tool_calls.turn_id"
    turns |o--o{ memories : "memories.source_turn_id (nullable)"
    turns ||--o| context_snapshots : "context_snapshots.turn_id (unique)"
    turns ||--o| turn_metrics : "turn_metrics.turn_id (unique)"
    memories |o--o{ memories : "memories.supersedes_id (nullable, self)"
    memories ||--o{ memory_terms : "memory_terms.memory_id"
    memories ||--o{ context_exclusions : "context_exclusions.memory_id"
    context_operations ||--o{ context_exclusions : "context_exclusions.operation_id"
    wordle_games ||--o{ wordle_guesses : "wordle_guesses.game_id"
```

`reviewer_attempt_windows`, `reviewer_source_attempt_windows`,
`account_attempt_windows`, `session_gate`, `development_budgets` and
`wordle_puzzles` have no foreign key and therefore no edge.

## Helpers and shared types

| Symbol | What it does | Invariants |
|---|---|---|
| `Base` | Plain `DeclarativeBase` | No naming convention, so unnamed constraints get backend-generated names |
| `now` | Python-side timestamp default | Returns `datetime.now(UTC).isoformat()`; every timestamp column is `String(40)` holding an ISO-8601 string, not a SQL timestamp |
| `EMBEDDING_DIMENSIONS` | Embedding width | 1536; matches `contracts.EMBEDDING_DIMENSIONS` |
| `EMBEDDING_TYPE` | Embedding column type | `Vector(1536)` on PostgreSQL and `JSON()` on SQLite |

Defaults are Python-side (`default=`) except `tool_calls.state`,
`memories.scope`, `memory_write_requests.scope` and `user_settings.memory_mode`,
which also carry the same `server_default`. `memories.embedding` is
`deferred=True`, so ordinary reads do not load the ~1,500 numbers; semantic
search must undefer it.

## Model index

| Class | Table | Role |
|---|---|---|
| `MemoryCaptureDecision` | `memory_capture_decisions` | Consent and clarification state per proposal revision |
| `ReviewerInvitation` | `reviewer_invitations` | Reviewer credential and its creation limits |
| `ReviewerAttemptWindow` | `reviewer_attempt_windows` | Global admission attempts per UTC minute |
| `ReviewerSourceAttemptWindow` | `reviewer_source_attempt_windows` | Admission attempts per source and UTC minute |
| `ReviewerCreationWindow` | `reviewer_creation_windows` | Identity creations per invitation and UTC hour |
| `Identity` | `identities` | One browser/worker identity |
| `Account` | `accounts` | Provider user id mapped to exactly one identity |
| `AccountSession` | `account_sessions` | Revocable account session tokens |
| `AccountAttemptWindow` | `account_attempt_windows` | Attempts per keyed digest and window |
| `Conversation` | `conversations` | One chat, with tombstone and per-chat memory override |
| `Turn` | `turns` | One user or assistant turn and its optional snapshot |
| `VoiceSession` | `voice_sessions` | One call's room, pipeline and admission state |
| `SessionGate` | `session_gate` | One-row serialization lock |
| `ToolCall` | `tool_calls` | One durable tool-operation claim and result |
| `DevelopmentBudget` | `development_budgets` | Daily provider reservation ledger |
| `Memory` | `memories` | A global or conversation-scoped fact |
| `MemoryTerm` | `memory_terms` | Derived lexical index |
| `MemoryWriteRequest` | `memory_write_requests` | Durable memory-write claim before paid work |
| `ContextRevision` | `context_revisions` | Monotonic context revision per conversation |
| `ContextOperation` | `context_operations` | Idempotent, leased context command |
| `ContextExclusion` | `context_exclusions` | One memory excluded from one conversation |
| `ContextSnapshot` | `context_snapshots` | Canonical messages and manifest for a turn |
| `TurnMetric` | `turn_metrics` | Per-turn latency and usage measurements |
| `UserSetting` | `user_settings` | One row of presentation and memory preferences per owner |
| `WordlePuzzle` | `wordle_puzzles` | One answer per calendar date, with fetch claim columns |
| `WordleGame` | `wordle_games` | One game per owner and puzzle date |
| `WordleGuess` | `wordle_guesses` | One scored attempt |
| `SettingRevision` | `setting_revisions` | Append-only settings history |
| `SettingWriteRequest` | `setting_write_requests` | Owner-scoped settings replay record |

`ContextSnapshot` has no production writer in `apps/api/app`: only tests insert
rows, while `services/conversation_delete.py` deletes them. `SessionGate` is
seeded by migration `0001_initial.py` and re-created on the SQLite bootstrap in
`main.py`; writers take its row lock with `UPDATE session_gate SET marker = 1`.

## Gotchas

- **Constraint names.** The metadata has no naming convention, so many unique
  constraints are unnamed: `turns(conversation_id, request_id)`,
  `context_revisions(conversation_id, revision)`,
  `memories(owner_id, request_key)`,
  `setting_revisions(owner_id, revision)` and the unique columns on
  `accounts`/`identities`. The migrations name some of them
  (`uq_memory_owner_request`, `uq_setting_write_owner_request`,
  `uq_wordle_guesses_*`) and leave others to the backend. `alembic check`
  passes on SQLite, but a PostgreSQL constraint-name comparison would see the
  difference.
- **Unique indexes versus constraints.** `context_snapshots.turn_id` and
  `turn_metrics.turn_id` are unique indexes in both the models and the
  migrations (`ix_context_snapshots_turn_id`, `ix_turn_metrics_turn_id`), not
  named unique constraints.
- **Unindexed foreign key.** `wordle_games.owner_id` is a foreign key with no
  single-column index; lookups use `ix_wordle_games_owner_status` and the
  unique `(owner_id, puzzle_date)` constraint.
- **Soft defaults.** `reviewer_invitations.max_calls` has a Python-side default
  of 24 only; a raw SQL insert must supply it even though admission does not
  enforce the cap. `reviewer_invitations.expires_at` is `NOT NULL` as a second
  line of defence after the service check.
- **JSON columns.** `turns.snapshot`, `memories.embedding`,
  `memory_write_requests.embedding`, `context_snapshots.*` and
  `wordle_guesses.marks` use the dialect-neutral `JSON` type; only
  `memories.embedding` has the pgvector variant.
- **Migration-only policy drop.** `0012_memory_subject.py` drops a PostgreSQL
  policy named `memory_capture_decisions_private` on downgrade even though no
  migration creates it; the `DROP POLICY IF EXISTS` is a no-op.
- **No cascades.** Because no foreign key declares `ondelete`,
  `services/conversation_delete.py` performs deletion in one transaction in the
  order the schema requires. See [migrations.md](migrations.md) for the
  migration sequence and [data-model-tables.md](data-model-tables.md) for the
  full column inventory.
