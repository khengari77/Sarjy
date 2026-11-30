# Architecture

Sarjy is a browser voice studio backed by a Python API. A SvelteKit web server
serves the page and proxies browser HTTP to the API; a LiveKit room carries
audio, transcriptions, data messages and RPC between the browser and a Python
voice worker; the worker keeps no database connection and reaches durable state
through the API. This page names the components, the boundaries between them
and the direction of data. The per-function walkthrough is in
[turn-lifecycle.md](turn-lifecycle.md).

## Components

| Component | What it owns | Where it is documented |
| --- | --- | --- |
| Browser app | One SvelteKit page, the call state machine, the LiveKit runtime, the orb, chat components and the HTTP client. | [web/voice-and-chat/README.md](web/voice-and-chat/README.md), [web/shell-and-auth/README.md](web/shell-and-auth/README.md), [web/memory-and-context/README.md](web/memory-and-context/README.md) |
| Web edge | The SvelteKit server: the request gate in `handle`, the token/reviewer/account doors, the `/api/[...path]` proxy and signed cookies. | [web/shell-and-auth/request-proxy.md](web/shell-and-auth/request-proxy.md), [web/shell-and-auth/hooks-and-session.md](web/shell-and-auth/hooks-and-session.md), [web/shell-and-auth/accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md) |
| LiveKit | The real-time room, agent dispatch, the room-scoped JWT, audio tracks, transcription segments, data topics and RPC. | [api/routes/voice-sessions.md](api/routes/voice-sessions.md), [web/voice-and-chat/audio-runtime.md](web/voice-and-chat/audio-runtime.md) |
| Voice worker | The LiveKit Agents process for one call: bootstrap, providers, `AgentSession`, greeting, per-turn context and commands, reply streaming, TTS, budget reservations and persistence calls. | [voice-worker/main/README.md](voice-worker/main/README.md), [voice-worker/modules/README.md](voice-worker/modules/README.md) |
| API | FastAPI composition, `/v1` routes for the browser, `/internal` routes for the worker, request identity, the memory, context, command and budget services. | [api/routes/README.md](api/routes/README.md), [api/platform/README.md](api/platform/README.md) |
| Database | SQLAlchemy models and Alembic migrations over SQLite or PostgreSQL: conversations, turns, memories, context state, settings, budgets, sessions and tool claims. | [api/domain-and-data/README.md](api/domain-and-data/README.md), [api/platform/database-schema.md](api/platform/database-schema.md) |
| External model providers | Deepgram for speech-to-text and Aura-2 text-to-speech; DeepSeek or OpenAI for the language model; OpenAI for memory embeddings; Open-Meteo for weather. | [voice-worker/modules/providers-and-config.md](voice-worker/modules/providers-and-config.md), [api/platform/voices-titles-and-weather.md](api/platform/voices-titles-and-weather.md), [api/memory/direct-writes-and-embeddings.md](api/memory/direct-writes-and-embeddings.md) |
| Supabase Auth | Credential verification and the OAuth exchange behind account mode. | [api/platform/request-identity-and-dependencies.md](api/platform/request-identity-and-dependencies.md), [web/shell-and-auth/accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md) |

## Trust boundaries

Every arrow that crosses a process boundary is authorized, and the guards differ
by boundary.

- **Browser to web edge.** The browser carries a signed session cookie, not an
  API credential. In the web deployment its HTTP calls go to `/api/v1/...` on
  the SvelteKit server. For non-GET requests the proxy checks the request
  origin; GET requests skip that check. It accepts only the allowed methods and
  paths through `resolveProxyTarget`, and forwards only `content-type`, `cookie`
  and `idempotency-key`; it adds `x-web-service-secret` itself. See
  [request-proxy.md](web/shell-and-auth/request-proxy.md).
- **Web edge to API.** `/v1` is behind up to three middleware gates: the
  web-service secret when development protection is on, the account gate in
  account mode and the reviewer gate in reviewer mode. The gates are installed
  in `create_app`, not per route. See
  [api/platform/README.md](api/platform/README.md) and
  [api/routes/README.md](api/routes/README.md).
- **Browser to LiveKit.** The API mints a short-lived, room-scoped JWT for the
  caller; the browser joins only that room. It never receives the LiveKit API
  secret. See [api/routes/voice-sessions.md](api/routes/voice-sessions.md).
- **Worker to API.** `/internal/*` is outside the `/v1` gates and authenticates
  every request itself with `x-agent-secret`. Routes that act on a live call
  also require `x-session-id` and `x-room-name` to match an active
  `VoiceSession`. `finalize`, `turn/metrics`, `memory/confirm` and `memory/auto`
  also accept an ended session during a 60-second grace window. See
  [api/routes/worker-routes.md](api/routes/worker-routes.md).
- **API and worker to providers.** Provider keys are server-side environment
  values; the browser never sees them. The worker builds native provider
  plugins in `build_providers`, and the API calls its own provider clients for
  embeddings and weather. See
  [voice-worker/modules/providers-and-config.md](voice-worker/modules/providers-and-config.md)
  and [ops/environment-variables.md](ops/environment-variables.md).
- **API to database.** One `AsyncSession` is opened per request by the
  `database` dependency and closed after the response. Services do not create
  their own engines. See
  [api/platform/request-identity-and-dependencies.md](api/platform/request-identity-and-dependencies.md).

The worker deliberately has no database driver and no schema knowledge. A turn's
durable state exists only because the worker called an API route; the API
contract is the source of truth for table names and payload fields
([voice-worker/main/README.md](voice-worker/main/README.md)).

## Data flow

1. The browser creates or selects a conversation and asks the web edge to start
   a call. The edge proxies `POST /v1/voice/sessions` to the API.
2. The API checks ownership, admission limits, the voice and the pipeline,
   stores a `VoiceSession`, dispatches the agent into a new LiveKit room and
   returns the room URL, a room JWT and the greeting decision.
3. The browser joins the room. LiveKit starts the worker job with the session id
   in the job metadata. The worker calls `/internal/agent/bootstrap` and opens an
   `AgentSession` with speech-to-text, a language model and text-to-speech.
4. Speech is transcribed by the provider and delivered to the worker through
   LiveKit. For each user turn the worker asks the API for a frozen context
   snapshot, looks up deterministic commands, streams a reply, sends text to
   TTS and plays audio back through the room.
5. The worker posts the assistant text and per-turn metrics to the API. Data
   messages such as `sarjy.command`, `sarjy.wordle` and `sarjy.error` go to the
   browser over the LiveKit data channel; `sarjy.interrupt` and `sarjy.say` are
   RPCs in the other direction.
6. Ending the call releases the `VoiceSession` and deletes the LiveKit room.

```mermaid
flowchart LR
    subgraph Client["Browser"]
        UI["SvelteKit page and components"]
        Runtime["voice runtime"]
    end
    subgraph Edge["SvelteKit server"]
        Gate["handle request gate"]
        Proxy["/api/[...path] proxy"]
    end
    subgraph Api["Python API"]
        V1["/v1 routes"]
        Internal["/internal routes"]
        Services["services and domain"]
    end
    subgraph Media["LiveKit"]
        Room["room and data channel"]
        Dispatch["agent dispatch"]
    end
    Worker["voice worker\n(LiveKit Agents)"]
    DB[("SQLite or PostgreSQL")]
    STT["Deepgram STT"]
    LLM["DeepSeek or OpenAI LLM"]
    TTS["Deepgram Aura-2 TTS"]
    Embed["OpenAI embeddings"]
    Weather["Open-Meteo"]
    Auth["Supabase Auth"]

    UI --> Gate
    Gate --> Proxy
    Proxy -->|"x-web-service-secret"| V1
    UI -->|"room JWT"| Room
    V1 -->|"create session and dispatch"| Dispatch
    Dispatch --> Room
    Room -->|"job metadata: session id"| Worker
    Room <-->|"audio, transcripts, data, RPC"| Runtime
    Worker <-->|"x-agent-secret, x-session-id, x-room-name"| Internal
    Worker --> STT
    Worker --> LLM
    Worker --> TTS
    V1 --> Services
    Internal --> Services
    Services --> DB
    Services --> Embed
    Services --> Weather
    Services --> Auth
    Services -->|"token mint and room cleanup"| Room
```

## One turn at a glance

The detailed version, with every function named, is in
[turn-lifecycle.md](turn-lifecycle.md). At the architecture level a turn is one
round trip through four boundaries: the final transcript from LiveKit, the
frozen context from the API, the provider stream in the worker, and the durable
finalize after playout.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant LK as LiveKit
    participant W as Voice worker
    participant API as Python API

    LK->>W: final user transcript
    W->>API: POST /internal/agent/turn/start
    API->>API: read_context_inputs, compile_turn_context
    API-->>W: turn id and frozen snapshot
    W->>API: POST /internal/agent/command
    API-->>W: deterministic command or null
    alt command result
        W->>LK: spoken command line
    else conversational reply
        W->>W: stream the model and charge TTS characters
        W->>LK: audio frames and transcript
    end
    LK-->>B: assistant audio and captions
    W->>API: POST /internal/agent/turn/finalize
    W->>API: POST /internal/agent/turn/metrics
    W->>LK: sarjy.command or sarjy.wordle when needed
    LK-->>B: data event
```

## Where to read next

- [turn-lifecycle.md](turn-lifecycle.md) for call start and one turn, function
  by function.
- [glossary.md](glossary.md) for the vocabulary shared by the areas.
- [coverage.md](coverage.md) for the documentation and link checks.
