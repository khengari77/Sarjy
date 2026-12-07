# Accounts, sign-in pages and OAuth

Account mode is the only way into a protected deployment (it replaced the
shared token and reviewer invitations) and uses an API-owned account session. The web edge keeps one cookie (`sarjy_account`),
asks the API whether it is still valid before rendering a page, and posts
credentials or an OAuth code to the API over a server-only HTTP conversation.
This module group covers that conversation (`account.server.ts`), the pure
policy and copy (`account.ts`), the shared page load/action
(`accountEntry.server.ts`), the PKCE helpers (`oauth.ts`), the sign-in,
sign-up, provider and callback routes, and the `AccountForm` component.

## Where it sits

The modules are server-side except `AccountForm.svelte` and `account.css`.
`accountSession` runs for every non-public page request in account mode,
through `hooks.server.ts`, before the shell renders; that makes it part of the
path to the first paint, not to audio. The credential and OAuth exchanges happen only on
a form submit or a callback. No module here opens a database connection: the
Python API owns accounts, sessions and credentials.

## Policy and copy — account.ts

File: [`apps/web/src/lib/auth/account.ts`](../../../../apps/web/src/lib/auth/account.ts).
Pure policy: no environment and no network.

The cookie is `sarjy_account`. The only paths reachable without a session are
exactly `/sign-in`, `/sign-up`, `/auth/callback` and `/auth/<allowlisted
provider>`; a nested or trailing-slash variant is not public. A failure code
maps through a fixed copy table; an unknown or malformed code always becomes
`ACCOUNT_UNAVAILABLE`, so a server code never reaches the page. The OAuth
outcome map is `failed → ACCOUNT_OAUTH_FAILED`, `taken →
ACCOUNT_OAUTH_EMAIL_TAKEN`, `unavailable → ACCOUNT_SERVICE_UNAVAILABLE` and
`limit → ACCOUNT_ATTEMPT_LIMIT`; any other `?oauth=` value renders nothing.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `ACCOUNT_COOKIE` | Account session cookie name. | — | `'sarjy_account'`. |
| `AccountAction` (type) | The two entry actions. | — | `'sign-in' \| 'sign-up'`. |
| `IssuedSession` (interface) | A cookie the API issued. | — | `{token, maxAge}`. |
| `ACCOUNT_UNAVAILABLE` | Generic unavailable copy. | — | Used for every unknown code. |
| `isAccountPublicPath` | Public page allow-list. | `string` -> `boolean` | Exactly the entry pages, `/auth/callback` and an allowlisted provider. |
| `accountMessage` | Copy for a failure code. | `unknown` -> `string` | Known `ACCOUNT_*` code -> its copy; anything else -> `ACCOUNT_UNAVAILABLE`. |
| `oauthMessage` | Copy for an `?oauth=` outcome. | `unknown` -> `string` | Known outcome -> copy; anything else -> `''`. |
| `issuedSession` | Parses the API's `Set-Cookie` list. | `readonly string[]` -> `IssuedSession \| null` | Exactly one `sarjy_account=` cookie, a 43-character base64url value and a positive `Max-Age`; otherwise `null`. |

Private maps `MESSAGES`, `OAUTH_FAILURES`; regexes `ISSUED`, `MAX_AGE`,
`OAUTH_PATH`.

## account.server.ts — the conversation with the API

File: [`apps/web/src/lib/auth/account.server.ts`](../../../../apps/web/src/lib/auth/account.server.ts).

All calls use `new URL(path, API_INTERNAL_URL)`, send
`x-web-service-secret`, add `cookie: sarjy_account=<token>` when a token is
supplied, use `redirect: 'manual'` and an `AbortSignal.timeout`. The verify
timeout is 5 seconds; a credential submit gets 12 seconds, deliberately longer
than the API's own provider deadline.

`accountSession(cookies)` first drops any cookie value that is not exactly 43
base64url characters (`none`). With a token it calls
`GET /v1/auth/session` through `getWithRetry`, which retries once on a
connection error or a `502/503/504` and never on a timeout, discarding the
first body before the retry. A 2xx is `valid`, a `401` is `none`, and any other
status or thrown error is `unavailable` with one rate-limited diagnostic per
ten seconds (reason, status, name, code, attempts and elapsed milliseconds;
never the URL, headers, cookie or secret).

`exchange` POSTs JSON to an auth path with `x-client-source`, copies a
non-OK JSON `detail.code` back to the caller (default
`ACCOUNT_SERVICE_UNAVAILABLE`), and on success requires exactly one account
cookie, which the web server adopts with `path:'/'`, `httpOnly`, `secure`,
`sameSite:'lax'` and the API's `maxAge`. The response body is cancelled either
way.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `accountSession` | Validates and verifies the account cookie. | `Cookies` -> `Promise<'valid' \| 'none' \| 'unavailable'>` | One GET retry for a connection error or 502/503/504; a timeout is not retried. Not knowing is `unavailable`, which keeps the cookie. |
| `enterAccount` | Signs in or signs up. | `(action, {email, password}, {cookies, source})` -> `Promise<string \| null>` | POSTs `/v1/auth/sign-in` or `/v1/auth/sign-up`; returns the failure code or `null` after adopting the cookie. |
| `exchangeOAuthCode` | Finishes an OAuth sign-in. | `(code, verifier, {cookies, source})` -> `Promise<string \| null>` | POSTs `{code, code_verifier}` to `/v1/auth/oauth/exchange`; same adoption. |
| `leaveAccount` | Revokes and forgets the session. | `Cookies` -> `Promise<void>` | POSTs `/v1/auth/sign-out` (5 s) when a token exists, logs but does not fail on an unreachable API, and always deletes the cookie; the session then ends at its expiry. |

Private helpers: `call`, `getWithRetry`, `sessionToken`, `exchange`,
`warnUnavailable`, `errorName`, `errorCode`, `isTimeout`; constants
`VERIFY_TIMEOUT_MS`, `SUBMIT_TIMEOUT_MS`, `RETRYABLE_STATUSES`,
`UNAVAILABLE_LOG_INTERVAL_MS`.

## accountEntry.server.ts — the shared page load and action

File: [`apps/web/src/lib/auth/accountEntry.server.ts`](../../../../apps/web/src/lib/auth/accountEntry.server.ts).

`providers` is computed once at module load: `SUPABASE_URL ?
parseOAuthProviders(OAUTH_PROVIDERS) : []`. With no Supabase URL the provider
list is empty and the form offers no OAuth links.

`accountEntry(action)` returns a `load` and a `submit` bound to that action.

- `load` throws `404` when account mode is off. It computes
  `next = safeNextPath(url.searchParams.get('next'))` and
  `message = oauthMessage(url.searchParams.get('oauth'))`. A POST load (which
  runs again after a failed action) returns the data without redirecting,
  so the visitor sees the failure. Otherwise a `valid` API session throws
  `303 next`; anything else returns `{next, providers, message}`.
- `submit` throws `404` when account mode is off, reads `email`, `password`
  and `next` from the form, trims the email and sanitises `next`, and calls
  `enterAccount` with `getClientAddress()` as the source. Success throws
  `303 next`. A failure returns `fail(status, {message, email: email.slice(0,
  254), next})` with `429` for `ACCOUNT_ATTEMPT_LIMIT`, `503` for
  `ACCOUNT_SERVICE_UNAVAILABLE` and `400` otherwise. The password is never sent
  back to the page.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `accountEntry` | Builds the shared load/action pair. | `AccountAction` -> `{load, submit}` | `load` 404s when off and redirects a valid session; `submit` 404s when off and maps failure codes to 400/429/503. |

## oauth.ts — provider allowlist and PKCE

File: [`apps/web/src/lib/auth/oauth.ts`](../../../../apps/web/src/lib/auth/oauth.ts).
Pure: no environment and no network.

The allowlist is `google`, `apple`, `github`, `azure` (labelled "Microsoft")
and `facebook`. `parseOAuthProviders` trims and lowercases, drops empty
entries, keeps the first occurrence and throws on an unknown name, so a typo
fails boot instead of silently disabling a provider.

The PKCE cookies are `sarjy_oauth` (value `<provider>.<verifier>`) and
`sarjy_oauth_next`, both with `path:'/auth'`, `httpOnly`, `secure`,
`sameSite:'lax'` and a 600-second lifetime. `newVerifier` is the base64url
encoding of 32 random bytes (43 characters); `challengeFor` is the base64url
SHA-256 of the verifier (RFC 7636 S256). `authorizeUrl` builds
`<supabaseUrl>/auth/v1/authorize?provider=…&redirect_to=…&code_challenge=…&code_challenge_method=s256`
with trailing slashes collapsed. `parseOAuthCookie` accepts only an allowlisted
provider plus a verifier of 43–128 base64url characters.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `SUPPORTED_OAUTH_PROVIDERS` | The allowlist, in order. | — | `['google','apple','github','azure','facebook']`. |
| `OAuthProvider` (type) | Union of the allowlist. | — | — |
| `OAUTH_PROVIDER_LABELS` | Display names. | — | `azure` is "Microsoft". |
| `OAUTH_COOKIE` | PKCE cookie name. | — | `'sarjy_oauth'`. |
| `OAUTH_NEXT_COOKIE` | Destination cookie name. | — | `'sarjy_oauth_next'`. |
| `OAUTH_COOKIE_OPTIONS` | Cookie attributes. | — | Path `/auth`, httpOnly, secure, lax, 600 s. |
| `parseOAuthProviders` | Parses a comma-separated list. | `string \| null \| undefined` -> `OAuthProvider[]` | Unknown name throws; duplicates keep the first. |
| `newVerifier` | Fresh PKCE verifier. | — -> `string` | 32 random bytes as base64url. |
| `challengeFor` | S256 challenge. | `string` -> `Promise<string>` | Base64url SHA-256 without padding. |
| `authorizeUrl` | Builds the provider URL. | `{supabaseUrl, provider, redirectTo, challenge}` -> `string` | Trailing slashes on the base are removed. |
| `parseOAuthCookie` | Splits the PKCE cookie. | `string \| null \| undefined` -> `{provider, verifier} \| null` | Allowlisted provider and a 43–128 character verifier only. |

## Routes

### `/sign-in` and `/sign-up`

Files:
[`routes/sign-in/+page.server.ts`](../../../../apps/web/src/routes/sign-in/+page.server.ts),
[`routes/sign-in/+page.svelte`](../../../../apps/web/src/routes/sign-in/+page.svelte),
[`routes/sign-up/+page.server.ts`](../../../../apps/web/src/routes/sign-up/+page.server.ts),
[`routes/sign-up/+page.svelte`](../../../../apps/web/src/routes/sign-up/+page.svelte).

Both server files are three lines of wiring: `const entry =
accountEntry('sign-in' | 'sign-up')`, `load` delegates to `entry.load`, and
`actions.default` delegates to `entry.submit`. The page files render
`AccountForm` with `action`, `next` (form value first, then the load value),
`email` (form value first, else empty), `message` (form value first, then the
load value) and `providers`.

### `/auth/<provider>`

File: [`routes/auth/[provider]/+server.ts`](<../../../../apps/web/src/routes/auth/[provider]/+server.ts>).
The provider list is parsed at module load. `GET` answers `404` unless account
mode is on, the route parameter is allowlisted and `SUPABASE_URL` is set. It
creates a verifier and challenge, sets both PKCE cookies, computes the origin
as `(process.env.ORIGIN || url.origin)` with trailing slashes removed, and
answers a `303` to the Supabase authorize URL with `no-store`/`no-referrer`.
It does not call `redirect()` because that helper refuses another origin.

### `/auth/callback`

File: [`routes/auth/callback/+server.ts`](../../../../apps/web/src/routes/auth/callback/+server.ts).
`GET` answers `404` unless account mode is on. It reads the pending provider
and destination from the two cookies and clears both immediately, so the PKCE
material is single-use on every callback path. It then requires the absence of
an `error` parameter, a `code`, a parseable pending cookie and an allowlisted
provider; otherwise it redirects `303` to
`/sign-in?oauth=failed` (with `&next=…` when the destination is not `/`).
It exchanges the code and redirects `303 next` on success. Failures map
`ACCOUNT_ATTEMPT_LIMIT → limit`,
`ACCOUNT_SERVICE_UNAVAILABLE → unavailable`,
`ACCOUNT_OAUTH_EMAIL_TAKEN → taken`, everything else `failed`.

## AccountForm.svelte and account.css

File: [`apps/web/src/lib/auth/AccountForm.svelte`](../../../../apps/web/src/lib/auth/AccountForm.svelte).

Props: `action: AccountAction`, `next: string`, `email: string`,
`message: string`, `providers: OAuthProvider[]`. There are no custom events;
the `<form method="POST" use:enhance>` wrapper owns the pending state.

What it renders: a page title ("Sign in" or "Create your account"), a hidden
`next` field, a labelled email input (`type="email"`, `dir="ltr"`,
`maxlength="254"`), a labelled password input with a visibility
button (`aria-pressed`, `Eye`/`EyeOff`, stable accessible name "Show
password"), a sign-up hint ("At least 8 characters."), a
`role="alert"` error line, a submit button with `LogIn` that shows "Signing
in..." or "Creating account..." while enhanced, an optional OAuth list (one
link per provider to `/auth/<provider>?next=…` with `ProviderMark` and
"Continue with <label>"), and a switch link to the other entry page. The
`autocomplete` values differ for sign-in (`username`/`current-password`) and
sign-up (`email`/`new-password`). The title is `Sarjy — {title}` and the page is
`noindex`.

`lib/auth/account.css` styles the account title, hint and switch text, the
"or" divider, the provider list and links, and the divider spacing.
`entry.css` supplies the shared background, panel, field, button, toggle and
error styles.

## Account reset — `lib/account/`

The last block of the settings drawer (`ResetAccountSection.svelte`, rendered by
`AppRightDrawer.svelte` after `VoiceSettings` and `ToneSetting`), headed "Account" since U3. Owner, 2 Dec: a full reset
with a confirmation that makes the account new again.

| File / symbol | What it does |
|---|---|
| `reset.ts` `RESET_CONFIRMATION` | `'RESET'`, the typed confirmation the API requires. |
| `reset.ts` `resetErrorText` (`resetErrorText(code)`) | `CALL_ACTIVE` → "End the call first, then reset."; anything else → "The reset did not go through. Nothing was deleted; try again." |
| `reset.ts` `resetAccount()` | `POST /api/v1/account/reset` with `{confirm: 'RESET'}` (an empty 204 body is success); resolves to `''` or the error text, never throws. |
| `ResetAccountSection.svelte` | The "Account" heading, the usage meter (moved here from `VoiceSettings` in U3: `loadUsage()` on each mount, rendered only when the window is enabled, "You're close to your limit." at 80% or more), one line on what a reset deletes and that the user stays signed in, and a danger button (the global `.danger-button`) that opens the dialog. Its `.reset-setting` wrapper has the same inset as Tone and the voice settings, so the Settings groups line up. The button is disabled during a call ("End the call first."). On success the page reloads: empty history, default settings, a new conversation. |
| `ResetAccountDialog.svelte` | Portalled modal like `DeleteMemoryDialog`: Cancel takes focus, Escape cancels unless busy, Tab is trapped, the error is a `role="alert"` line, the action reads "Resetting…" while in flight. |

Tests: `src/lib/account/reset.test.ts` (the typed confirmation posted once;
409 and network failures explained without throwing).

Files: [`apps/web/src/lib/account/reset.ts`](../../../../apps/web/src/lib/account/reset.ts),
[`apps/web/src/lib/account/ResetAccountSection.svelte`](../../../../apps/web/src/lib/account/ResetAccountSection.svelte),
[`apps/web/src/lib/account/ResetAccountDialog.svelte`](../../../../apps/web/src/lib/account/ResetAccountDialog.svelte).

## Invariants and gotchas

- Account mode and protected mode require each other, plus a web-service
  secret and `ADDRESS_HEADER`; boot fails otherwise (`ACCOUNT_ACCESS_CONFIGURATION_INVALID`,
  `ACCOUNT_ACCESS_REQUIRES_ADDRESS_HEADER`). Without `ADDRESS_HEADER` every
  visitor would look like the proxy and could spend everyone's attempts.
- The API session is checked on every page request; there is no edge cache.
  `/api/` deliberately skips that check because the API authorises each call.
- A malformed account cookie is not forwarded to the API at all.
- A successful exchange must carry exactly one account cookie; zero or two is
  `ACCOUNT_SERVICE_UNAVAILABLE`.
- The web server sets the adopted cookie itself with `path: '/'`, never by
  copying arbitrary attributes from the API.
- `load` must not redirect after a POST; otherwise a failed submit would look
  like a successful sign-in for whoever was already signed in.
- The password is never returned in action data; only the email (capped at 254
  characters) and the destination.
- The PKCE cookies are path-scoped to `/auth`, single-use, and cleared before
  the code exchange, so replaying a callback cannot reuse a verifier.
- `leaveAccount` deletes the cookie even when the API is unreachable; the
  server-side session then ends at its expiry.
- `parseOAuthProviders` fails boot on an unknown name rather than dropping it.

## Tests

- `apps/web/src/lib/auth/account.test.ts` — public paths for every provider,
  unknown-code suppression, OAuth outcome mapping, the one-cookie rule and the
  strict account switch.
- `apps/web/src/lib/auth/account.server.test.ts` — one connection retry, no
  retry for timeout/401/500, `unavailable` after two failures, rate-limited
  diagnostics and full redaction, and survival when an error's `name` or
  `cause` getter throws.
- `apps/web/src/lib/auth/oauth.test.ts` — provider order/trim/lowercase/dedupe,
  empty list, unknown name, the RFC 7636 S256 vector, verifier shape, authorize
  URL and trailing slash, cookie allowlist and attributes.
- `apps/web/src/lib/auth/config.test.ts` and `redirect.test.ts` — the switches
  and the `next` sanitiser used by the entry pages.
- `apps/web/test/account-form.spec.ts` — the rendered form's title, pending
  state, password toggle and touch target, described in
  [`tests-playwright.md`](tests-playwright.md).
