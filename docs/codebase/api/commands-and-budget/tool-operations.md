# Tool operations

This file covers the durable claim-and-outcome ledger for model tool calls
(`services/tool_operations.py`) and the pure identity/replay policy it uses
(`domain/tool_operations.py`). A caller claims an operation before delivery, records
exactly one terminal state, and replays return the stored outcome; an unknown delivery is
never re-executed.

## Where it sits

- `routes/worker.py` imports `claim_tool_operation`, `complete_tool_operation`,
  `fail_tool_operation` and `unknown_tool_operation` from `services/tool_operations.py`
  for the weather route and the memory tool routes (`memory-propose`, `memory-forget`,
  `memory-recall`, through `_run_memory_tool`), and `ToolOperationState`/`terminal_state`
  from `domain/tool_operations.py`. The Wordle routes do not use this ledger.
- The service is the only writer of claims and state transitions in `tool_calls`.
  Conversation deletion (`services/conversation_delete.py`) and memory erasure
  (`services/memory_visibility.py`) may still scrub the stored result.
- The domain module is pure: no database, no I/O, no provider.
- This path is not the `/command` path; it runs when the model asks for a tool result.

Source: [`services/tool_operations.py`](../../../../apps/api/app/services/tool_operations.py),
[`domain/tool_operations.py`](../../../../apps/api/app/domain/tool_operations.py).

## Walkthrough

The caller builds a stable `operation_key` from the model's turn and call ids. It calls
`claim_tool_operation`, which inserts a `pending` `tool_calls` row with
`insert_ignore` on `request_id` and the canonical arguments hash. The winner gets
`ToolOperationClaim("claimed")` and may perform the external call.

A duplicate claim reads the existing row. A missing row is a 503
`TOOL_OPERATION_UNAVAILABLE`; a different turn, tool name or arguments hash is a 409
`TOOL_OPERATION_CONFLICT`. `replay_kind` then maps the stored state: `completed` returns
the stored result, `pending` reports `TOOL_OPERATION_IN_PROGRESS`, `failed` returns the
stored error, and anything else is `unknown` (error code
`TOOL_OPERATION_UNKNOWN` when the row has none).

After delivery the caller records exactly one terminal state with
`complete_tool_operation`, `fail_tool_operation` or `unknown_tool_operation`. Each is a
conditional `UPDATE ... WHERE state = 'pending'`; a zero row count raises 409
`TOOL_OPERATION_NOT_PENDING`.

```mermaid
sequenceDiagram
    participant R as tool route
    participant S as tool_operations service
    participant DB as tool_calls
    R->>S: claim(turn, key, name, arguments)
    S->>DB: INSERT ... ON CONFLICT (request_id) DO NOTHING
    alt inserted
        S-->>R: claimed
        R->>R: perform the external tool call
        R->>S: complete / fail / unknown
        S->>DB: UPDATE ... WHERE state = 'pending'
    else existing row
        S->>DB: SELECT by request_id
        S-->>R: completed result / pending / failed / unknown
    end
```

## `services/tool_operations.py`

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `ToolOperationError` | `ValueError` carrying a machine `code` and an HTTP `status` (default 409). | code, status → exception |
| `ToolOperationClaim` | Frozen dataclass: `kind` (`claimed`/`completed`/`pending`/`failed`/`unknown`), `result` and `error_code`. | — |
| `claim_tool_operation` | Inserts the claim or compares the existing turn, name and arguments hash and maps the stored state. | db, turn id, key, name, arguments → `ToolOperationClaim` |
| `complete_tool_operation` | Conditional `pending → completed` with the result; not pending is a 409. | db, key, result → `None` |
| `fail_tool_operation` | Conditional `pending → failed`, storing the given `result` (default `{"error": code}`) and the code. The weather route passes its `{"error", "message"}` body so a replay returns the same message. | db, key, code, result → `None` |
| `unknown_tool_operation` | Conditional `pending → unknown`, clearing the result. | db, key, code → `None` |

## `domain/tool_operations.py`

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `ToolOperationState` | String enum: `pending`, `completed`, `failed`, `unknown`. | — |
| `ToolReplayKind` | String enum: `result`, `in_progress`, `failed`, `unknown`. | — |
| `operation_key` | `turn:call` when it fits in 100 characters, else `op:` plus the first 64 hex characters of its SHA-256. Empty ids raise `TOOL_IDENTITY_REQUIRED`. | turn id, call id → `str` |
| `arguments_fingerprint` | Canonical-JSON SHA-256 of the argument mapping; a non-mapping raises `TOOL_ARGUMENTS_MUST_BE_OBJECT`. | arguments → `str` |
| `terminal_state` | Maps `UNKNOWN_TOOL_ERRORS` to `UNKNOWN`, `FAILED_TOOL_ERRORS` to `FAILED`, and everything else to `UNKNOWN`. | error code → `ToolOperationState` |
| `replay_kind` | Maps a stored state string to a replay kind; an unrecognised string is `UNKNOWN`. | state → `ToolReplayKind` |

Tables: `UNKNOWN_TOOL_ERRORS` = `WEATHER_UNAVAILABLE`, `TOOL_DELIVERY_UNKNOWN`;
`FAILED_TOOL_ERRORS` = `LOCATION_NOT_FOUND`, `AMBIGUOUS_LOCATION`, `LOCATION_EXCLUDED`,
`LOCATION_CONTEXT_REQUIRED`, `CITY_REQUIRED`; `MAX_OPERATION_KEY = 100`.

## Invariants and gotchas

- A claim is bound to the turn, tool name and normalized arguments. Reusing a key for a
  different request is a conflict even when the turn matches.
- Exactly one terminal transition is allowed: every update requires
  `state == "pending"`.
- An unrecognised external error is delivery-ambiguous, so `terminal_state` returns
  `UNKNOWN`; it is never treated as a retryable failure.
- `unknown` is never replayed as success. It is reported as an unknown outcome so the
  caller does not repeat a possibly delivered effect.
- `pending` blocks duplicates with `TOOL_OPERATION_IN_PROGRESS`.
- `fail_tool_operation` stores both a result (by default `{"error": code}`) and the `error_code`
  column; `unknown_tool_operation` stores no result.
- The service never calls an external tool itself; it only records the claim and outcome.

## Tests

`tests/test_tool_operations.py`, `tests/test_tool_operations_postgres.py` and
`tests/test_tool_operation_routes.py`.
