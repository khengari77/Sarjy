# Domain and data

This area documents the pure domain modules that no other area owns, the
SQLAlchemy model layer, the dialect-aware write helpers, the statement timer,
and the Alembic migration chain. The split is deliberate: `apps/api/app/domain/`
holds decisions and shapes with no I/O; `apps/api/app/infrastructure/database.py`
turns those decisions into durable tables; `migrations/versions/` carries the
tables from the first schema to the current head.

## How the pieces fit

```mermaid
flowchart LR
    subgraph Pure["Pure domain"]
        A["accounts.py"]
        C["contracts.py"]
        D["deepgram_voices.py"]
        I["intro.py"]
        P["pipeline.py"]
        PO["policy.py"]
        R["restatement.py"]
        S["secrets.py"]
        SE["sessions.py"]
        V["voices.py"]
        W["weather_permissions.py"]
        WO["wordle.py"]
    end
    subgraph Data["Durable layer"]
        DB["infrastructure/database.py<br/>models + Base + now"]
        U["infrastructure/upsert.py"]
        T["infrastructure/timing.py"]
        M["migrations/env.py<br/>versions 0001..0021"]
    end
    subgraph App["Callers"]
        RT["routes/*.py"]
        SV["services/*.py"]
        WRK["services/voice-agent/*.py"]
        MN["main.py"]
    end
    RT --> A
    RT --> C
    RT --> I
    RT --> P
    RT --> S
    RT --> SE
    RT --> V
    RT --> W
    RT --> WO
    RT --> U
    RT --> T
    SV --> A
    SV --> C
    SV --> D
    SV --> R
    SV --> W
    SV --> WO
    SV --> U
    SV --> T
    WRK --> C
    WRK --> D
    WRK --> PO
    MN --> S
    MN --> DB
    MN --> T
    DB --> C
    M --> DB
```

The domain files are import-only at the edges: `tests/test_architecture.py`
rejects framework and database imports from `apps/api/app/domain/`, and the
dialect-specific `insert` imports live inside `apps/api/app/infrastructure/upsert.py`.
`migrations/env.py` reads `Base.metadata`, so the models and the migration chain
are checked against each other with `alembic check`.

## Files in this area

| File | Covers |
|---|---|
| [domain.md](domain.md) | `accounts.py`, `contracts.py`, `secrets.py`, `sessions.py`, `voices.py`, and the `app.domain` package marker. |
| [domain-voice.md](domain-voice.md) | `deepgram_voices.py`, `intro.py`, `pipeline.py`, `policy.py`, `weather_permissions.py`, `wordle.py`. |
| [domain-runtime.md](domain-runtime.md) | `restatement.py`, `infrastructure/upsert.py`, `infrastructure/timing.py`. |
| [data-model.md](data-model.md) | The model layer overview, the Mermaid `erDiagram`, the model index, `Base`/`now`, and schema gotchas. |
| [data-model-tables.md](data-model-tables.md) | Table-by-table inventory: columns, types, nullability, defaults, keys, indexes, writers and readers. |
| [migrations.md](migrations.md) | `migrations/env.py`, all 21 revision files, the test harness, and the schema-evolution timeline. |

## Documented elsewhere

These neighbouring areas own the rest of `apps/api/app/domain/` and the code
that calls this area. They are linked rather than repeated:

| Source | Documented in |
|---|---|
| `domain/memory_capture.py`, `domain/memory_policy.py`, `domain/memory_changes.py`, `domain/memory_observer.py` | [../memory/README.md](../memory/README.md), starting with [../memory/capture-and-proposals.md](../memory/capture-and-proposals.md) |
| `domain/commands.py`, `domain/budget.py`, `domain/routing.py`, `domain/tool_operations.py`, `domain/ui_routing.py` | [../commands-and-budget/README.md](../commands-and-budget/README.md) |
| `domain/context.py`, `domain/context_operations.py` and the context services | [../context/README.md](../context/README.md) |
| `routes/worker.py`, `routes/voice.py`, `routes/accounts.py`, `routes/wordle.py` | [../routes/README.md](../routes/README.md) |
| `services/voice-agent/*` | [../../voice-worker/modules/README.md](../../voice-worker/modules/README.md) |

## Contract artifacts

The immutable models in `apps/api/app/domain/contracts.py` are exported into
`packages/contracts/openapi.json` by `scripts/export_contracts.py`;
`packages/contracts/api.d.ts` is generated from that document. The Wordle
grammar shared by the web client and the worker is `packages/contracts/wordle_commands.json`
with fixtures in `packages/contracts/wordle_command_fixtures.json`. The drift
checker is `scripts/check_contracts_drift.py`, exercised by
`tests/test_contracts_drift.py`.

## Coverage check

```bash
python3 scripts/docs_coverage.py --missing | grep -E 'domain/|infrastructure/(database|upsert|timing)|migrations'
```
