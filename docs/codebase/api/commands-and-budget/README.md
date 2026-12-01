# Commands and budget

This area turns one finalized utterance into at most one typed command and effect,
classifies paraphrased UI commands with Jev, and keeps the durable provider spending
ledger. It also holds the older Jev routing/extraction stack that the live classifier
replaced, and the durable tool-operation claims used by tool routes. The first half is on
the path to the first audio of a voice turn; the older stack is not.

## Where it sits

- `routes/worker.py` calls `handle_finalized_utterance` from
  `POST /internal/agent/command`, starts the early classification from
  `POST /internal/agent/turn/start`, and serves `POST /internal/development/reserve`.
- `routes/actions.py` calls the same `handle_finalized_utterance` for
  `POST /v1/actions` with `source="transcript"`, and calls the dispatcher for
  browser-originated actions.
- `app/main.py` builds one `JevUiClient` and one `ClassificationStore` per app; the Jev
  reserve callback is `reserve_jev_request`.
- `services/titles.py`, `services/memory.py` and `services/memory_producer.py` call the
  budget service directly.
- Tables read or written indirectly: `development_budgets` (the spending ledger),
  `user_settings` + `setting_revisions` + `setting_write_requests` (settings path),
  `conversations` (chat-scoped memory mode), `context_operations` (dispatch idempotency
  and memory proposals), `session_gate` (serialization), and `tool_calls` (tool claims).

The command path is on the critical path to first audio. The voice agent launches a
speculative reply and then awaits the `/internal/agent/command` response, which runs
`handle_finalized_utterance`, before it yields any reply chunk, so `services/commands.py`,
`services/command_classification.py`, `services/jev_ui.py` and `services/budget.py` are
hot. `services/actions.py` runs on the same request but makes no provider call.
`services/jev.py` is present only through its circuit breaker, endpoint and
reservation-callback alias; its routing client is off-path. `services/action_extraction.py`
has no runtime importer.

## Index

| File | Covers |
|---|---|
| [commands.md](commands.md) | `services/commands.py` (the orchestration entry and effect routing) and `domain/commands.py` (the whole-utterance grammar and `CommandResult` contract). |
| [command-classification-and-jev-ui.md](command-classification-and-jev-ui.md) | `services/command_classification.py` (the early-call store), `services/jev_ui.py` (the live classifier), and `domain/ui_routing.py` (question wording, response validation, decision tree). |
| [routing-and-dispatch.md](routing-and-dispatch.md) | `services/actions.py` (the live authorized dispatcher), the older `services/jev.py` + `domain/routing.py` routing stack, and the unused `services/action_extraction.py`. |
| [budget.md](budget.md) | `services/budget.py`, `domain/budget.py`, and the neighbour `services/pipeline_settings.py`. |
| [tool-operations.md](tool-operations.md) | `services/tool_operations.py` and `domain/tool_operations.py`: durable tool-call claims and replay policy. |

## Command decision flow

`handle_finalized_utterance` checks the deterministic paths in this order. Any step can
end the call with a `CommandResult`; a return of `None` means "not a command" and the
caller keeps the conversational path.

```mermaid
flowchart TD
    A["finalized utterance text"] --> B{"yes/no exclusion confirmation?"}
    B -- yes --> B1["resolve_confirmation"] --> Z["CommandResult"]
    B -- no --> C{"memory restore or undo wording?"}
    C -- yes --> C1["propose_restore / undo_last_hide"] --> Z
    C -- no --> D["discard_pending (consent is one-shot)"]
    D --> E{"parse_exact_command"}
    E -- hit --> R["route the action"]
    E -- miss --> F{"voice gender or named voice?"}
    F -- hit --> R
    F -- "refusal: unknown or unapproved voice" --> Z
    F -- miss --> G{"classifier present and text eligible?"}
    G -- no --> H{"unsupported_command"}
    G -- yes --> G1["classify + evaluate_ui_classification"]
    G1 -- clarification --> U["unsupported UI_MULTIPLE_COMMANDS"] --> Z
    G1 -- action or gender --> R
    G1 -- wordle and wordle enabled --> W["unsupported WORDLE_OPEN"] --> Z
    G1 -- other or no decision, or exception --> H
    H -- hit --> U2["unsupported refusal"] --> Z
    H -- miss --> N["return None: stay conversational"]
    R --> S{"action kind"}
    S -- SetTheme --> Z1["presentation hint only"] --> Z
    S -- speed / captions / voice / account memory --> Z2["dispatch_setting"] --> Z
    S -- chat memory / navigation / other handler --> Z3["dispatch_action"] --> Z
```

The order is deliberate: a pending consent decision owns the utterance, and
`discard_pending` runs only after the consent and mutation checks, so a proposal answers
exactly the next turn. The theme is never persisted server-side; the result carries a
hint for the browser to apply.

## Budget reservation flow

The ledger is `development_budgets(day, provider, reserved_units)` with primary key
`(day, provider)`. `day` is the `Africa/Tripoli` calendar date of an aware timestamp.
Every reservation is one conditional upsert; there is no settle, refund or release path.

```mermaid
flowchart TD
    A["ask to spend N units"] --> B{"provider in DAILY_LIMITS?"}
    B -- no --> X1["ValueError: Unsupported development budget"]
    B -- yes --> C["units = argument, else character count, else REQUEST_UNITS"]
    C --> D["limit = argument, else DAILY_LIMITS"]
    D --> E{"0 < units <= limit?"}
    E -- no --> X2["ValueError: DAILY_BUDGET_EXHAUSTED (no SQL)"]
    E -- yes --> F["day = Africa/Tripoli date"]
    F --> G["INSERT ... ON CONFLICT (day, provider) DO UPDATE SET reserved_units = reserved_units + N WHERE reserved_units <= limit - N RETURNING reserved_units"]
    G -- None --> X3["refused: 429 / False / None"]
    G -- reserved_units --> H["commit the owning transaction"]
    H --> I["caller may send the provider request"]
    I --> J{"delivery outcome"}
    J -- success --> K["units stay charged"]
    J -- failure --> K
```

At the cap, `POST /internal/development/reserve` answers HTTP 429 with
`{"detail": {"code": "DAILY_BUDGET_EXHAUSTED"}}` (never for `deepseek`, whose real spend is counted from
turn metrics and refused at `POST /internal/agent/turn/start` with the same code); the Jev callback returns `False`; the
memory producer pass returns `[]`; the title generator records a failure. The reset is the
next day's row.

## Live Jev UI classifier vs the older Jev routing stack

Two different Jev integrations coexist. The live one classifies *UI commands* for the
current turn; the older one classified intent, response tier and complexity.

### Who imports what

| Importer | Import | Meaning |
|---|---|---|
| `routes/worker.py` | `StoredClassifier`, `classification_key` from `services/command_classification.py`; `command_request_id`, `handle_finalized_utterance` from `services/commands.py` | the live `/command` path |
| `app/main.py` | `ClassificationStore`, `JevUiClient`, `reserve_jev_request` | app creation constructs one `ClassificationStore` and, through `_jev_ui_classifier`, at most one `JevUiClient` |
| `services/commands.py` | `UiClassifier` from `services/jev_ui.py`; evaluators from `domain/ui_routing.py` | the live classifier is injected into the command path |
| `services/jev_ui.py` | `JEV_MODEL`, `ReservationRequest` from `domain/routing.py`; `JEV_ENDPOINT`, `JevCircuitBreaker`, `ReservationCallback` from `services/jev.py` | shared primitives only, not the routing client |
| `domain/ui_routing.py` | `JEV_MODEL` from `domain/routing.py` | shared model name |
| `services/voice-agent/main.py` | `FORCED_MEMORY_TOOLS`, `FORCED_MEMORY_THRESHOLDS` from `domain/ui_routing.py`; `WORDLE_OPEN_DETAIL` from `wordle_tools.py` | the voice worker consumes the decision constants and the Wordle detail value |
| `domain/memory_observer.py` | `JEV_MODEL` from `domain/routing.py`; `CONFIDENCE_THRESHOLD`, `_parse_answer` from `domain/ui_routing.py` | reuses the live threshold and a private parser |
| test/benchmark code only | `JevClient` from `services/jev.py`; `extract_action` from `services/action_extraction.py` | the older stack has no runtime caller |
| `services/titles.py`, `services/memory.py`, `services/memory_producer.py` | `services/budget.py` | direct ledger callers |

`services/commands.py` does not import `services/jev.py` or
`services/action_extraction.py`. `services/actions.py` is not part of the older
classifier stack: it is the live effect layer used by `services/commands.py` and
`routes/actions.py`.

### Which one is on the voice-turn path

The live path is `turn/start` → `ClassificationStore.start` (a background task) →
`JevUiClient.classify` → `budget.reserve_jev_request`, then `/command` → the same task
through `StoredClassifier.classify` → `evaluate_ui_classification` →
`dispatch_setting` / `dispatch_action`. The older `JevClient.classify` (intent, tier,
complexity) and `extract_action` (LLM action extraction) are exercised only by tests and
benchmark scripts.

### Behavioural differences

| Aspect | Live `services/jev_ui.py` | Older `services/jev.py` routing |
|---|---|---|
| Questions | seven choice questions: route, family, theme, captions, speed, voice, memory_op | three: intent, response_tier, complexity |
| Result | `UiClassification`, then a `UiDecision` from `evaluate_ui_classification` | `RoutingOutcome` (`decision` / `clarification` / `bypass`) |
| Ambiguity rule | family and its detail answer must both reach `CONFIDENCE_THRESHOLD` (the Wordle and panel families have no detail answer), and route must not be a confident `conversation` | intent probabilities plus `permits_automatic_action()` thresholds |
| Deadline | separate 1.2 s provider bound and 0.3 s reservation bound | one 0.75 s total bound over reservation and network |
| Network client | one process-wide keep-alive `AsyncClient`, one retry on a closed idle connection | a new `AsyncClient` per call, zero retries |
| Failure | returns `None` (a miss) | returns a `bypass` outcome with a reason |
| Circuit breaker | shared `JevCircuitBreaker` class, its own instance | same class, its own instance |
| Validation | `parse_ui_response` requires all seven answers | `validate_classification_payload` requires exactly the three questions and a maximum selected choice |

## Reading order

Start with [commands.md](commands.md) for the entry point and grammar, then
[command-classification-and-jev-ui.md](command-classification-and-jev-ui.md) for the
early call and classifier, then [routing-and-dispatch.md](routing-and-dispatch.md) for
the effects and the replaced stack. [budget.md](budget.md) and
[tool-operations.md](tool-operations.md) are independent ledgers.

## Coverage check

```bash
python3 scripts/docs_coverage.py --missing | grep -E "services/(commands|command_classification|jev|jev_ui|action_extraction|actions|budget|tool_operations|pipeline_settings)\.py|domain/(commands|routing|ui_routing|budget|tool_operations)\.py"
```
