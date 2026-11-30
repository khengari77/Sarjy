# Unit tests (Vitest)

Vitest covers the pure and server-side modules of this area in Node: the proxy
path and retry policy, the proxy route handler, the browser API client, the
admission policy, the signed cookie, the use-counter, the rate limits, the
account session and OAuth helpers, the theme and token contract, the toast
geometry, and the Wordle API, state, command parser, game helpers and voice
adapter. The suite is deliberately separate from Playwright: these tests import
modules directly and stub `fetch`, the clock or a fake game.

## How it runs

- Config: [`apps/web/vitest.config.ts`](../../../../apps/web/vitest.config.ts)
  — the Svelte plugin (so `*.svelte.ts` runes compile), `environment: 'node'`,
  `include: ['src/**/*.test.ts']`.
- Command: `pnpm --dir apps/web test:unit`, which first runs `svelte-kit sync`
  and then `vitest run`.
- Type checking: `pnpm --dir apps/web check` also covers the test files,
  because `tsconfig.json` includes `test` and the sources.
- The Playwright specs under `apps/web/test/` are not collected here; see
  [`tests-playwright.md`](tests-playwright.md).
- Files under `src/lib/voice`, `audio`, `chat`, `memory`, `context`, `commands`,
  `orb` and `history` have their own unit-test maps in the sibling areas and are
  not repeated.

## Request proxy and API client

| file | what it pins |
| --- | --- |
| [`src/lib/api.test.ts`](../../../../apps/web/src/lib/api.test.ts) | `request` rejects with `HTTP_404`, `HTTP_405`, `HTTP_401` for an empty or plain-text failure, keeps a string `detail.code` (`INVALID_INPUT`), turns a non-string code into `HTTP_502`, rejects a malformed 2xx as `API_RESPONSE_INVALID`, and resolves parsed JSON. Server text never leaks. |
| [`src/lib/proxy-deadline.test.ts`](../../../../apps/web/src/lib/proxy-deadline.test.ts) | `proxyTimeoutMs` returns the long deadline only for `POST v1/voice/sessions`; a session end POST and a GET of the same path get the short one. |
| [`src/lib/proxy-path.test.ts`](../../../../apps/web/src/lib/proxy-path.test.ts) | `decodeProxyPath` rejects 14 traversal/encoding shapes (`%2e%2e`, `%252e%252e`, `%25252e…`, `..%2f`, `..%5c`, `//`, `%00`, `%zz`, `?`, spaces, `./`, trailing and doubled slashes); accepts normal paths unchanged; decodes one benign extra layer (`v1/%76oices` → `v1/voices`). `resolveProxyTarget` builds the upstream URL on the configured origin, refuses traversal and a missing `v1/` prefix, and never moves off the upstream origin. |
| [`src/lib/proxyFetch.test.ts`](../../../../apps/web/src/lib/proxyFetch.test.ts) | GET and DELETE retry once after a connection error and after a 503; a connection retry is immediate (the status delay function is not called); POST outside the allow-list never retries, even with an `Idempotency-Key`; a timeout never retries; exactly one structured warning with the documented fields and a UUID-normalised `:id` path; no query, secret, cookie or error message in the log; the ten-second suppression window. |
| [`src/lib/proxyFetch.retry.test.ts`](../../../../apps/web/src/lib/proxyFetch.retry.test.ts) | Three attempts across 502s; the last failure returned; mixed connection/status recovery; the third connection failure waits; delay order `[1, 2]`; the default jitter bounds; a timeout is not retried despite spare budget; the same `ArrayBuffer` bytes on attempt three; a non-allow-listed POST stays at one attempt; no retry under 1 s remaining; the second signal is shortened to the remaining budget; no overshoot of `timeoutMs`; a 503 keeps its body when the wait would leave under 1 s; attempts logged as 2 when a connection-error wait exhausts the budget. |
| [`src/lib/proxyFetch.post.test.ts`](../../../../apps/web/src/lib/proxyFetch.post.test.ts) | The repeatable-POST allow-list matches the pathname only (query ignored), and a dot segment is normalised away by `URL` before matching, so it cannot reach an allow-listed path. |
| [`src/routes/api/[...path]/+server.test.ts`](<../../../../apps/web/src/routes/api/[...path]/+server.test.ts>) | A GET timeout becomes `503 API_UNAVAILABLE` with one fetch; a successful response keeps `no-store`; a retried 503→201 passes status, content-type, `set-cookie` and `no-store`; a PUT forwards its body, the web-service secret and the content type and passes the same-origin check; a cross-origin PUT is `403` without a fetch; a PUT 503 is never retried. |

## Admission, sessions and limits

| file | what it pins |
| --- | --- |
| [`src/lib/auth/config.test.ts`](../../../../apps/web/src/lib/auth/config.test.ts) | `'true'`, `'false'` and unset are accepted; ambiguous values (`TRUE`, `1`, `yes`, `' true'`, `''`, `'false '`) throw; local and unset origins are development, a remote origin is not. |
| [`src/lib/auth/expiry.test.ts`](../../../../apps/web/src/lib/auth/expiry.test.ts) | The same absolute instant resolves on two consecutive boots and does not move with the clock; missing, empty and invalid values fail. |
| [`src/lib/auth/redirect.test.ts`](../../../../apps/web/src/lib/auth/redirect.test.ts) | The `safeNextPath` table: same-origin paths and queries survive; absolute, protocol-relative, backslash, `javascript:` and `/logout` destinations become `/`; a `token` query parameter is removed. |
| [`src/lib/auth/reviewer.test.ts`](../../../../apps/web/src/lib/auth/reviewer.test.ts) | Reviewer mode is enabled only by the literal `'true'`; public paths are exactly `/review`, `/review/` and `/api/v1/reviewer/session`; the cookie name is the one the API sets. |
| [`src/lib/auth/rate-limit.test.ts`](../../../../apps/web/src/lib/auth/rate-limit.test.ts) | `failureKey` separates forwarded clients behind one socket and falls back to the socket; a limiter blocks only the failing key and resets at the window; 100 scans at one address do not block another; 10 failures on one token do not block another token. |
| [`src/lib/auth/access.test.ts`](../../../../apps/web/src/lib/auth/access.test.ts) | Exactly N exchanges succeed and N+1 is refused; exactly one exchange wins the last use under concurrency; counters persist across store instances on one file; a corrupt file fails closed; a missing file starts at zero with a warning; expiry is checked before the counter; a wrong token touches no counter; the raw token never appears in the file. |
| [`src/lib/auth/session.test.ts`](../../../../apps/web/src/lib/auth/session.test.ts) | A four-field round trip; the token is absent from the cookie; a byte-flipped signature, an expired cookie, a future `issued_at`, a cookie issued for a rotated token and a cookie beyond the absolute cap are all rejected; comparison is length-independent. |
| [`src/lib/reviewer/invite.test.ts`](../../../../apps/web/src/lib/reviewer/invite.test.ts) | Only a well-formed `#invitation=` token is read; a valid token replaces the fragment before the network call (call-order asserted), posts `{invitation_token}`, boots once; a revoked token does not boot; 401, 403 and 429 all look identical and never boot. |

## Accounts and OAuth

| file | what it pins |
| --- | --- |
| [`src/lib/auth/account.test.ts`](../../../../apps/web/src/lib/auth/account.test.ts) | The account-public allow-list, including every provider path; unknown codes never reach the page; the OAuth outcome map; exactly one well-formed 43-character account cookie with a positive `Max-Age`; the strict account switch. |
| [`src/lib/auth/account.server.test.ts`](../../../../apps/web/src/lib/auth/account.server.test.ts) | `accountSession` retries a connection error once and then reports valid or `401 none`; two failures are `unavailable`; a timeout, a plain 401 and a 500 are not retried. Diagnostics are logged once with name/code/attempts/status and never the URL, error message, headers, cookie value or secret; one log per ten seconds with a suppressed count; a throwing `name` or `cause` getter still yields `unavailable`. |
| [`src/lib/auth/oauth.test.ts`](../../../../apps/web/src/lib/auth/oauth.test.ts) | Provider order, trim, lowercase and dedupe; an empty list disables OAuth; an unknown name throws; the RFC 7636 S256 vector; a fresh verifier's shape; the authorize URL and trailing-slash handling; the cookie allowlist and its attributes (path `/auth`, httpOnly, secure, lax, 600 s). |

## Shell, theme and tokens

| file | what it pins |
| --- | --- |
| [`src/lib/ui/theme.test.ts`](../../../../apps/web/src/lib/ui/theme.test.ts) | The stored-value parsing table; explicit versus OS resolution; the system → light → dark → system cycle; a read with null storage; a swallowed `setItem` failure; `applyTheme` stamping both attributes. |
| [`src/lib/ui/dockGeometry.test.ts`](../../../../apps/web/src/lib/ui/dockGeometry.test.ts) | The toast sits 12 px above a roomy desktop dock; the band starts at the visible topbar bottom; the scrolled-away topbar position on 320×256; hidden when the band is under 40 px or the dock is above the topbar; the viewport-bottom fallback when the dock is off-screen; hidden for a zero-size dock; never overlapping the 12 px gap. |
| [`src/lib/ui/tokens.contrast.test.ts`](../../../../apps/web/src/lib/ui/tokens.contrast.test.ts) | Parses the dark, light and system-light blocks of `tokens.css` and checks `--on-accent` ≥ 4.5 on both accent fills; both Wordle pairs ≥ 4.5; the functional tokens and borders ≥ 3 on every functional surface; `--accent-text`, both status texts and every orb phase colour ≥ 4.5 on every surface. |

## Wordle

| file | what it pins |
| --- | --- |
| [`src/lib/wordle/wordleApi.test.ts`](../../../../apps/web/src/lib/wordle/wordleApi.test.ts) | Today normalisation and resume; unavailable without a board; a non-terminal answer is dropped; a terminal answer is accepted nested or top-level; the code is preserved; mark aliases and numeric marks; guess results echo the game and hide the answer until terminal; stats require four integers; the client's paths and idempotency key; the reset route. |
| [`src/lib/wordle/wordleState.test.ts`](../../../../apps/web/src/lib/wordle/wordleState.test.ts) | Board rows are revealed/draft/empty, with no draft at terminal and no invented marks; best keyboard mark; accessible labels and the spoken description; attempts and status copy; terminal-only answer; date and countdown formatting; friendly errors. |
| [`src/lib/wordle/wordleCommands.test.ts`](../../../../apps/web/src/lib/wordle/wordleCommands.test.ts) | Utterance normalisation; the empty guess prompt; ambiguous "wordle/play" clarification; unrelated speech left alone; yes/no only as confirmation; a stable request id per scope/date/word; duplicate detection; every shared parity fixture. |
| [`src/lib/wordle/wordleVoice.test.ts`](../../../../apps/web/src/lib/wordle/wordleVoice.test.ts) | Partials and assistant text are ignored; duplicate play loads once; one guess with a deterministic id; a malformed guess re-prompts without a server call; a duplicate guess is rejected locally; a retry does not duplicate; remaining and prior guesses come from the server; ambiguous speech mutates nothing; quit closes only; guess-style speech is ignored with no open game; the request id is reused after a recoverable failure; unavailable/error/busy speech; the spoiler confirmation and no pre-terminal leak; announce plus the `say` RPC; announce without a live voice; the pending flag start/stop; the terminal answer only after confirmation; a bare yes is not a command without a pending question. |
| [`src/lib/wordle/wordleVoiceConfirm.test.ts`](../../../../apps/web/src/lib/wordle/wordleVoiceConfirm.test.ts) | A spoken word is read back and recorded only after yes; no drops it; a spelled guess commits at once and replaces pending; a new guess replaces pending; the word-list refusal; a failed check still asks; pending survives noise; close drops it; close and quit clear a pending reset; the worker's read-back arms the word. |
| [`src/lib/wordle/wordleVoiceReset.test.ts`](../../../../apps/web/src/lib/wordle/wordleVoiceReset.test.ts) | Reset asks first, resets only on yes and speaks the fresh count; no declines; anything else cancels; a tool-armed reset does not speak; the shorter reset phrasing works only while the game is active. |
| [`src/lib/wordle/wordleActive.test.ts`](../../../../apps/web/src/lib/wordle/wordleActive.test.ts) | `wordle.active` is sent true/false at connect; re-sent after reconnect or agent join but not on `disconnected`/`reconnecting`; pending is re-sent with the popup flag; a synchronous throw is survived; transcripts are ignored; tool events open and refresh or close; unrelated events are ignored. |

## Invariants and gotchas

- The unit suite stubs `fetch`; it never binds a port. The proxy route test
  imports the route handler and calls it with a synthetic event, so it can
  assert the fetch count without a server.
- `proxyFetch` tests inject `statusRetryDelayMs: () => 0` and a fake `nowMs`
  where the budget matters; the real jitter is pinned separately through
  `STATUS_RETRY_BOUNDS_MS`.
- `access.test.ts` reads the state file directly to prove the raw token is
  absent, and uses real temp files to prove persistence and concurrency.
- The Wordle voice tests use `wordleVoiceSupport.ts`, a production-path file
  imported only by tests; do not treat it as runtime code.
- `tokens.contrast.test.ts` parses CSS with a regular expression, so a token
  definition that moves to an unsupported block shape will fail to parse rather
  than silently pass.

## Run commands

```sh
pnpm --dir apps/web test:unit
pnpm --dir apps/web check
pnpm --dir apps/web lint
```
