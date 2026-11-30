# Proxy fetch, path safety and the HTTP client

Every browser API call goes through one path: `api.request` builds a relative
`/api/v1/...` request, the SvelteKit route
`apps/web/src/routes/api/[...path]/+server.ts` rejects unsafe requests, resolves
the path with `resolveProxyTarget`, adds the service credentials, chooses a
deadline, and calls `proxyFetch`. `proxyFetch` retries only what the server can
repeat, shares one deadline across attempts, and logs one de-identified warning
per outage. `storage.ts` and `preferences.ts` are the small browser-persistence
helpers used by the voice modules.

## proxyFetch.ts (HOT)

### Purpose

Server-side fetch to the internal API with bounded retries for the flaky
web-to-API leg, one total deadline per request, and a rate-limited diagnostic
line. The request body is an `ArrayBuffer` so it can be resent.

### Where it sits

Called only by `../../../../apps/web/src/routes/api/[...path]/+server.ts`.
Every browser API call passes through it, including the call-start token mint
(`POST v1/voice/sessions`), the session end, and the history refetch that
`conversations.refresh()` triggers after each final transcript (two `request`
calls for turns and tool calls). It is not on the live audio path, but it is on
the per-turn path for that history refetch.

### Walkthrough

`proxyFetch(request, options)` sets `startedAt`, computes `deadline = startedAt +
request.timeoutMs`, decides `repeatable` with `isRepeatable`, and picks the
delay function (`options.statusRetryDelayMs` or `statusRetryDelay`). It loops:

1. Increment `attempts` and call `fetch` with `redirect: 'manual'` and an
   `AbortSignal.timeout(Math.min(request.timeoutMs, remainingBudget()))`, so
   every attempt shares the original deadline.
2. On a thrown error, classify it: `isTimeout` (`TimeoutError`/`AbortError`)
   becomes `reason: 'timeout'`; anything else is `'network'`. A timeout is never
   retried. A network error is retried only when `canStartAnother(attempts)` is
   true (`repeatable && attempts < 3 && remaining >= 1000 ms`); the first retry
   is immediate ("undici has already dropped the stale socket"), later retries
   wait `retryDelay(attempts)` and re-check the budget. When it gives up it
   calls `warnFailed` with the reason, optional error name and code, and
   re-throws the original error.
3. On a response that is not 502, 503 or 504, return it.
4. On a retryable status, when `canStartAnother` is true and
   `remainingBudget() - delay >= 1000 ms`, wait the jittered delay and, if the
   retry is still allowed, `discard(response)` and continue. The body is
   preserved when the wait would leave too little budget, and discarded only
   once the retry is certain. Otherwise call `warnFailed` with the status and
   return the upstream response.

`isRepeatable` accepts every GET and DELETE, and a POST only when the pathname
without its leading slash matches one of `REPEATABLE_POST_PATHS`:
`v1/memories/<id>/(hide|unhide)`, `v1/voice/sessions/<id>/end`,
`v1/voice/sessions/<id>/intro-complete`, `v1/changes/<id>/undo`. `warnFailed`
logs `[Sarjy] api proxy failed` with method, a path whose UUID segments are
replaced by `:id`, the failure details, attempts and elapsed milliseconds, plus
a suppressed count after the first line; it never includes query, body, headers,
cookies, secret, host or error message. Logging is limited to one line per 10
seconds.

### Retry and deadline flow

```mermaid
flowchart TD
    A["proxyFetch request"] --> B["deadline = startedAt + timeoutMs"]
    B --> C["attempts = attempts + 1"]
    C --> D["fetch with AbortSignal.timeout of min timeout and remaining"]
    D -->|"throws"| E{"timeout"}
    E -->|"yes"| F["warnFailed and rethrow original error"]
    E -->|"no"| G{"repeatable and attempts < 3 and remaining >= 1 s"}
    G -->|"no"| F
    G -->|"yes"| H{"attempt 1"}
    H -->|"yes"| C
    H -->|"no"| I["wait jittered delay"]
    I --> J{"budget still allows a retry"}
    J -->|"yes"| C
    J -->|"no"| F
    D -->|"response"| K{"status is 502 503 or 504"}
    K -->|"no"| L["return response"]
    K -->|"yes"| M{"repeatable and attempts < 3 and remaining >= 1 s"}
    M -->|"no"| N["warnFailed status and return response"]
    M -->|"yes"| O{"remaining minus delay >= 1 s"}
    O -->|"no"| N
    O -->|"yes"| P["wait jittered delay"]
    P --> Q{"retry still allowed"}
    Q -->|"yes"| R["discard response body"]
    R --> C
    Q -->|"no"| N
```

### Sequence

```mermaid
sequenceDiagram
    participant Route as +server.ts
    participant Fetch as proxyFetch.ts
    participant API as upstream API

    Route->>Fetch: proxyFetch with method, headers, body, timeoutMs
    Fetch->>API: attempt 1
    alt 503 response and budget remains
        API-->>Fetch: 503
        Fetch->>Fetch: wait 150-300 ms
        Fetch->>Fetch: discard 503 body
        Fetch->>API: attempt 2
    else connection error on attempt 1
        API--xFetch: throw
        Fetch->>API: attempt 2 immediately
    end
    alt attempt 2 fails with 502 and budget remains
        API-->>Fetch: 502
        Fetch->>Fetch: wait 500-900 ms
        Fetch->>API: attempt 3
    end
    alt attempt 3 fails
        API-->>Fetch: 502 or throw
        Fetch-->>Route: last response or original error
    else success
        API-->>Fetch: 200
        Fetch-->>Route: response
    end
```

### Invariants and gotchas

- "Mutating POSTs that may be repeated after a lost response. This is an exact
  allow-list of API pathnames the server implements idempotently; a client
  header or body field can never widen it." (comment on
  `REPEATABLE_POST_PATHS`). The comment names the exceptions that stay
  non-repeatable: `/v1/conversations`, `/v1/voice/sessions`, auth, reviewer,
  context confirm/undo, memory write/correct and wordle.
- Timeouts are never retried: "the caller already waited the deadline."
- The status-delay defaults are "attempt 2 waits 150-300 ms, attempt 3 500-900
  ms" (comment on `STATUS_RETRY_BOUNDS_MS`). A network error skips the first
  band because its first retry is immediate; `statusRetryDelay` chooses the
  first band only for `retry <= 1`.
- The response body is kept when the wait would leave less than one second,
  "otherwise the caller sees an empty 502" (code comment).
- `warnFailed`'s 10-second rate limiter uses the real `Date.now`, not the
  injected `nowMs`; `nowMs` only drives the retry budget.
- `discard` never throws: a body that cannot be cancelled still allows the
  retry.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `ProxyFetchRequest` | One upstream attempt's inputs. | — | Body is an `ArrayBuffer`; `timeoutMs` is the whole request's deadline. |
| `ProxyFetchOptions` | Test seams. | — | `statusRetryDelayMs` and `nowMs`. |
| `STATUS_RETRY_BOUNDS_MS` | Jitter bounds per retry. | — (`1: 150..300`, `2: 500..900`) | Default random delay. |
| `proxyFetch(request, options?)` | One request with up to three attempts. | request, options -> `Promise<Response>` | Throws the original error on give-up; returns the last 502/503/504 otherwise. |
| `isRepeatable` (internal) | May the request be repeated? | request -> `boolean` | Exact POST allow-list; GET and DELETE always. |
| `warnFailed` (internal) | One structured warning. | request, details, attempts, ms -> `void` | At most once per 10 s; no secrets or query. |
| `discard` (internal) | Cancel a discarded body. | response -> `Promise<void>` | Swallows cancellation failure. |
| `statusRetryDelay` (internal) | Jittered delay. | retry -> `number` | First band for `retry <= 1`, second otherwise. |
| `wait` (internal) | Sleep. | ms -> `Promise<void>` | `<= 0` resolves immediately. |

## proxy-path.ts

### Purpose

Resolve a browser-facing `v1/...` path to a safe upstream URL, defeating
multi-layer percent-encoded traversal.

### Where it sits

Called by the proxy route; `proxy-path.test.ts` and the Playwright
`proxy.security.ts` pin it.

### Walkthrough

`decodeProxyPath(path)` loops up to four decode layers. At each layer
`unsafe(candidate)` rejects a path that does not start with `v1/`, contains
`..`, contains `//`, or contains a backslash, a control character (`< 0x20`) or
`0x7f`. `decode` is `decodeURIComponent` in a try/catch. When a layer decodes to
the same string, the candidate is final and must also pass `validSegments`:
every segment is neither `.` nor `..` and matches `^[A-Za-z0-9._~-]+$`. Still
decodable after four layers returns null: "refuse rather than guess".

`resolveProxyTarget(path, upstream)` decodes, builds `new URL('/' + decoded,
new URL(upstream))`, and returns it only when the origin equals the upstream
origin and `target.pathname === '/' + decoded`; otherwise null.

### Invariants and gotchas

- "SvelteKit decodes route parameters once, so a request such as
  `v1/%252e%252e/internal` arrives here as `v1/%2e%2e/internal`. A literal `..`
  check is not enough: `new URL` decodes `%2e%2e` again and normalizes it to
  `/internal`." (module comment). Every encoding layer is decoded and validated
  before the target is built.
- A non-null result contains no percent escapes, dot segments, backslashes,
  control characters or empty segments.
- The origin and pathname re-check catches a `new URL` normalisation the
  validation missed.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `decodeProxyPath` | Decode and validate every layer. | string -> `string \| null` | Null for unsafe, undecodable, over-encoded or invalid-segment input. |
| `resolveProxyTarget(path, upstream)` | Build the safe upstream URL. | path, upstream -> `URL \| null` | Null unless origin and pathname match exactly. |

## proxy-deadline.ts

### Purpose

Per-request timeouts for the proxy. Session creation waits for LiveKit dispatch
and gets a longer deadline than normal API traffic.

### Where it sits

Used by the proxy route when it builds the `proxyFetch` request; pinned by
`proxy-deadline.test.ts` and the Playwright `proxy.deadline.ts`.

### Walkthrough

`proxyTimeoutMs(path, method)` returns `SESSION_START_TIMEOUT_MS` only when the
method is `POST` and the path is exactly `v1/voice/sessions`; every other path
and method gets `PROXY_TIMEOUT_MS`.

### Invariants and gotchas

- The path is compared without the leading slash, so `v1/voice/sessions/<id>/end`
  keeps the short deadline.
- "Everything else keeps the shorter deadline so failures stay visible."
  (comment).

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `PROXY_TIMEOUT_MS` | Default deadline. | — (`15_000`) | Every non-session-start request. |
| `SESSION_START_TIMEOUT_MS` | Session-creation deadline. | — (`45_000`) | Only `POST v1/voice/sessions`. |
| `proxyTimeoutMs` | Chooses the deadline. | path, method -> `number` | Exact path and method match. |

## The SvelteKit proxy route

`../../../../apps/web/src/routes/api/[...path]/+server.ts` is the only
browser-to-API door. It exports `GET`, `POST`, `PUT` and `DELETE`, all bound to
one handler.

### Walkthrough

The handler rejects any method outside GET/POST/PUT/DELETE with 405. A non-GET
request must carry `origin === url.origin`, otherwise it returns JSON
`{detail:{code:'INVALID_ORIGIN'}}` with 403; "DELETE carries no body", so origin
is the CSRF guard. It resolves the target with `resolveProxyTarget(params.path,
API_INTERNAL_URL)`; null becomes 404. It copies `url.search` onto the target,
adds `x-web-service-secret` when configured, and for `/v1/reviewer/session` and
`/v1/auth/*` overwrites `x-reviewer-source` with `getClientAddress()`. It
forwards only `content-type`, `cookie` and `idempotency-key`, reads the body as
an `ArrayBuffer` for POST/PUT, and calls `proxyFetch` with
`proxyTimeoutMs(target.pathname.slice(1), method)`.

The reply always carries `cache-control: no-store` and a content type (upstream
or `application/json`), every `set-cookie`, the upstream status and a streaming
body. Any thrown error becomes `{detail:{code:'API_UNAVAILABLE'}}` with 503.

### Invariants and gotchas

- The browser never sees the API host, the service secret or the reviewer
  header.
- The reviewer source header is set, never appended, for `/v1/reviewer/session`
  and `/v1/auth/*` regardless of the incoming header; the proxy does not test
  the service secret before overwriting it. The API may trust it only because
  the same request carries `x-web-service-secret`.
- `GET` is exempt from the origin check because it cannot change state.

## api.ts

### Purpose

The typed thin client for the JSON API, plus the response shapes the browser
consumes. Several types are re-exported from the contract package so the browser
and the API share one schema.

### Where it sits

Every module in this area that issues HTTP goes through `request`. It is
browser-only: the URL is relative and relies on the proxy.

### Walkthrough

`request<T>(path, body?, method?, options?)` fetches `/api/v1/` + path with the
method (`method ?? (body === undefined ? 'GET' : 'POST')`), a JSON body and a
`content-type` header when a body is given. It reads the response text and
parses it: non-JSON on a successful response throws `API_RESPONSE_INVALID`;
non-JSON on an error throws `HTTP_<status>`; an empty error throws
`HTTP_<status>`; an empty success returns `options.emptyBody` when supplied and
otherwise throws `API_RESPONSE_INVALID`. On a non-ok JSON body it redirects to
`/sign-in` for `ACCOUNT_SESSION_REQUIRED`, then throws the string `detail.code`
when present, else `HTTP_<status>`.

### Invariants and gotchas

- A POST with no body is not expressible: a missing body infers GET.
- `emptyBody` is how a 204 endpoint (delete, undo) returns a value instead of
  `API_RESPONSE_INVALID`.
- The proxy adds the service credentials and the CSRF origin; `request` only
  sends the cookie the browser already has.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `VoiceOption` | Contract voice shape. | — | From `components['schemas']['VoiceOption']`. |
| `VoiceCatalog` | Paged catalog response. | — | `voices` plus `next_page_token`. |
| `PipelineConfig` | Contract pipeline shape. | — | Contract alias. |
| `StartVoice` | Session-start request body. | — | `conversation_id`, `language`, `response_preference`, `intro_delivery`. |
| `UserSettings` | Server settings snapshot. | — | Carries `revision` and `approved_voice_id`. |
| `Conversation` | Chat row. | — | `id`, `title`, `revision`. |
| `Turn` | Transcript turn. | — | `id`, `role`, `text`, `status`. |
| `SessionIntro` | Greeting intro. | — | `kind`, `text`, `asset`. |
| `SessionConfig` | Admitted session. | — | `id`, `url`, `token`, `expires_at`, `voice`, `voice_language`, `voice_source`, optional `saved_voice_unavailable`, optional `intro`. |
| `SettingsActionResult` | Settings action response. | — | `kind`, `settings`, `changed`. |
| `RequestOptions` | Client options. | — | `emptyBody`. |
| `request<T>(path, body?, method?, options?)` | The JSON fetch wrapper. | path, body, method, options -> `Promise<T>` | Throws API codes; redirects on `ACCOUNT_SESSION_REQUIRED`. |

## storage.ts

### Purpose

A `localStorage` wrapper that cannot throw. Both the property access and the
method calls are guarded, because either can fail in privacy modes or under
enterprise policy.

### Where it sits

Used by `greeting.ts` (last intro), `callTiming.ts` (timing flag) and
`studio.ts` (language restore plus the retired voice key).

### Walkthrough

`browserStorage()` captures `window.localStorage` in a try/catch into a nullable
`native`, then returns an object whose `getItem`, `setItem` and `removeItem`
each wrap the native call in a try/catch. A missing native storage behaves like
an empty storage; a failed write is presentation-only.

### Invariants and gotchas

- "reading `window.localStorage` itself can throw ... the throw happens on the
  property access, before any caller's try/catch around `getItem` can run"
  (module comment). That is why the wrapper exists.
- Every call returns a new wrapper; callers never need their own try/catch.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `BrowserStorage` | The guarded storage surface. | — | `getItem`, `setItem`, `removeItem`. |
| `browserStorage()` | Builds the wrapper. | — -> `BrowserStorage` | Never throws; missing storage behaves as empty. |

## preferences.ts

### Purpose

Two cosmetic per-browser preferences: captions visibility and interface
language.

### Where it sits

`storeLanguage` is called by `+page.svelte` when the language switch is enabled;
`storeLanguage`'s key is read by `studio.bootStudio` on mount. `storeCaptions`
writes `sarjy-captions`.

### Walkthrough

`storeCaptions(visible)` writes `'on'` or `'off'` under `sarjy-captions`.
`storeLanguage(arabic)` writes `'ar'` or `'en'` under `sarjy-language`. Both use
`localStorage` directly.

### Invariants and gotchas

- "Nothing here touches the voice session." (module comment). Captions
  visibility for a call is server-owned and arrives in the command state.
- `storeLanguage` has one caller, the page's language toggle; `storeCaptions`
  has no caller under `apps/web/src`. unverified: whether it is retained for an
  older client contract — check `docs/codebase/**` and the API contract.
- These writers are not guarded; a blocked storage exception would propagate to
  the caller, unlike `browserStorage`.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `storeCaptions(visible)` | Persist captions visibility. | boolean -> `void` | Writes `sarjy-captions` as `on` or `off`. |
| `storeLanguage(arabic)` | Persist the interface language. | boolean -> `void` | Writes `sarjy-language` as `ar` or `en`. |

## Tests

- `../../../../apps/web/src/lib/proxyFetch.test.ts` — one retry, non-retryable
  requests, diagnostic fields and rate limiting.
- `../../../../apps/web/src/lib/proxyFetch.retry.test.ts` — three attempts,
  jitter order, the shared budget, body preservation and timeout behaviour.
- `../../../../apps/web/src/lib/proxyFetch.post.test.ts` — the exact POST
  allow-list and pathname-only matching.
- `../../../../apps/web/src/lib/proxy-path.test.ts` — decoding and traversal.
- `../../../../apps/web/src/lib/proxy-deadline.test.ts` — deadline policy.
- `../../../../apps/web/src/lib/api.test.ts` — error-code parsing and one
  successful JSON response. Method and empty-body behaviour is exercised through
  the calls in `../../../../apps/web/src/lib/chat/session.test.ts`.
- `../../../../apps/web/test/proxy.security.ts` — forwarded headers, CSRF and
  traversal through the built server.
- `../../../../apps/web/test/proxy.deadline.ts` — a slow session start survives
  the normal deadline.
- `../../../../apps/web/test/chat.spec.ts` — proxy CSRF and the voice payload.
- `../../../../apps/web/test/auth-expired.spec.ts` — reviewer access past
  `REVIEW_ACCESS_EXPIRES_AT` is refused.
- `../../../../apps/web/test/shell-storage.spec.ts`,
  `../../../../apps/web/test/settings-tabs.spec.ts` — preference storage.
