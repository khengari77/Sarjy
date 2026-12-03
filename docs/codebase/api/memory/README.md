# Memory

The memory subsystem stores durable facts about the account owner and the key
facts of a single chat, and decides when each may be written, shown, corrected
or erased. Two kinds of row share one table (`memories`): a **permanent memory**
(`scope = "global"`) is the owner's explicit choice, visible in every chat and
written only after consent; a **temporary memory** (`scope = "conversation"`) is
written automatically for one chat, never embedded, and dies with that chat.
Around both sit a lexical index, a conversation-visibility predicate, an
exclusion/lineage policy shared with the context compiler, and one per-owner
advisory lock that serialises every write against every erase.

## Where it sits

```mermaid
flowchart TB
    subgraph Entry["Entry points"]
        W["routes/worker.py<br/>turn start, confirm / auto-save,<br/>memory tools, producer scheduling"]
        H["routes/memory.py<br/>/v1/memories, proposals, undo"]
        S["routes/system.py<br/>GET conversations (effective mode),<br/>PUT conversation memory-mode"]
    end
    subgraph Shell["Consent and lifecycle"]
        C["services/memory_capture.py<br/>recognise → sign → propose → confirm"]
        A["services/memory_auto.py<br/>save without asking, journal, undo"]
        T["services/memory_tools.py<br/>model-facing propose / forget / recall"]
        M["services/memory_mode.py<br/>effective off / ask / auto"]
    end
    subgraph Store["Durable store"]
        MS["services/memory.py<br/>atomic writes, embedding, list, search"]
        TM["services/temporary_memory.py<br/>temporary facts and in-place promotion"]
        V["services/memory_visibility.py<br/>hide, unhide, delete, scrub every copy"]
        L["services/conversation_delete.py<br/>erase one chat"]
        E["services/memory_erasure_lock.py<br/>per-owner advisory lock"]
    end
    subgraph Read["Read side"]
        SC["services/memory_scope.py<br/>visible_in"]
        EL["services/memory_eligibility.py<br/>blocked lineage"]
        TR["services/memory_terms.py<br/>tokenizer and lexical index"]
        P["services/memory_producer.py<br/>temporary facts after a reply"]
        CA["services/context_assembly.py<br/>compiled context (neighbouring area)"]
    end
    subgraph Domain["Pure domain"]
        DC["domain/memory_capture.py<br/>text → candidate"]
        DP["domain/memory_policy.py<br/>save / ask / skip"]
        DO["domain/memory_observer.py<br/>Jev observer questions (tests only)"]
        DH["domain/memory_changes.py<br/>undo rule"]
    end
    W --> M
    W --> C
    W --> A
    W --> T
    W --> P
    H --> C
    H --> A
    H --> V
    H --> MS
    S --> M
    C --> DC
    C --> DP
    C --> MS
    C --> V
    C --> TM
    A --> C
    A --> DH
    A --> V
    T --> DC
    T --> TR
    M --> DP
    MS --> E
    V --> E
    L --> E
    TM --> MS
    TM --> V
    P --> TM
    CA --> SC
    CA --> EL
    TR --> SC
```

Every write and every erase transaction that locks a conversation row locks
that row first (`FOR NO KEY UPDATE`, `key_share=True`), then takes the per-owner
lock (`lock_owner_memories`). `delete_memory` takes only the owner lock;
`hide_memory`/`unhide_memory` take no lock. The reservation, proposal and
decision helpers (`_claim`, `record_proposal`, `_claim_proposal`,
`_claim_decision`, `_record_decision`) take neither lock. See
[scope-visibility-and-erasure.md](scope-visibility-and-erasure.md#lock-order).

The memory mode (`off` / `ask` / `auto`) is read at turn start and on each
proposal decision; it gates *permanent* memory only. Temporary memory is
independent of it. See [policy-and-modes.md](policy-and-modes.md).

## Durable state

| Table (ORM class) | What it holds | Written by |
|---|---|---|
| `memories` (`Memory`) | the fact, its `subject` slot, `embedding`, `version`, `status` (`active`/`hidden`/`superseded`/`deleted`), `scope`, `supersedes_id`, `request_key` | `MemoryService`, `temporary_memory`, `memory_visibility`, `conversation_delete` |
| `memory_terms` (`MemoryTerm`) | derived searchable terms, primary key `(memory_id, term)` | `memory_terms.write_terms`; removed by `delete_terms` |
| `memory_write_requests` (`MemoryWriteRequest`) | one durable **write claim** per idempotency key (`reserved → embedded → completed`, `failed`, `unknown`) **and** the persisted **proposal** (`proposed → claimed → saved`/`discarded`) | `MemoryService._claim`, `memory_capture.record_proposal` |
| `memory_capture_decisions` (`MemoryCaptureDecision`) | one row per `(confirmation_id, revision)`: the consent decision, outcome, target and fenced lease | `memory_capture._record_decision` |
| `conversations.memory_mode` | nullable per-chat override | `routes/system.py` |
| `user_settings.memory_mode` | account default | `actions._apply_setting` (the account-scope `SetMemoryMode` action) |
| `context_operations` (rows with `command_type = "memory_auto_save"`) | the journal of auto-saved changes, displayed and undoable | `memory_auto.auto_commit_memory` |

Two disjoint key namespaces share `memory_write_requests`: direct writes use the
caller's idempotency key (the temporary writer prefixes it `memtemp:`, the
consent save path `memcap:`), proposals use the `confirmation_id`. The
`memauto:` prefix belongs to `context_operations.idempotency_key` (the auto-save
journal), not to this table. A proposal row is therefore never mistaken for a
write claim.

## Index

| File | Covers |
|---|---|
| [capture-and-proposals.md](capture-and-proposals.md) | Text recognition (`domain/memory_capture.py`) and the consent shell's front half: signed proposals, tokens, storage, pending proposal, browser Save / Not now (`services/memory_capture.py`). |
| [capture-consent-and-ledger.md](capture-consent-and-ledger.md) | The rest of `services/memory_capture.py`: the decision ledger and fenced lease, contradiction detection, discard, the save decision tree, replace / retract, recovery and the error catalogue. |
| [policy-and-modes.md](policy-and-modes.md) | `domain/memory_policy.py`, `services/memory_mode.py`, `services/memory_eligibility.py`: sensitivity tiers, the save/ask/skip matrix, `off`/`ask`/`auto`, the per-chat override and blocked-memory lineage. |
| [scope-visibility-and-erasure.md](scope-visibility-and-erasure.md) | `services/memory_scope.py`, `services/memory_visibility.py`, `services/temporary_memory.py`, `services/memory_erasure_lock.py`, `services/conversation_delete.py`: visibility, hide, delete, scrubbing every stored copy, temporary facts, promotion and chat deletion. |
| [search-and-tools.md](search-and-tools.md) | `services/memory_terms.py`, `services/memory_tools.py`, recall, `services/memory_producer.py`, `domain/memory_observer.py`, `services/memory_auto.py`, `domain/memory_changes.py`, journal and undo; semantic search entry point. |
| [observer.md](observer.md) | `services/memory_observer.py`, `services/memory_save.py`: the default-off background Jev observer for Automatic mode, its per-turn `memobs:` key, budgets, failure behaviour and the shared `save_without_asking` gate. |
| [direct-writes-and-embeddings.md](direct-writes-and-embeddings.md) | `services/memory.py`: `MemoryService`, the durable reserve-before-delivery claim, embedding, list and search. |

## Reading order

Start with the two kinds of memory above, then read
[capture-and-proposals.md](capture-and-proposals.md) for how a sentence becomes
a signed proposal, [capture-consent-and-ledger.md](capture-consent-and-ledger.md)
for what a "yes" does, and
[scope-visibility-and-erasure.md](scope-visibility-and-erasure.md) for why a
deleted fact cannot come back. `direct-writes-and-embeddings.md` is the lowest
layer both the consent shell and the temporary writer call.

## Neighbouring areas

The HTTP adapters (`apps/api/app/routes/memory.py`,
`apps/api/app/routes/worker.py`, `apps/api/app/routes/system.py`) and the
context compiler (`apps/api/app/services/context_assembly.py`) are documented in
their own areas. This area documents the modules they call.

## Coverage check

```bash
python3 scripts/docs_coverage.py --missing | grep -E "memory|temporary_memory|conversation_delete|memory_erasure"
```
