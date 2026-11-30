# Request proxy, path safety and the browser API client

Every browser call to the Python API goes through one SvelteKit route,
`apps/web/src/routes/api/[...path]/+server.ts`. That route authorises the
method and origin, resolves and validates the upstream path, copies only an
allow-listed set of headers, picks a deadline, forwards the request through
`proxyFetch`, and streams the upstream response back with `cache-control:
no-store`. The browser-side half is `lib/api.ts`, which turns relative paths
into `/api/v1/...` requests and safe error codes. This page documents the route
and the modules it uses; `proxyFetch`'s retry mechanics are covered in depth in
[`../voice-and-chat/proxy-fetch.md`](../voice-and-chat/proxy-fetch.md).

## Where it sits

The route is the only HTTP door from the browser to the Python API, so every
data call passes through it, including the call-start token mint
(`POST /api/v1/voice/sessions`) and the session end. The proxy is therefore on the
path to the first audio of a voice call; the rest of this area is not. The
route reads and writes no database table. It also carries the reviewer
exchange (`/api/v1/reviewer/session`). The account modules do not use it: they
call the API directly with the web-service secret.

## The proxy route

File: [`apps/web/src/routes/api/[...path]/+server.ts`](<../../../../apps/web/src/routes/api/[...path]/+server.ts>).

`GET`, `POST`, `PUT` and `DELETE` are all aliases of one private `proxy`
handler. The order of decisions matters:

1. **Method gate.** Anything other than those four methods answers `405` with
   an empty body.
2. **Origin gate.** Every method except `GET` must carry
   `Origin: <event.url.origin>`, compared exactly; otherwise `403` with
   `{"detail":{"code":"INVALID_ORIGIN"}}`. `DELETE` carries no body but is
   checked. `url.origin` comes from SvelteKit/adapter-node, so a deployment
   behind a TLS terminator must declare the public origin.
3. **Path gate.** `params.path` is SvelteKit's once-decoded route parameter.
   `resolveProxyTarget(params.path ?? '', API_INTERNAL_URL)` returns a `URL`
   or `null`; `null` answers `404` with an empty body.
4. **Query copy.** `target.search = url.search` passes the browser's query
   string to the upstream unchanged.
5. **Header build.** A fresh `Headers` object, never a pass-through:
   - `x-web-service-secret` when `WEB_SERVICE_SECRET` is configured;
   - `x-reviewer-source: getClientAddress()` for exactly
     `/v1/reviewer/session` and any path under `/v1/auth/`. The header is set,
     never appended, because the API trusts it only alongside the web-service
     secret; adapter-node's `ADDRESS_HEADER` must be configured behind another
     proxy;
   - from the client, only `content-type`, `cookie` and `idempotency-key`.
     `authorization`, `x-agent-secret` and every other header are dropped.
6. **Body.** `request.arrayBuffer()` only for `POST` and `PUT` (the
   `BODY_METHODS` set). `DELETE` never forwards a body. An `ArrayBuffer` is
   used because `proxyFetch` may resend it.
7. **Deadline.** `proxyTimeoutMs(target.pathname.slice(1), request.method)`:
   15 seconds normally, 45 seconds only for `POST v1/voice/sessions`.
8. **Upstream call.** `proxyFetch` with the rebuilt URL, method, headers, body
   and deadline.
9. **Response.** A new `Headers` carries `cache-control: no-store`, the
   upstream `content-type` (or `application/json` when absent) and every
   `set-cookie` from `result.headers.getSetCookie()`. The status and the body
   stream are copied; every other upstream header is dropped.
10. **Failure.** Any thrown error, including a timeout, becomes `503` with
    `{"detail":{"code":"API_UNAVAILABLE"}}`. An upstream 5xx that `proxyFetch`
    returns is passed through unchanged.

```mermaid
flowchart TD
  R[Request /api/...] --> M{GET POST PUT DELETE?}
  M -- no --> E405[405 empty]
  M -- yes --> O{GET or Origin matches?}
  O -- no --> E403[403 INVALID_ORIGIN]
  O -- yes --> T{resolveProxyTarget}
  T -- null --> E404[404 empty]
  T -- URL --> H[headers: secret, reviewer source, content-type, cookie, idempotency-key]
  H --> B{POST or PUT?}
  B -- yes --> AB[read ArrayBuffer]
  B -- no --> NB[no body]
  AB --> F[proxyFetch with proxyTimeoutMs]
  NB --> F
  F -- throw --> E503[503 API_UNAVAILABLE]
  F -- Response --> OUT[status, content-type, set-cookie, no-store]
```

### Symbols

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `GET` | Alias of the proxy handler for reads. | SvelteKit `RequestEvent` -> `Response` | No origin requirement. |
| `POST` | Alias of the proxy handler for creates and actions. | `RequestEvent` -> `Response` | Origin required; body forwarded; most POSTs are not retryable. |
| `PUT` | Alias of the proxy handler for replacement calls. | `RequestEvent` -> `Response` | Origin required; body forwarded; never retried. |
| `DELETE` | Alias of the proxy handler for deletions. | `RequestEvent` -> `Response` | Origin required; no body. |
| `BODY_METHODS` | Module-private set `{POST, PUT}`. | — | The only methods whose body is read. |

## proxy-path.ts

File: [`apps/web/src/lib/proxy-path.ts`](../../../../apps/web/src/lib/proxy-path.ts).
Pure, no I/O.

The SvelteKit route parameter is decoded once by the framework, so
`v1/%252e%252e/internal` arrives as `v1/%2e%2e/internal`; `new URL` would
decode and normalise the second layer into `/internal`. The module therefore
decodes every supported layer and validates the whole candidate before and
after each layer. The file comment states the rule: "Every encoding layer is
therefore decoded and validated before the target is built, and the parsed
result is checked to be an unchanged `/v1/` path on the configured upstream
origin."

A candidate is unsafe when it does not start with `v1/`, contains `..` or `//`,
contains a backslash, a control character (`< 0x20`) or DEL (`0x7f`). A decoded
path is safe only when every `/`-separated segment is neither `.` nor `..` and
matches `^[A-Za-z0-9._~-]+$`; that rejects `%`, `?`, spaces, empty segments and
a trailing slash. A `decodeURIComponent` throw is a refusal.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `decodeProxyPath` | Decodes up to four layers and validates each layer. | `string` -> `string \| null` | Returns the original string when it no longer changes; `null` after four changing layers ("refuse rather than guess"). |
| `resolveProxyTarget` | Decodes, builds `new URL('/' + decoded, new URL(upstream))`, and re-checks the result. | `(path, upstream)` -> `URL \| null` | The built URL must keep the upstream `origin` and an unchanged `pathname`; anything else is `null`. |

Private helpers: `hasForbiddenCharacters`, `decode`, `unsafe`,
`validSegments`; constants `PROXY_PREFIX`, `MAX_DECODE_LAYERS`,
`SEGMENT_PATTERN`.

## proxy-deadline.ts

File: [`apps/web/src/lib/proxy-deadline.ts`](../../../../apps/web/src/lib/proxy-deadline.ts).
Pure.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `PROXY_TIMEOUT_MS` | The normal upstream deadline. | — | `15_000`. |
| `SESSION_START_TIMEOUT_MS` | The voice-session creation deadline. | — | `45_000`, because dispatch waits for LiveKit. |
| `proxyTimeoutMs` | Chooses a deadline. | `(path, method)` -> `number` | 45 s only for `method === 'POST'` and `path === 'v1/voice/sessions'` (path without the leading slash); everything else gets 15 s. |

## proxyFetch.ts

File: [`apps/web/src/lib/proxyFetch.ts`](../../../../apps/web/src/lib/proxyFetch.ts).
Called only by the proxy route.

`proxyFetch` makes at most three attempts under one deadline,
`startedAt + timeoutMs`. Each `fetch` uses
`AbortSignal.timeout(min(timeoutMs, remainingBudget()))`, so a retry can never
extend the caller's total wait. A retry starts only while at least 1,000 ms of
the deadline remains.

Repeatability is decided by `isRepeatable`: GET and DELETE always; POST only
when the pathname (leading `/` removed, query ignored) matches an exact
allow-list — `v1/memories/<id>/hide`, `v1/memories/<id>/unhide`,
`v1/voice/sessions/<id>/end`, `v1/voice/sessions/<id>/intro-complete` and
`v1/changes/<id>/undo`. Those API endpoints are implemented idempotently.
Everything else, including conversations, voice-session creation, auth,
reviewer, context confirm/undo, memory writes and Wordle, is not retried; an
`Idempotency-Key` header never widens the list.

A thrown connection error is retried (the first retry immediately, later ones
after a jitter delay), and an upstream `502`, `503` or `504` is retried. A
timeout (`TimeoutError`/`AbortError`) is never retried. The status-retry delay
is 150–300 ms for attempt two and 500–900 ms for attempt three, uniformly
random. Before waiting, the code checks that the wait still leaves 1,000 ms;
when it does not, it returns the upstream status and body rather than cancelling
it, and it discards an old body only once the next attempt is certain.

One `console.warn('[Sarjy] api proxy failed', …)` line is emitted per outage,
rate-limited to one every ten seconds with a `suppressed` count. Fields are
`method`, a UUID-normalised `path` (`:id`), `reason` (`timeout|network|status`),
optional `status`, `name`, `code`, `attempts` and `ms`. Query string, body,
headers, cookies, secret, URL host and error message are deliberately never
logged.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `ProxyFetchRequest` (type) | One request's inputs. | `{url, method, headers, body?, timeoutMs}` | `body` is an `ArrayBuffer` so it can be resent. |
| `ProxyFetchOptions` (type) | Test seams. | `{statusRetryDelayMs?, nowMs?}` | Defaults are the real jitter and `Date.now`. |
| `STATUS_RETRY_BOUNDS_MS` | Jitter bounds per retry. | — | `{1:{min:150,max:300}, 2:{min:500,max:900}}`. |
| `proxyFetch` | Runs the attempt loop. | `(ProxyFetchRequest, options?)` -> `Promise<Response>` | Throws the last error on a final timeout/connection failure; returns the final response otherwise. |

Private symbols: `RETRYABLE_STATUSES`, `REPEATABLE_POST_PATHS`, `isRepeatable`,
`diagnosticPath`, `warnFailed`, `discard`, `statusRetryDelay`, `wait`,
`errorName`, `errorCode`, `isTimeout`; constants `MAX_ATTEMPTS`,
`RETRY_MIN_REMAINING_MS`, `UNAVAILABLE_LOG_INTERVAL_MS`, `UUID_SEGMENT`.

Full walkthrough, table and test map:
[`../voice-and-chat/proxy-fetch.md`](../voice-and-chat/proxy-fetch.md).

## api.ts

File: [`apps/web/src/lib/api.ts`](../../../../apps/web/src/lib/api.ts).
The browser's only JSON client. `request` is called by the chat session, the
catalog, the command store and `wordleApi.createWordleClient`, among others.

`request<T>(path, body?, method?, options?)` fetches `/api/v1/<path>`. The
method defaults to GET when `body === undefined` and POST otherwise; `PUT` and
`DELETE` must be passed explicitly. A body is `JSON.stringify`-ed and sets
`content-type: application/json`. The response is read as text:

- empty body and non-OK -> `HTTP_<status>`;
- empty body and OK -> `options.emptyBody` when supplied, else
  `API_RESPONSE_INVALID`;
- non-JSON body -> `HTTP_<status>` for failures, `API_RESPONSE_INVALID` for a
  2xx;
- a failed JSON body -> the error message is `detail.code` when it is a
  non-empty string, else `HTTP_<status>`;
- `detail.code === 'ACCOUNT_SESSION_REQUIRED'` first sends the whole page to
  `/sign-in` with `location.assign` and then throws the code.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `VoiceOption` | Re-export of the generated contract type. | — | From `packages/contracts/api`. |
| `VoiceCatalog` | Re-export of the generated contract type. | — | Catalog payload. |
| `PipelineConfig` | Re-export of the generated contract type. | — | Pipeline settings. |
| `StartVoice` | Re-export of the generated contract type. | — | Voice start payload. |
| `UserSettings` | Re-export of the generated contract type. | — | Server settings. |
| `Conversation` (interface) | `{id, title, revision}`. | — | The revision drives change detection. |
| `Turn` (interface) | `{id, role, text, status}`. | — | A transcript turn. |
| `SessionIntro` (interface) | `{kind:'full'\|'short', text, asset}`. | — | Browser-played greeting. |
| `SessionConfig` (interface) | Voice-session admission payload: `id`, `url`, `token`, `expires_at`, `voice`, `voice_language`, `voice_source`, optional `saved_voice_unavailable`, optional `intro`. | — | Returned by `voice/sessions`. |
| `SettingsActionResult` (interface) | `{kind, settings, changed}` for settings actions. | — | `changed` is false for an idempotent repeat. |
| `RequestOptions` (interface) | `{emptyBody?}`. | — | Value returned for an empty 2xx body. |
| `request<T>` | Fetches and parses one API call. | `(path, body?, method?, options?)` -> `Promise<T>` | Rejects with a safe code; never exposes a server text body. |

## env.ts

File: [`apps/web/src/env.ts`](../../../../apps/web/src/env.ts).
Declares the server environment with `defineEnvVars` from
`@sveltejs/kit/env`; server modules import the typed values from
`$app/env/private`.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `variables` | The env registry. | process env -> typed values | `DEVELOPMENT_PROTECTED` and `ACCOUNT_ACCESS_ENABLED` are returned raw so unset stays `undefined` and a typo reaches the strict parsers; the rest default to an empty string, `'false'` or `'20'`; `API_INTERNAL_URL` defaults to `http://localhost:8000`. |

Declared names: `DEVELOPMENT_PROTECTED`, `DEVELOPMENT_USER`,
`DEVELOPMENT_PASSWORD`, `REVIEWER_ACCESS_ENABLED` (default `false`),
`ACCOUNT_ACCESS_ENABLED`, `SUPABASE_URL`, `OAUTH_PROVIDERS`,
`REVIEW_ACCESS_TOKEN`, `REVIEW_ACCESS_MAX_USES` (default `20`),
`REVIEW_ACCESS_EXPIRES_AT`, `REVIEW_ACCESS_STATE_PATH`, `SESSION_SECRET`,
`WEB_SERVICE_SECRET`, `API_INTERNAL_URL`. `DEVELOPMENT_USER` and
`DEVELOPMENT_PASSWORD` are declared for deployments that still carry them but
are not read by the gate, as the file comment says.

## Invariants and gotchas

- The origin comparison uses the request's own `url.origin`, not an
  environment value. Behind TLS termination the adapter must be told the public
  origin or every non-GET proxy call fails the check.
- The proxy is an allow-list, not a pass-through: a header the browser sends
  is forwarded only if it is `content-type`, `cookie` or `idempotency-key`.
- `x-reviewer-source` is overwritten, never appended, and only for the
  reviewer-session and `/v1/auth/*` paths.
- `DELETE` never forwards a body, but like `GET` it is repeatable and may be
  retried; `PUT` calls are never retried.
- Unsafe paths are `404`, unsupported methods `405`, cross-origin mutations
  `403`, and any fetch failure `503`; there is no synthetic 5xx pass-through
  for a thrown error.
- `proxyFetch`'s shared deadline means a retry cannot make the caller wait
  longer than the chosen `timeoutMs`; the request body must be an
  `ArrayBuffer`, not a stream, or attempt three could not resend it.
- Empty 2xx responses need `RequestOptions.emptyBody`; otherwise they are an
  `API_RESPONSE_INVALID` error rather than `undefined`.
- Only `ACCOUNT_SESSION_REQUIRED` navigates; every other code is thrown to the
  caller.

## Tests

- `apps/web/src/lib/proxy-path.test.ts` — traversal and encoding shapes,
  benign extra decoding, upstream origin pinning.
- `apps/web/src/lib/proxy-deadline.test.ts` — 45 s only for session creation.
- `apps/web/src/lib/proxyFetch.test.ts` — retry classes, immediate connection
  retry, no retry for timeouts or non-allow-listed POSTs, the rate-limited log
  and its redaction.
- `apps/web/src/lib/proxyFetch.retry.test.ts` — three attempts, delay order,
  jitter bounds, shared budget, resendable body.
- `apps/web/src/lib/proxyFetch.post.test.ts` — the allow-list matches the
  normalized pathname only.
- `apps/web/src/routes/api/[...path]/+server.test.ts` — 503 on timeout,
  `no-store`, status/content-type/`set-cookie` pass-through, origin checks and
  the PUT body.
- `apps/web/src/lib/api.test.ts` — status and code mapping for text, empty,
  malformed and coded bodies.
- `apps/web/test/proxy.security.ts` and
  `apps/web/test/proxy.deadline.ts` — the built proxy and the slow upstream,
  described in [`tests-playwright.md`](tests-playwright.md).
