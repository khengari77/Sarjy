# Request gate, token door and sessions

This module group decides who may see the app and keeps the session that proves
it. `apps/web/src/hooks.server.ts` is the single SvelteKit `handle` hook: it
implements the unprotected, token/reviewer and account gates and adds the
security headers. `apps/web/src/lib/auth/` holds the policy modules — strict
mode parsing, the absolute expiry, the file-backed use counter, the failure
caps, the same-origin redirect rule and the signed session cookie — plus the
token-door components and the small CSS that styles them. The reviewer
invitation flow lives in `lib/reviewer/invite.ts` and uses the same gate.

## Where it sits

`hooks.server.ts` runs on every request, so it is on the path to the first
paint and on the call-start path (a page or data request must clear the gate
before the voice session can begin). The token-redemption path is not on a
voice turn. The only persistent state is the reviewer use-counter JSON file
(`REVIEW_ACCESS_STATE_PATH`, or a temp-dir default); everything else is
in-memory or in a cookie. Accounts, reviewer sessions and the data itself are
owned by the Python API.

## The three admission modes

| mode | switch | what the edge does |
| --- | --- | --- |
| unprotected | `DEVELOPMENT_PROTECTED` unset or `false` | `handle` returns `resolve(event)` immediately: no gate, no redirects, no security headers. |
| shared token (+ optional reviewer invitations) | `DEVELOPMENT_PROTECTED=true`, `ACCOUNT_ACCESS_ENABLED` not `true` | checks the signed session cookie, then the reviewer cookie, then the `/` door; redirects page requests and refuses other requests. |
| accounts | `DEVELOPMENT_PROTECTED=true`, `ACCOUNT_ACCESS_ENABLED=true` | asks the API about the account cookie on every page request and exempts `/api/`; details in [`accounts-and-oauth.md`](accounts-and-oauth.md). |

`assertAccessConfigured()` is called at module load of `hooks.server.ts` (the
hook imports the guard), so a misconfigured deployment fails boot instead of
serving.

## hooks.server.ts

File: [`apps/web/src/hooks.server.ts`](../../../../apps/web/src/hooks.server.ts).

`handle` is the only export. Module-private constants are `PUBLIC_PATHS`
(`/healthz`, `/logout`, `/favicon.ico`, `/favicon.svg`, `/favicon.png`,
`/robots.txt`), `PUBLIC_PREFIXES` (`/_app/`, `/@vite/`, `/@fs/`, `/@id/`,
`/node_modules/`, `/src/`, `/.svelte-kit/`) and `FORM_TYPES` (urlencoded and
multipart).

Helpers:

- `isPublic(pathname)` — exact public path or a public prefix.
- `isPageRequest(request)` — GET or HEAD whose `Accept` contains `text/html`.
- `isFormPost(request)` — POST whose media type before `;` is a form type.
- `secure(response)` — sets `referrer-policy: same-origin` for HTML and
  `no-referrer` otherwise, and `cache-control: no-store` for HTML, a redirect
  carrying `Location`, or any response with `set-cookie`. The comment explains
  both choices: a `no-referrer` document sends `Origin: null` on native form
  posts and fails SvelteKit's production CSRF check, and `no-store` must have
  one owner so a load and a form action do not both set it.
- `nextPath(pathname, search)` — removes `token` from the query and rebuilds
  the path.
- `refused(status, message)` and `redirected(location)` — small responses with
  `no-store`/`no-referrer`; redirects are `303`.

### Token/reviewer gate

After `isPublic`, in order:

1. A valid signed session (`sessionIsValid`) resolves through `secure`.
2. In reviewer mode, `isReviewerPublicPath(pathname)` or
   `reviewerSessionPresent(cookies)` resolves through `secure`. Presence is
   enough at the edge because the edge cannot verify a revocable reviewer
   session without calling the API on every request; the API still authorises
   every `/v1/*` call.
3. `/` is the door: GET, HEAD and a native form POST resolve; every other
   method falls through.
4. An HTML page request gets `303 /?next=<encoded path+query, token removed>`.
5. Anything else gets `401 Authentication required`.

### Account gate

`accountGate` is used instead of the token gate when `accountMode` is on:

1. `isPublic`, `isAccountPublicPath` and anything under `/api/` resolve
   through `secure`. The API authorises every `/v1/*` call itself, so the edge
   checks only pages.
2. `accountSession(cookies)` returning `valid` resolves.
3. `unavailable` returns `503` with the text "Sarjy is not available right now.
   Try again shortly."; the cookie is kept because not knowing is not the same
   as signed out.
4. `none` builds `/sign-in` (or `/sign-in?next=<encoded current path>`), throws
   `redirect(303, door)` for a SvelteKit data request, returns `redirected(door)`
   for an HTML page request, and `refused(401, …)` otherwise.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `handle` | The single SvelteKit handle hook. | `{event, resolve}` -> `Response` | Unprotected passes through; account mode delegates to `accountGate`; otherwise the token/reviewer gate runs. Imports `assertAccessConfigured()` for its boot check. |

## guard.server.ts

File: [`apps/web/src/lib/auth/guard.server.ts`](../../../../apps/web/src/lib/auth/guard.server.ts).
Server-only wiring between `$app/env/private`, the pure policy modules and the
cookies.

At module load it computes `protectedMode` with `parseProtectedMode` and throws
`DEVELOPMENT_PROTECTED must be set explicitly when ORIGIN is not localhost`
when the variable is unset and `process.env.ORIGIN` is not a local host. The
comment: a deploy that forgets the flag but configures a real origin must not
serve unprotected. It resolves the state path with
`resolve(REVIEW_ACCESS_STATE_PATH || join(tmpdir(), 'sarjy-review-access-state.json'))`
and builds the failure trackers with `addressLimit: 100`, `tokenLimit: 10` and
`windowMs: 15 * 60_000`.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `protectedMode` | Parsed `DEVELOPMENT_PROTECTED`. | — | `boolean`; throws on an ambiguous value. |
| `sessionSecret` | Signing secret. | — | `SESSION_SECRET`, falling back to `WEB_SERVICE_SECRET`. |
| `accessToken` | The configured shared token. | — | `REVIEW_ACCESS_TOKEN`. |
| `maxUses` | Parsed use cap. | — | `Number.parseInt(REVIEW_ACCESS_MAX_USES, 10)`; may be `NaN`, which boot refuses. |
| `reviewerMode` | Reviewer switch. | — | `isReviewerMode(REVIEWER_ACCESS_ENABLED)`. |
| `accountMode` | Account switch. | — | `parseAccountMode(ACCOUNT_ACCESS_ENABLED)`. |
| `accessExpiresAt` | Absolute deadline in ms. | — | `resolveAccessExpiry(...)` only in protected token mode; `NaN` otherwise. |
| `accessState` | File-backed use-counter store. | — | One instance per process. |
| `accessFailures` | Two-layer failure trackers. | — | Address and per-(address, token) buckets. |
| `assertAccessConfigured` | Boot assertions and warnings. | — -> `void` | Account mode: requires protected mode, reviewer mode off, `WEB_SERVICE_SECRET`, `process.env.ADDRESS_HEADER`, and an `https:` Supabase URL (or `http:` on localhost/127.0.0.1) when providers are configured. Token mode: requires a token, a secret, a finite expiry and a positive integer `maxUses`, and warns when `SESSION_SECRET` or `ADDRESS_HEADER` is missing. |
| `sessionIsValid` | Verifies the signed cookie. | `Cookies` -> `boolean` | False unless protected token mode. Passes `fingerprint` and `accessExpiresAt` to `verifySession`. |
| `reviewerSessionPresent` | Reviewer cookie presence. | `Cookies` -> `boolean` | `reviewerMode && Boolean(cookies.get(REVIEWER_COOKIE))`; presence only. |
| `redeem` | Runs the token policy with module config. | `string` -> `Promise<AccessResult>` | `redeemAccessToken` with `{token, expiresAt, maxUses}` and `accessState`. |
| `issueSession` | Signs and sets the session cookie. | `(Cookies, {expiresAt})` -> `boolean` | `path:'/'`, `httpOnly`, `secure`, `sameSite:'lax'`, remaining `maxAge`; false when signing fails, in which case no cookie is set. |
| `clearSession` | Deletes the session cookie. | `Cookies` -> `void` | Same path and attributes as `issueSession`. |
| `clearReviewerIdentity` | Deletes the reviewer cookie. | `Cookies` -> `void` | Only in reviewer mode; the API owns its authority, this clears the browser copy. |

Private helpers: `protectedSetting`, `fingerprint` (empty when there is no
secret) and `isSafeSupabaseUrl`.

## config.ts, expiry.ts and redirect.ts

Files:
[`config.ts`](../../../../apps/web/src/lib/auth/config.ts),
[`expiry.ts`](../../../../apps/web/src/lib/auth/expiry.ts),
[`redirect.ts`](../../../../apps/web/src/lib/auth/redirect.ts). All pure.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `PROTECTED_MODE_ERROR` | Exact error copy for a bad switch. | — | `DEVELOPMENT_PROTECTED must be exactly "true" or "false"`. |
| `parseProtectedMode` | Parses the gate switch. | `string \| null \| undefined` -> `boolean` | `'true'` -> true; `'false'`, unset or null -> false; anything else throws. |
| `parseAccountMode` | Parses the account switch with the same strictness. | `string \| null \| undefined` -> `boolean` | Throws `ACCOUNT_ACCESS_ENABLED must be exactly "true" or "false"`. |
| `isLocalOrigin` | Whether an ORIGIN is a developer machine. | `string \| undefined` -> `boolean` | Missing/empty is local; only `localhost`, `127.0.0.1` and `::1`; an unparseable value is not local. |
| `ACCESS_EXPIRY_ERROR` | Exact expiry error copy. | — | Names the required ISO-8601 UTC instant. |
| `resolveAccessExpiry` | Parses the absolute deadline. | `string \| null \| undefined` -> `number` | `Date.parse`; missing, empty or non-finite throws. There is no "days from now" fallback, so every boot resolves the same instant. |
| `safeNextPath` | Sanitises a post-login destination. | `string \| null \| undefined` -> `string` | Returns a same-origin absolute path or `/`. Rejects non-`/` starts, `//`, `/\`, any backslash, control characters and DEL, a URL that resolves off `https://sarjy.invalid`, a pathname that no longer starts with `/` or starts with `//`, and exactly `/logout`. Removes a `token` query parameter; keeps `search` and `hash`. |

## session.ts — the signed token session

File: [`apps/web/src/lib/auth/session.ts`](../../../../apps/web/src/lib/auth/session.ts).

Cookie `sarjy_review_session`. Wire format is four dot-separated fields,
`<nonce>.<issued_at>.<expires_at>.<hmac>`, with times as integer epoch seconds.
The HMAC-SHA256 input is
`review-session:v1:<nonce>.<issued>.<expires>.<fingerprint>`, where the
fingerprint is `HMAC(secret, "review-token:" + accessToken)` in base64url.
Rotating the access token therefore invalidates every outstanding cookie
without ever storing the token or an unkeyed hash of it.

`signSession` returns `null` when the secret or fingerprint is missing, the
expiry is non-finite, or the remaining lifetime is zero or negative; the nonce
is 18 random bytes by default and `maxAge` is whole seconds.

`verifySession` requires four parts, a nonce matching
`^[A-Za-z0-9_-]{1,128}$`, both times matching `^\d{1,12}$`, a 43-character
base64url signature, `issued_at <= now + 60 s`, `issued_at < expires_at`,
`expires_at > now`, `expires_at <= maxExpiresAt` (the absolute
`REVIEW_ACCESS_EXPIRES_AT`) and a constant-time HMAC match. Every mismatch is
"no session".

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `SESSION_COOKIE` | Cookie name. | — | `'sarjy_review_session'`. |
| `secureEqual` | Length-independent comparison. | `(left, right)` -> `boolean` | SHA-256 both sides, then `timingSafeEqual`, so comparison time does not reveal length. |
| `tokenFingerprint` | Keyed fingerprint of the access token. | `(token, secret)` -> `string` | Base64url HMAC-SHA256 of `review-token:<token>`. |
| `SignedSession` (interface) | Signed cookie plus its times. | — | `{token, expiresAt (ms), maxAge (s)}`. |
| `SignSessionOptions` (interface) | Inputs to signing. | — | `{fingerprint, expiresAt, now?, nonce?}`. |
| `signSession` | Builds a cookie value. | `(secret, options)` -> `SignedSession \| null` | `null` on missing configuration or a non-positive lifetime. |
| `VerifySessionOptions` (interface) | Inputs to verification. | — | `{fingerprint, maxExpiresAt, now?}`. |
| `verifySession` | Validates shape, times and signature. | `(token, secret, options)` -> `boolean` | Any failure is "no session"; no reason is exposed. |

Private constants: `MAC_CONTEXT`, `VERSION_FIELD`, `BASE64URL_SHA256`,
`EPOCH_SECONDS`, `NONCE_BYTES`, `CLOCK_SKEW_MS`; helpers `hmac`, `encode`,
`macInput`.

## access.ts and access-state.ts — the token policy and its counters

Files: [`access.ts`](../../../../apps/web/src/lib/auth/access.ts),
[`access-state.ts`](../../../../apps/web/src/lib/auth/access-state.ts).

`redeemAccessToken` checks, in this order:

1. candidate and configured token are non-empty and equal under `secureEqual`
   — else `invalid`;
2. the wall-clock expiry is finite and still ahead — else `expired` (checked
   before the counter, so an expired token never consumes a use);
3. `maxUses` is a positive integer — else `exhausted`;
4. the store redeems `tokenKey(candidate)`; a refusal is `exhausted` and a
   store throw is `unavailable`.

Every failure maps to the same page copy, so a visitor cannot tell invalid from
expired from exhausted.

`createAccessStateStore` is file-backed. The file is a JSON map from
`sha256(token)` to `{used: n}`; the raw token is never written. Calls are
serialised inside the store instance through a promise queue, and each write
creates a `0600` temporary file named with the process id and a random UUID and
then renames it over the real file, so concurrent exchanges cannot both take
the last use. A missing file starts at zero and logs one warning per store
instance; an unreadable or corrupt file logs an error and throws
`REVIEW_ACCESS_STATE_UNREADABLE`, refusing to consume a use (fail closed).

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `AccessConfig` (interface) | Policy configuration. | — | `{token, expiresAt (ms), maxUses}`. |
| `AccessFailure` (type) | Failure reasons. | — | `'invalid' \| 'expired' \| 'exhausted' \| 'unavailable'`. |
| `AccessResult` (type) | Policy result. | — | `{ok:true, expiresAt, remaining}` or `{ok:false, reason}`. |
| `RedeemAccessOptions` (interface) | Inputs to redemption. | — | `{candidate, config, store, now?}`. |
| `redeemAccessToken` | Runs the ordered checks and the store redeem. | `RedeemAccessOptions` -> `Promise<AccessResult>` | A store throw becomes `unavailable`, never a use. |
| `RedeemOutcome` (interface) | Store answer. | — | `{ok, remaining}`. |
| `AccessStateStore` (interface) | Store contract. | — | `{path, redeem(tokenKey, maxUses), uses(tokenKey)}`. |
| `tokenKey` | Hashes the token. | `string` -> `string` | Hex SHA-256. |
| `createAccessStateStore` | Builds the serialised store. | `{path, now?}` -> `AccessStateStore` | Fail-closed reads; temp-file-plus-rename writes; one missing-file warning. |

Private `isAccessState` validates that every record is a non-negative integer
`used`.

## rate-limit.ts — failure caps

File: [`apps/web/src/lib/auth/rate-limit.ts`](../../../../apps/web/src/lib/auth/rate-limit.ts).

Two layers: a high address budget bounds scanning volume, and a small
per-(address, token) bucket stops one address from hammering one token. Distinct
garbage tokens therefore cannot spend a valid token's allowance. Counters are
in memory, per process, and reset on restart. A fixed window starts at the first
failure and an expired entry is deleted on the next read.

`failureKey(request, socketAddress)` returns
`<socketAddress>|<first X-Forwarded-For>` when the header exists, else the
socket address, so one shared proxy socket is not one global bucket. The strict
adapter-node configuration is still `ADDRESS_HEADER` plus `XFF_DEPTH`.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `failureKey` | Keys a failure by client. | `(Request, socketAddress)` -> `string` | First forwarded address only. |
| `RateLimiter` (interface) | One fixed-window counter. | — | `blocked`, `fail`, `reset`. |
| `FailureTrackers` (interface) | Two-layer facade. | — | `blocked(address, tokenId)`, `fail(...)`, `reset(...)`. |
| `createFailureTrackers` | Builds both layers. | `{addressLimit?, tokenLimit?, windowMs?, now?}` -> `FailureTrackers` | Defaults 100 per address, 10 per (address, token), 15-minute window. `reset` clears only the token bucket. |
| `createRateLimiter` | Builds one fixed-window counter map. | `{limit?, windowMs?, now?}` -> `RateLimiter` | Defaults 10 and 15 minutes; injectable clock. |

## The token link and the door

Files:
[`routes/+layout.server.ts`](../../../../apps/web/src/routes/+layout.server.ts),
[`routes/+page.server.ts`](../../../../apps/web/src/routes/+page.server.ts),
[`EntryGate.svelte`](../../../../apps/web/src/lib/auth/EntryGate.svelte).

`+layout.server.ts` returns `{entry, error, blocked, next, protectedMode}` for
every page. It returns `entry: false` immediately when protection is off, when
accounts are on, or when reviewer mode is on and either the path is the reviewer
landing/exchange or the reviewer cookie is present. Otherwise:

- `next = safeNextPath(url.searchParams.get('next'))`;
- `authenticated = sessionIsValid(cookies)`;
- already authenticated: a `?token=` throws `303 next` without consuming a use;
  no token renders the app (`entry:false`);
- no token renders the door (`entry:true`);
- a token present: a blocked `(address, tokenId)` renders the door with
  `blocked:true`; otherwise `redeem(token)`. A failure other than `unavailable`
  counts against the cap. A success resets the per-token bucket; if
  `issueSession` fails the door renders a plain error, otherwise the load throws
  `303 next`.

`+page.server.ts` exports `actions.default`, the no-JavaScript form. It
redirects `303 /` unless protection is on and accounts are off, then reads
`token` and `next`. A blocked key returns `429`; an empty token counts a
failure and returns `400`; a redeem failure returns `400` (an `unavailable`
result does not spend the budget); a success resets the bucket, issues the
cookie and redirects `303 next`; an issue failure returns `400`. Every failure
returns `{error:true, blocked, next}`.

`EntryGate.svelte` is the visible door. Props `error?`, `blocked?` and `next?`
(default `/`). It renders a centred panel with one labelled token field
(`#access-token`), a Show/Hide button with `aria-pressed`, a `role="alert"`
error line and the hidden `next`. The error text is `GENERIC_ACCESS_ERROR`
unless `blocked`, when it is "Too many attempts. Try again shortly."
`lib/auth/messages.ts` holds `GENERIC_ACCESS_ERROR`. On mount the component
reads `#token=` from the fragment (which never reaches the server), decodes it,
replaces the URL so the fragment leaves history, fills the field and submits
the plain form. With JavaScript disabled the field is still usable and the form
posts to `+page.server.ts`.

`lib/auth/entry.css` styles the shared door and account surface: a radial
gradient over `--bg-app`, a blurred orb, a frosted panel, fields, buttons, the
password toggle and the error line, all from tokens, with 44 px controls.

## Reviewer invitations

Files: [`lib/auth/reviewer.ts`](../../../../apps/web/src/lib/auth/reviewer.ts),
[`lib/reviewer/invite.ts`](../../../../apps/web/src/lib/reviewer/invite.ts),
[`routes/review/+page.svelte`](../../../../apps/web/src/routes/review/+page.svelte).

`REVIEWER_ACCESS_ENABLED` enables reviewer mode only as the literal `true`.
The reviewer cookie is `sarjy_demo`, issued by the API through the proxy. The
web paths that stay open before any credential are `/review`, `/review/*` and
`/api/v1/reviewer/session`.

`/review` reads `#invitation=<43-char token>` on mount and calls
`openInvitation`. That function validates the prefix and token shape, replaces
the URL before any request (so the fragment does not linger in history or
`Referer`), POSTs `{invitation_token}` to `/api/v1/reviewer/session`, and calls
`onBoot` on any 2xx. Expired, revoked and exhausted invitations all return
`invalid` and render one "Invitation unavailable" screen; nothing reveals which
case it was. The proxy attaches `x-reviewer-source` to that endpoint, so the
API can rate-limit and audit the source, and it forwards the API's `Set-Cookie`
to the browser.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `REVIEWER_COOKIE` | Cookie name the API sets. | — | `'sarjy_demo'`. |
| `isReviewerMode` | Strict switch. | `string \| null \| undefined` -> `boolean` | Only the literal `'true'`. |
| `isReviewerPublicPath` | Paths open before credentials. | `string` -> `boolean` | `/review`, `/review/*`, `/api/v1/reviewer/session`. |
| `INVITATION_FRAGMENT_PREFIX` | Fragment prefix. | — | `'#invitation='`. |
| `INVITATION_TOKEN_PATTERN` | Token shape. | — | `^[A-Za-z0-9_-]{43}$`. |
| `readInvitationToken` | Reads the fragment. | `string` -> `string \| null` | `null` on a wrong prefix or shape. |
| `exchangeInvitation` | Posts the invitation. | `(fetcher, token)` -> `Promise<'ok' \| 'invalid'>` | `ok` on any 2xx; non-2xx and a throw are `invalid`. |
| `ExchangeResult` (type) | Exchange outcome. | — | `'ok' \| 'invalid'`. |
| `OpenInvitationOptions` (type) | Collaborators for the flow. | — | `{fetcher, history, pathname, onBoot}`. |
| `openInvitation` | Validates, scrubs the URL, exchanges and boots. | `(rawHash, options)` -> `Promise<ExchangeResult>` | `onBoot` only on success; all failures collapse to `invalid`. |

## Logout and the sign-out control

Files: [`routes/logout/+server.ts`](../../../../apps/web/src/routes/logout/+server.ts),
[`SignOut.svelte`](../../../../apps/web/src/lib/auth/SignOut.svelte),
[`signout.css`](../../../../apps/web/src/lib/auth/signout.css).

`GET` signs out in token/reviewer mode but in account mode answers `303 /`
without clearing anything: another site can make a browser follow a link, so
only the form signs out. `POST` always runs the shared logout: in account mode
it first calls `leaveAccount(cookies)`, then `clearSession` and
`clearReviewerIdentity`, and answers `303 /sign-in` (accounts) or `303 /` with
`no-store` and `no-referrer`.

`SignOut.svelte` is a `POST /logout` form containing one 44 px icon button with
`aria-label="Sign out"`. It imports `signout.css`, which makes the form
`display: contents` and draws a single tooltip from the accessible name on
hover/focus, with no native `title`.

## Invariants and gotchas

- Fail closed: an ambiguous switch, an unparseable absolute expiry, a missing
  token/secret, or a non-positive use cap throws at boot; a corrupt state file
  refuses to consume a use.
- An expired token is checked before the counter, so it never consumes a use.
- A storage outage (`unavailable`) never spends a failure-budget entry.
- A successful exchange clears only the per-token bucket, not the address
  budget.
- The session cookie is bound to the access token by the keyed fingerprint;
  rotating the token rejects every outstanding cookie, and a cookie whose
  expiry exceeds `REVIEW_ACCESS_EXPIRES_AT` is rejected even with a valid
  signature.
- `/api/` is **not** public in token/reviewer mode (it needs a session or the
  reviewer cookie) but **is** exempt in account mode, because the API
  authorises each call there. Same proxy, different edge rule.
- `GET /logout` signs out in token/reviewer mode and only redirects in account
  mode.
- `secure()` owns `cache-control: no-store` for HTML, redirects and
  session-issuing responses; a load must not set it again.
- Unprotected development adds no gate and no security headers.
- The reviewer edge check is presence only; the API rejects a revoked cookie on
  the first data call.

## Tests

- `apps/web/src/lib/auth/config.test.ts` — accepted values, ambiguous values,
  local and remote origins.
- `apps/web/src/lib/auth/expiry.test.ts` — the same absolute instant across
  boots; missing or invalid input fails.
- `apps/web/src/lib/auth/redirect.test.ts` — the `safeNextPath` table.
- `apps/web/src/lib/auth/reviewer.test.ts` — literal switch, public paths and
  cookie name.
- `apps/web/src/lib/auth/rate-limit.test.ts` — forwarded keys, window reset and
  the two layers.
- `apps/web/src/lib/auth/access.test.ts` — exactly N exchanges, one winner at
  the last use, persistent counters, fail-closed corruption, missing file,
  expiry-before-counter, wrong token.
- `apps/web/src/lib/auth/session.test.ts` — four-field round trip, tampering,
  expiry, future issue time, rotated token, absolute cap, timing-safe compare.
- `apps/web/src/lib/reviewer/invite.test.ts` — fragment parsing and exchange
  outcomes.
- `apps/web/test/auth.spec.ts`, `auth-expired.spec.ts` and `auth-prod.spec.ts`
  — end-to-end door, cookie and limit behaviour, described in
  [`tests-playwright.md`](tests-playwright.md).
