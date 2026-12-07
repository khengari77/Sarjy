# Direct writes and embeddings

`services/memory.py` is the lowest layer of the memory subsystem: owner-scoped
atomic writes with a durable, reserve-before-paid-inference claim, the OpenAI
embedder, the list projection and semantic search. The consent shell
([capture-consent-and-ledger.md](capture-consent-and-ledger.md)), the temporary
writer ([scope-visibility-and-erasure.md](scope-visibility-and-erasure.md#temporary-facts))
and the authenticated routes all call `MemoryService`; nothing in this module
reads, flushes, commits or rolls back the caller's session.

> `apps/api/app/services/memory.py`

## Where it sits

- `memory_capture` writes a consented fact with `create_memory` /
  `correct_memory`; the temporary writer uses both with
  `scope="conversation", embed=False`.
- `routes/memory.py` lists and searches through `MemoryService`, and
  `routes/worker.py` constructs one per request.
- The write path reads `memories`, `memory_write_requests`, `turns`,
  `conversations` and the budget ledger, and writes `memories`,
  `memory_write_requests` and `memory_terms`.

## Constants

| Constant | Value | Line |
|---|---|---|
| `EMBEDDING_TIMEOUT_SECONDS` | `20` | `:33` |
| `CLAIM_TIMEOUT_SECONDS` | `30` | `:34` |
| `SEARCH_CANDIDATE_LIMIT` | `500` (SQLite candidate cap) | `:37` |
| `SQLITE_BUSY` | `5` | `:38` |
| `SQLITE_LOCKED` | `6` | `:39` |

`EMBEDDING_DIMENSIONS = 1536` and
`EMBEDDING_MODEL = "text-embedding-3-small"` come from
`domain/contracts.py:16-17`.

## Embedding helpers

| Symbol | Behaviour |
|---|---|
| `_sqlite_busy` (`:42`) | True when `exc.orig.sqlite_errorcode` is 5 or 6, else when `"database is locked"` appears in the lowercased message. |
| `validate_embedding` (`:49`) | `values → tuple[float, ...]`: float-casts; requires exactly `EMBEDDING_DIMENSIONS` values, all finite and at least one non-zero; else `ValueError("INVALID_EMBEDDING")`. |
| `cosine_distance` (`:56`) | `1 - dot(left, right) / (‖left‖·‖right‖)` with `zip(..., strict=True)`. |
| `Embedder` (`:62`, `Protocol`) | `async embed(db: AsyncSession, text: str) -> tuple[float, ...]`. |
| `EmbeddingFailure` (`:66`) | An `HTTPException` with status 503, `detail={"code": code}` and an `uncertain: bool` attribute (constructor default `False`). |
| `OpenAIEmbedder` (`:72`) | The production embedder; see below. |

### `OpenAIEmbedder`

| Member | Behaviour |
|---|---|
| `__init__` (`:73`) | `__init__(api_key: str, *, transport=None)`; stores both. |
| `require_configuration` (`:76`) | An empty key → 503 `EMBEDDINGS_NOT_CONFIGURED`. |
| `embed` (`:80`) | Ordinary search path: requires configuration, then `guarded_openai_request(db, lambda: self.embed_reserved(text))`, which reserves budget in a separate committed session. |
| `embed_reserved` (`:85`) | Transport for a durable write claim whose allowance is already reserved: requires configuration; 20 s overall timeout; `httpx.AsyncClient(transport=…, timeout=15)`; POSTs `https://api.openai.com/v1/embeddings` with `model=EMBEDDING_MODEL`, `input=text`, `dimensions=EMBEDDING_DIMENSIONS`, `encoding_format="float"`; `raise_for_status`; returns `validate_embedding(response["data"][0]["embedding"])`. Error mapping: `HTTPStatusError` → `EMBEDDINGS_UNAVAILABLE`; `httpx.HTTPError`/`TimeoutError` → `EMBEDDING_DELIVERY_UNKNOWN` with `uncertain=True`; `ValueError`/`KeyError`/`IndexError`/`TypeError`/`OverflowError` → `EMBEDDING_RESPONSE_INVALID`. |

## Result types

| Symbol | Behaviour |
|---|---|
| `MemoryResult` (`:111`, frozen dataclass) | `id`, `owner_id`, `content`, `version`, `source_conversation_id`, `source_turn_id: str \| None`, `status`, `supersedes_id: str \| None`, `distance: float \| None = None`. |
| `memory_result` (`:124`) | `memory_result(row: Memory, distance=None) -> MemoryResult` — the mapping used by every response payload (`asdict(memory_result(...))`). |
| `MemoryListItem` (`:138`, frozen dataclass) | `id`, `content`, `kind`, `version`, `status`, `scope`, `source_conversation_id`, `source_turn_id`, `supersedes_id`, `created_at`, `updated_at`, plus three optional tri-state flags: `excluded_in_conversation` (the compiler's exclusion **lineage**), `candidate_eligible` (active and not excluded), `included_in_conversation` (membership in the compiler's bounded candidate window). `None` means "not evaluated" when no conversation was supplied. The docstring distinguishes candidacy from a promise of final prompt inclusion. |
| `MemoryListPage` (`:167`, frozen dataclass) | `items: tuple[MemoryListItem, ...]`, `total: int`, `next_offset: int \| None`. |

## Write helpers

| Symbol | Behaviour |
|---|---|
| `_fingerprint` (`:174`) | `_fingerprint(conversation_id, source_turn_id, content, previous_id, expected_version, *, scope=SCOPE_GLOBAL, embed=True) -> str`: sha256 of canonical JSON (`sort_keys=True, separators=(",", ":")`) of `{kind: "correct" \| "create", conversation_id, source_turn_id, content, previous_id, expected_version, embedding_model, embedding_dimensions}`. `scope` is added **only** when it is not `global`; `embed: False` is added **only** when not embedding. This keeps the pre-temporary-memory hash for permanent writes, so an idempotent retry across a deploy replays instead of returning 409 (`tests/test_temporary_memory.py::test_default_fingerprint_keeps_the_pre_temporary_hash_and_a_temporary_one_differs`). |
| `_claim_value` (`:203`) | Projects a `MemoryWriteRequest` into a plain dict of `id`, `fingerprint`, `scope`, `state`, `embedding`, `result`, `error_code`, `error_status`, `created_at`. |
| `_require_scope` (`:220`) | Only `global`/`conversation`; else 422 `INVALID_MEMORY_SCOPE`. |
| `_validate_write` (`:225`) | Content must be a string, non-blank and ≤ 4000 characters; key a string of length 1..100; either failure → 422 `INVALID_MEMORY_REQUEST`. `is_referential(content)` → 422 `REFERENTIAL_MEMORY_CONTENT`. A `previous_id` with a non-integer or `< 1` `expected_version` → 422 `INVALID_MEMORY_VERSION`. |
| `_require_source_turn` (`:241`) | When a source turn is given it must exist **and belong to the conversation**, else 404 `SOURCE_TURN_NOT_FOUND`. |

## `MemoryService`

`MemoryService` (`:249`) owns its sessions. `db_or_factory` may be a session (for
backwards compatibility), a session factory, or an engine; writes never touch the
caller's session, so pending business changes survive a memory operation.

| Member | Behaviour |
|---|---|
| `__init__` (`:257`) | Stores `embedder`, `caller` (the session when one was passed), `caller_dialect`, `shared_connection`. An `AsyncSession` is unwrapped to its engine (`bind.engine` when the bind is an `AsyncConnection`); `shared_connection = isinstance(engine.pool, StaticPool)`; `sessions = async_sessionmaker(engine, expire_on_commit=False)`. An `AsyncEngine` becomes a sessionmaker; anything else is treated as a session factory. |
| `_require_isolated_caller` (`:273`) | A caller session on a `StaticPool` (in-memory SQLite) → 503 `MEMORY_SHARED_CONNECTION_UNSUPPORTED`: an independent writer cannot safely share that connection. |
| `get_memory` (`:277`) | Isolated check; own session; `owned_memory` (404 `MEMORY_NOT_FOUND`). |
| `create_memory` (`:282`) | `create_memory(owner_id, conversation_id, source_turn_id, content, idempotency_key, *, scope=SCOPE_GLOBAL, subject=None, embed=True, guard=None)`: isolate check, `_require_scope`, `_write(..., previous_id=None, expected_version=None, ...)`. |
| `correct_memory` (`:311`) | `correct_memory(owner_id, memory_id, expected_version, content, idempotency_key, *, source_turn_id=None, conversation_id=None, scope=None, subject=None, embed=None, guard=None)`: reads the previous row through `get_memory`; `effective_scope = previous.scope if scope is None else scope`; validates it; `effective_embed = (effective_scope != SCOPE_CONVERSATION) if embed is None else embed`; the conversation defaults to `previous.source_conversation_id`; `_write(previous_id=memory_id)`. An explicit permanent save normally promotes the temporary row **in place**; this method is the fallback that creates a new permanent row. |
| `_claim` (`:350`) | The claim transaction; see below. Returns `(claim dict, winner: bool)`. |
| `_replay` (`:430`) | A deterministic replay/refusal of an existing claim; see below. |
| `_mark_error` (`:449`) | Own transaction; conditional update of rows in `{reserved, embedded}` → `state="unknown" if uncertain else "failed"`, with `error_code` and `error_status`. |
| `_finalize` (`:462`) | The committing transaction; see below. |
| `_write` (`:559`) | The public orchestration; see below. |
| `_embed_claim` (`:635`) | Embeds one reserved claim inside a 20 s timeout and flips `reserved → embedded`; see below. |
| `list_memories` (`:663`) | `list_memories(owner_id, *, limit=50, offset=0, conversation_id=None, status=None, scope=None) -> MemoryListPage`; see below. |
| `search_memories` (`:749`) | `search_memories(owner_id, conversation_id, query, limit=5) -> tuple[MemoryResult, ...]`; summarised in [search-and-tools.md](search-and-tools.md#semantic-search-servicesmemorypy). |

### `_claim`

`_claim(owner_id, conversation_id, source_turn_id, key, previous_id, expected_version, fingerprint, *, scope=SCOPE_GLOBAL, embed=True)`
opens its own session and `begin()`, so authorization and source reads share the
reservation's transaction.

1. Look up `MemoryWriteRequest` by `(owner_id, request_key)`. Existing →
   `(_claim_value(row), False)`.
2. `owned_conversation(db, owner, conversation, include_deleted=previous_id is
   not None and scope == SCOPE_GLOBAL)`: a global fact outlives its source chat;
   a temporary fact dies with it.
3. `_require_source_turn`.
4. Legacy lookup: a `Memory` row with the same owner and `request_key` (a
   pre-ledger write). Recompute its fingerprint (`kind` from `supersedes_id`,
   `expected_version = version - 1` when superseding, its scope, `embed = scope
   != conversation`) and compare; a mismatch → 409 `IDEMPOTENCY_CONFLICT`.
5. Insert a `MemoryWriteRequest` with a new uuid, the key, fingerprint, scope,
   and `state = "completed"` if a legacy row exists, else `"embedded"` when
   `embed` is false, else `"reserved"`. `result = asdict(memory_result(legacy))`
   when a legacy row exists. `insert_ignore` on `(owner_id, request_key)`; a
   `rowcount != 1` means another request won: re-read and return
   `(_claim_value(existing), False)`.
6. New claim only: with `previous_id`, load the row and require the same owner,
   `status == "active"` and `version == expected_version`, else 409
   `MEMORY_VERSION_CONFLICT`. With `embed`, call
   `embedder.require_configuration()` when the attribute exists and then
   `reserve_in_transaction(db, "openai")` — the helper never commits, so the
   claim and the allowance become durable together.
7. Re-`get` the inserted row and return `(_claim_value(row), legacy is None)`.

### `_replay`

`_replay(claim, fingerprint)`:

- A fingerprint mismatch → 409 `IDEMPOTENCY_CONFLICT`.
- `completed`: a `result` of `None` → 409 `MEMORY_ERASED` (a permanent delete
  wiped the ledger result); else `MemoryResult(**claim["result"])`.
- `failed`/`unknown` → `HTTPException(claim["error_status"] or 503,
  {"code": claim["error_code"] or "MEMORY_REQUEST_UNKNOWN"})`.
- `reserved`: age is computed from `created_at`; at or past
  `CLAIM_TIMEOUT_SECONDS` (30 s) → 503 `MEMORY_REQUEST_UNKNOWN` (**no automatic
  lease takeover**, because delivery after a crash is uncertain); otherwise 409
  `MEMORY_REQUEST_IN_PROGRESS`.
- `embedded` → `None` (the caller may finalize).

### `_finalize`

`_finalize(identifier, fingerprint, owner_id, conversation_id, source_turn_id, content, key, previous_id, expected_version, *, scope=SCOPE_GLOBAL, subject=None, embed=True, guard=None)`
runs in its own session and transaction:

1. For `scope == SCOPE_CONVERSATION`, `owned_conversation(lock=True,
   key_share=True)` **first**: a delete that won the race tombstoned the row, so
   the conversation select returns nothing and no text is written.
2. `lock_owner_memories`: a delete of this owner's memories cannot interleave.
3. Touch the claim row's `updated_at` (a short row-local write lock, also
   effective on SQLite), then re-read the claim by id.
4. If `claim["state"] != "embedded"`, replay it; a non-`None` result is
   returned; otherwise 503 `MEMORY_REQUEST_UNKNOWN`.
5. Fingerprint check; `owned_conversation(include_deleted = previous_id is not
   None and scope == SCOPE_GLOBAL)`; source-turn re-check (404).
6. `guard(db)` when supplied — fenced in **this** transaction, so a worker whose
   lease was taken over cannot commit.
7. `version = 1`; with `previous_id`, load the previous row and conditionally
   update it to `status="superseded"` where id, owner, `active` and version
   match; `rowcount != 1` → 409 `MEMORY_VERSION_CONFLICT`; `version =
   expected_version + 1`.
8. `source_conversation_id = conversation_id`, except a corrected temporary row
   keeps `previous.source_conversation_id`.
9. Insert `Memory(id=uuid4, subject=subject or resolve_subject(content),
   content, embedding=validate_embedding(claim["embedding"]) if embed else None,
   embedding_model, source_turn_id, source_conversation_id, scope, version,
   status="active", supersedes_id=previous_id, request_key=key)`; flush;
   `write_terms`; set the claim `state="completed"`,
   `result=asdict(result)`; return the result.

### `_write`

1. Isolate check; `_validate_write`.
2. A SQLite caller with pending `new`/`dirty`/`deleted` → 409
   `MEMORY_CALLER_TRANSACTION_ACTIVE` **before touching any ledger row**: SQLite
   cannot co-exist with an independent writer, and the code never autoflushes
   or rolls back the caller's work.
3. Compute the fingerprint; `_claim`; a SQLite busy/locked `OperationalError` is
   mapped to the same 409, other operational errors re-raise.
4. Not the winner → `_replay`; a non-`None` result is returned.
5. **Only the winner** with `embed` set runs `_embed_claim`. A non-winner whose
   replay returned `None` (claim state `embedded`) still proceeds to
   `_finalize`, so a concurrent retry can finish an embedding whose first
   request died after delivery.
6. `_finalize`; on an `HTTPException` with status in `{400, 403, 404, 409, 422}`
   the terminal outcome is persisted with `_mark_error(claim id, code, status)`
   and the exception re-raised, so a retry returns the recorded outcome instead
   of re-running finalize.

```mermaid
sequenceDiagram
    participant C as "caller (capture / temporary)"
    participant S as MemoryService._write
    participant L as memory_write_requests
    participant O as OpenAI
    participant M as memories
    C->>S: create/correct(content, key)
    S->>S: validate + fingerprint
    S->>L: _claim (insert, state=reserved, reserve budget)
    alt another request owns the key
        S->>L: _replay → stored result or typed error
    else this request won
        S->>O: _embed_claim (embed_reserved, 20 s)
        S->>L: state=embedded
        S->>L: _finalize (conversation lock, owner lock)
        S->>M: supersede previous, insert row, write terms
        S->>L: state=completed + result
    end
    S-->>C: MemoryResult or HTTPException
```

### `_embed_claim`

`_embed_claim(claim, content)`:

- 20 s overall timeout. Prefers `embedder.embed_reserved(content)` when the
  attribute exists (the allowance is already reserved); otherwise calls the
  legacy `embedder.embed` in its own session and must not reserve again.
- Validates the vector, then conditionally updates `state reserved → embedded`
  plus `embedding` in its own transaction.
- Failures: `CancelledError` → `asyncio.shield(_mark_error(...,
  uncertain=True))` then re-raise; `EmbeddingFailure` → persist its code and
  uncertainty and re-raise; `httpx.HTTPError`/`TimeoutError` → persist
  `MEMORY_REQUEST_UNKNOWN` as uncertain and raise 503; `ValueError`/`TypeError`/
  `KeyError`/`IndexError`/`OverflowError` → persist `EMBEDDING_RESPONSE_INVALID`
  and raise 503.

### Direct-write claim state machine

```mermaid
stateDiagram-v2
    [*] --> reserved: _claim with embed=True
    [*] --> embedded: _claim with embed=False
    [*] --> completed: _claim finds a legacy memory row for the key
    reserved --> embedded: _embed_claim conditional update
    reserved --> unknown: embedding timeout / cancellation / transport error
    reserved --> failed: delivery or response error
    embedded --> completed: _finalize
    embedded --> failed: terminal finalize error (4xx)
    embedded --> unknown: uncertain embedding failure
    completed --> [*]
    failed --> [*]
    unknown --> [*]
```

Terminal states replay their recorded result or error forever; a `reserved`
claim older than 30 s is reported as `unknown` and is never taken over.

### `list_memories`

- Validates `limit` 1..100, `offset >= 0`, and `scope` in the two values, else
  422 `INVALID_MEMORY_QUERY`; isolate check.
- With a `conversation_id`, `owned_conversation` (404 when not owned or
  deleted).
- Visibility: owner, `status != "deleted"`, optional exact `status`, optional
  exact `scope`, and always `visible_in(conversation)`: a temporary fact shows
  only in its own chat (owner, 3 Dec). With a conversation the panel lists the
  permanent facts plus that chat's temporary ones; with none (a new chat before
  its first message) only permanent facts.
- `total` via a count; rows ordered `updated_at DESC, id DESC`, then `offset`
  and `limit + 1`; `has_more` trims the extra row.
- With a conversation, the compiler's own reader `orm_memory_candidates` supplies
  `denied` (exclusion lineage) and `included` (the bounded candidate window).
- Items: `kind = "budget" if _classify(content) == "budget" else "memory"`;
  `candidate_eligible = status == "active" and id not in excluded`;
  `included_in_conversation = id in candidate_ids`; the three flags are `None`
  when no conversation was supplied.
- `next_offset = offset + limit` when there is more, else `None`.

## Invariants and gotchas

- **Reserve before delivery.** The claim and the budget allowance become durable
  in one transaction before any paid embedding call.
- **No automatic takeover of a `reserved` claim.** Delivery after a crash is
  uncertain, so retries get 503 `MEMORY_REQUEST_UNKNOWN` or 409
  `MEMORY_REQUEST_IN_PROGRESS`.
- **Terminal failures are durable.** A 4xx finalize failure is recorded so a
  retry cannot silently retry the effect.
- **Writes never touch the caller's session.** On SQLite a caller with pending
  changes is refused with 409 instead of being flushed or rolled back.
- **The fingerprint deliberately omits scope/embed for permanent writes** so an
  idempotent retry across a deploy replays instead of conflicting.
- **A corrected temporary row keeps its source conversation**, while every other
  correction takes the conversation passed to the call.
- **Embeddings are deferred** on the ORM column, so only the semantic-search path
  pays for loading them.

Tests: `tests/test_memory.py` (atomic persistence and corrections, semantic
search over global memories and the calling chat only, unauthorized/key
conflicts do not embed, embedding shape, reserve before transport),
`tests/test_memory_claims.py`, `tests/test_memory_claims_postgres.py`,
`tests/test_memory_failures.py`, `tests/test_memory_transaction_boundary.py`,
`tests/test_memory_postgres.py`, `tests/test_memory_embedding_load.py`.
