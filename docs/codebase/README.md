# Sarjy code base documentation

This directory explains how Sarjy works, from a browser button press to a
stored turn and back. It is written for a new engineer and for a reviewer who
asks "how does this work?" and wants the answer anchored in the code. Every
claim is meant to be checkable in a source file or a test; where the repository
does not decide something, the relevant page says so rather than guessing.

The documentation is split by area, not by file. Each area has a `README.md`
that maps its files, symbols and tests, plus focused pages for the flows that
need more than a table. Start with [architecture.md](architecture.md) for the
shape of the system and [turn-lifecycle.md](turn-lifecycle.md) for one call and
one turn; use the question table below when you already know what you need.

## Navigate by question

| Question | Read |
| --- | --- |
| How does one voice turn work end to end? | [turn-lifecycle.md](turn-lifecycle.md), then the worker detail in [voice-worker/main/turn-lifecycle.md](voice-worker/main/turn-lifecycle.md) |
| How does a call start, connect and end? | [turn-lifecycle.md](turn-lifecycle.md#call-start), [voice-worker/main/call-lifecycle.md](voice-worker/main/call-lifecycle.md), [api/routes/voice-sessions.md](api/routes/voice-sessions.md), [web/voice-and-chat/call-connection.md](web/voice-and-chat/call-connection.md) |
| How does the browser turn a press into audio and captions? | [web/voice-and-chat/README.md](web/voice-and-chat/README.md), [web/voice-and-chat/audio-runtime.md](web/voice-and-chat/audio-runtime.md) |
| Where is memory, and who may write it? | [api/memory/README.md](api/memory/README.md), [api/memory/observer.md](api/memory/observer.md), [web/memory-and-context/README.md](web/memory-and-context/README.md) |
| Why did the model see, or not see, a memory or turn? | [api/context/README.md](api/context/README.md), [web/memory-and-context/turn-context-receipt.md](web/memory-and-context/turn-context-receipt.md) |
| How are spoken commands understood and executed? | [api/commands-and-budget/README.md](api/commands-and-budget/README.md) |
| Which HTTP endpoints exist and what guards them? | [api/routes/README.md](api/routes/README.md) |
| What tables and models back the system? | [api/domain-and-data/data-model.md](api/domain-and-data/data-model.md), [api/domain-and-data/data-model-tables.md](api/domain-and-data/data-model-tables.md) |
| How is the web shell, sign-in and reviewer door built? | [web/shell-and-auth/README.md](web/shell-and-auth/README.md) |
| How is the worker process put together? | [voice-worker/main/README.md](voice-worker/main/README.md), [voice-worker/modules/README.md](voice-worker/modules/README.md) |
| How do I run the tests? | [ops/tests.md](ops/tests.md) |
| How do I deploy a change? | [ops/infra-and-deploy.md](ops/infra-and-deploy.md), [ops/README.md](ops/README.md) |
| Which environment variables exist? | [ops/environment-variables.md](ops/environment-variables.md) |
| What runs on every turn, and how complete are these docs? | [coverage.md](coverage.md) |
| What does a term mean? | [glossary.md](glossary.md) |
| What is the rule for editing these docs? | [coverage.md](coverage.md#keeping-the-docs-current) |

## The twelve areas

| Area | One line | README |
| --- | --- | --- |
| Voice worker shell | The LiveKit Agents process for one call: bootstrap, providers, session, greeting, per-turn I/O, tool calls, budgets and persistence. | [voice-worker/main/README.md](voice-worker/main/README.md) |
| Voice worker modules | The sibling helpers for provider construction, endpointing, streaming and fallback, held replies, speech budgets, timing and Wordle grammar. | [voice-worker/modules/README.md](voice-worker/modules/README.md) |
| API routes | Every FastAPI endpoint and the dependency or secret that admits it. | [api/routes/README.md](api/routes/README.md) |
| API memory | Durable facts, consent, proposals, scope, visibility, erasure and the lexical index. | [api/memory/README.md](api/memory/README.md) |
| API context | What a turn is allowed to remember: exclusions, lineage, the compiled snapshot, blocks and receipts. | [api/context/README.md](api/context/README.md) |
| API commands and budget | Finalized-utterance commands, UI classification, the spending ledger and tool-call claims. | [api/commands-and-budget/README.md](api/commands-and-budget/README.md) |
| API platform | Application composition, request admission, identity, schema, timing and the platform services. | [api/platform/README.md](api/platform/README.md) |
| API domain and data | Pure domain rules, the ORM model layer and the Alembic migration chain. | [api/domain-and-data/README.md](api/domain-and-data/README.md) |
| Web voice and chat | The browser call state machine, LiveKit runtime, orb, captions and the HTTP proxy. | [web/voice-and-chat/README.md](web/voice-and-chat/README.md) |
| Web memory and context | The memory explorer, context lens, turn receipt, command undo, history sidebar and reviewer invitation. | [web/memory-and-context/README.md](web/memory-and-context/README.md) |
| Web shell and auth | The SvelteKit shell, request gate, token door, accounts, OAuth, reviewer access, theme and browser tests. | [web/shell-and-auth/README.md](web/shell-and-auth/README.md) |
| Operations | Root scripts, Python and browser tests, CI and hooks, Docker/deploy, environment variables and tooling. | [ops/README.md](ops/README.md) |

## Cross-cutting documents

| Document | What it adds |
| --- | --- |
| [architecture.md](architecture.md) | Components, trust boundaries, data flow and two system diagrams. |
| [turn-lifecycle.md](turn-lifecycle.md) | Call start and one voice turn across browser, LiveKit, worker and API, with sequence diagrams. |
| [glossary.md](glossary.md) | One alphabetical list of the terms the area pages use. |
| [coverage.md](coverage.md) | How documentation coverage is measured, how to keep it current, and the link-check test. |
