# Web shell, auth and the SvelteKit edge

This area is the frame around Sarjy's browser app: the SvelteKit routes that
serve pages, the request gate in `hooks.server.ts`, the three ways a visitor is
admitted (a shared access token, a reviewer invitation, or an account), the
`/api/*` proxy that is the only door from the browser to the Python API, the
application shell with its drawers and dialogs, the theme and design-token
system, the daily Wordle client, and the build and test configuration of
`apps/web`. Nothing here stores or scores user data: accounts, reviewer
sessions and the Wordle puzzle are owned by the API and reached over HTTP, and
the one piece of local server state is the reviewer use-counter file.

## Where it sits

The proxy is on the call-start path. A voice call begins with
`POST /api/v1/voice/sessions` from the browser, which the proxy forwards with a
45-second deadline; the other API calls use a 15-second deadline. A proxy
failure therefore delays or blocks the first audio of a call. Page loads and
the shell are on the path to the first paint, not to audio, and the theme and
Wordle modules never touch the voice session. No module in this area opens a
database connection or reads a table.

Sibling areas: browser voice and chat in
[`../voice-and-chat/README.md`](../voice-and-chat/README.md), and memory,
context and history in
[`../memory-and-context/README.md`](../memory-and-context/README.md).
`proxyFetch` is documented in depth in
[`../voice-and-chat/proxy-fetch.md`](../voice-and-chat/proxy-fetch.md); this
area covers how the proxy route uses it.

## A request, browser to internal API

Pages and data take different paths.

A **page** request (for example `/`) passes the gate in
[`hooks.server.ts`](../../../../apps/web/src/hooks.server.ts), then the root
load in
[`routes/+layout.server.ts`](../../../../apps/web/src/routes/+layout.server.ts),
then the page component. In unprotected development the gate returns
`resolve(event)` immediately. In token/reviewer mode a page needs a valid
signed session cookie (or, in reviewer mode, the API-issued reviewer cookie)
before the shell renders; otherwise the visitor sees the token door, or a
`303` redirect to `/?next=…`. In account mode the gate asks the API about the
account cookie for every non-public page request and answers `503` when it cannot tell,
rather than pretending the visitor is signed out.

A **data** request goes to `/api/<upstream path>`, served by
[`routes/api/[...path]/+server.ts`](<../../../../apps/web/src/routes/api/[...path]/+server.ts>).
The browser never calls the Python API directly. The route:

1. accepts only `GET`, `POST`, `PUT` and `DELETE` (anything else is `405`);
2. requires `Origin` to equal the request's own origin for every non-GET
   method (`403` with `INVALID_ORIGIN` otherwise) and exempts `GET`;
3. resolves the decoded route parameter against `API_INTERNAL_URL` with
   `resolveProxyTarget`, which enforces a `/v1/` prefix, forbids `..`, `//`,
   backslashes and control characters, rejects a segment that is not
   `[A-Za-z0-9._~-]+`, and refuses a path that still changes after four
   decoding layers (`404` when unsafe);
4. copies the browser's query string and builds a fresh header set: the
   web-service secret when configured, `x-reviewer-source` only for the
   reviewer-session and `/v1/auth/*` endpoints, and from the client only
   `content-type`, `cookie` and `idempotency-key` — `authorization`,
   `x-agent-secret` and every custom header are dropped;
5. reads the body as an `ArrayBuffer` for `POST`/`PUT` only (never for
   `DELETE`), so a retry can resend identical bytes;
6. calls `proxyFetch` with a deadline from `proxyTimeoutMs`;
7. forwards the upstream status, its `content-type` (defaulting to JSON), every
   `set-cookie`, and an unconditional `cache-control: no-store`;
8. turns any thrown error, including a timeout, into `503` with
   `{"detail":{"code":"API_UNAVAILABLE"}}`.

`proxyFetch` retries only requests the API can repeat: GET and DELETE, plus an
exact allow-list of idempotent POSTs (memory hide/unhide, voice session end,
intro-complete, change undo). It makes at most three attempts inside one shared
deadline, retries a thrown connection error or a `502/503/504`, never retries a
timeout, and logs at most one de-identified warning every ten seconds.

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant H as hooks.server.ts
  participant P as Proxy route
  participant F as proxyFetch
  participant A as Internal API
  B->>H: GET /api/v1/conversations?limit=20
  H->>H: gate (token mode needs a session, account mode exempts /api/)
  H->>P: resolve(event)
  P->>P: method gate, origin gate, resolveProxyTarget
  P->>P: copy query, allow-list headers, read body for POST/PUT
  P->>F: url, method, headers, ArrayBuffer, timeoutMs
  F->>A: fetch (redirect manual, AbortSignal.timeout)
  A-->>F: 502/503/504 or connection error
  F->>F: retry while repeatable and at least 1s of the deadline remains
  A-->>F: final response
  F-->>P: Response
  P-->>B: status, content-type, set-cookie, cache-control no-store
  Note over P,B: a thrown error becomes 503 API_UNAVAILABLE
```

## Sign-in and sessions

Three mutually exclusive modes are chosen by environment:

| mode | switch | who authorises |
| --- | --- | --- |
| unprotected (development default) | `DEVELOPMENT_PROTECTED` unset or `false` | nobody; the gate is bypassed |
| shared token, optionally with reviewer invitations | `DEVELOPMENT_PROTECTED=true`, `ACCOUNT_ACCESS_ENABLED` not true | the web edge for pages (signed cookie), the API for every `/v1/*` call |
| accounts | `DEVELOPMENT_PROTECTED=true`, `ACCOUNT_ACCESS_ENABLED=true` | the API, through `/v1/auth/session` for pages and for every `/v1/*` call |

A misconfigured switch fails boot: `parseProtectedMode`/`parseAccountMode`
treat `true` as on and `false`, unset or null as off, and throw on any other
value; `assertAccessConfigured` is called at module load of `hooks.server.ts`.

**The token door.** A visitor opens `/?token=…`; the root load
`+layout.server.ts` validates the `next` destination with `safeNextPath`,
redeems the token through `redeemAccessToken` (constant-time comparison, then
the absolute expiry, then a file-backed use counter), and on success sets
`sarjy_review_session` and answers `303 next`. The cookie is a signed
`<nonce>.<issued>.<expires>.<hmac>` value; the HMAC includes a keyed
fingerprint of the access token, so rotating the token invalidates every
outstanding cookie. A wrong, expired or exhausted token renders the same
generic message, and a per-address and per-(address, token) failure cap stops
volume guessing. A token typed into the door posts to
`routes/+page.server.ts`, which runs the same policy; that form is what keeps
the door working with JavaScript disabled.

**Reviewer invitations.** With `REVIEWER_ACCESS_ENABLED=true`, `/review`
reads a 43-character token from the URL fragment, POSTs it to
`/api/v1/reviewer/session` through the proxy, and the API sets `sarjy_demo`.
The edge accepts the presence of that cookie as enough to show the shell; the
API still authorises every data call.

**Accounts.** `/sign-in` and `/sign-up` share
`accountEntry.server.ts`. A load checks the API session (one retry for a GET)
and redirects an already-signed-in visitor; a form action posts the credentials
through `enterAccount`, adopts the single `sarjy_account` cookie the API issues,
and redirects. OAuth uses PKCE: `/auth/<provider>` mints a verifier and
challenge and answers a `303` to the Supabase authorize URL, and
`/auth/callback` reads the single-use cookies, exchanges the code, and maps
failures to `?oauth=` copy on the sign-in page.

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant H as hooks.server.ts
  participant L as Page load
  participant API as Internal API
  Note over B,API: Shared access token
  B->>H: GET /?token=... (or POST the door form)
  H->>L: protected token mode, session invalid
  L->>L: safeNextPath(next), redeem(token), failure cap
  L->>L: issueSession (signed cookie)
  L-->>B: 303 next + Set-Cookie sarjy_review_session
  Note over B,API: Account sign-in
  B->>H: GET /sign-in
  H->>H: isAccountPublicPath, no account check
  H->>L: resolve
  L->>API: accountSession calls GET /v1/auth/session (only if a cookie is present)
  API-->>L: 401 none / 2xx valid / otherwise unavailable
  B->>H: POST /sign-in (email, password, next)
  H->>L: accountEntry.submit
  L->>API: POST /v1/auth/sign-in (web-service secret, x-reviewer-source)
  API-->>L: Set-Cookie sarjy_account
  L->>L: adopt one cookie, httpOnly, secure, lax
  L-->>B: 303 next
```

## The app shell

`routes/+page.svelte` is the only page that mounts
[`AppShell.svelte`](../../../../apps/web/src/lib/ui/AppShell.svelte). The shell
is a three-column row: the left rail (brand and history), the main column (a
68 px topbar, the stage, the always-reachable control strip, and a never-inert
portal region for stage dialogs), and the right rail (Settings and Transcript
tabs). Above 1200 px the rails are docked complementary regions; below that
they become overlay drawers with a scrim, a `role="dialog"` aside, background
`inert`, a Tab trap that also includes the control strip, and focus restore to
the control that opened the drawer.

The shell owns modal precedence. A stage dialog or the Memory popup makes the
topbar and stage body inert; the control strip stays reachable for every case
except a stage dialog or the Memory popup, so Mute and End keep working while a
drawer is open. Escape closes only an overlay drawer; Escape in the stage or in
Wordle is left to that dialog.

## Theming and design tokens

The theme is a per-browser preference (`system`, `light`, `dark`) in
`localStorage['sarjy-theme']`. `theme.ts` holds the pure mapping,
`themeSession.svelte.ts` owns the runes state, storage and OS subscription, and
`ThemeSwitch.svelte` is the header segmented control; selecting the mode that
is already the explicit preference returns to `system`.

Colours, spacing, radii, type and motion come from
[`tokens.css`](../../../../apps/web/src/lib/ui/tokens.css). The named colour
tokens are `--bg-app`, `--bg-sidebar`, `--surface-elevated`, `--surface-raised`,
`--surface-hover`, `--text-primary`, `--text-muted`, `--border-subtle`,
`--accent`, `--on-accent`, `--accent-hover`, `--accent-text`, `--focus-ring`,
`--status-success`, `--status-error`, `--status-success-text`,
`--status-error-text`, `--wordle-correct-bg`, `--wordle-correct-text`,
`--wordle-present-bg`, `--wordle-present-text`, the eight orb phase colours
(`--orb-idle`, `--orb-listening`, `--orb-thinking`, `--orb-speaking`,
`--orb-memory`, `--orb-confirmation`, `--orb-error`, `--orb-offline`), the six
Living Cloud palette slots `--orb-palette-1`…`--orb-palette-6`, and
`--orb-amber`. Non-colour tokens cover radii, control and tap sizes, the
spacing scale, rail and stage widths, the header height, orb diameters, the
type scale, the UI font stack and the two transition durations. The full table
with each role is in [`theming-and-tokens.md`](theming-and-tokens.md).

`app.html` applies the saved theme before first paint with an inline script and
stamps `data-theme` and `data-theme-preference` on `<html>`; SSR emits no theme
attributes, and the CSS fallback is dark.

## The Playwright suite

Playwright is split by the environment each behaviour needs. The default
`playwright.config.ts` starts a real API on 8000 and the Vite dev server on
4173, and runs everything except the four gate specs. `playwright.auth.config.ts`
(4176), `playwright.auth-expired.config.ts` (4178),
`playwright.auth-prod.config.ts` (4181, built adapter-node output) and
`playwright.account.config.ts` (4179, accounts on, API deliberately
unreachable) each start their own server and run one spec.
`playwright.proxy.config.ts` (4175) and `playwright.deadline.config.ts` (4174)
use the Python `scripts/fake_api.py`, one with no delay and one with a
20-second delay. `playwright.recording.config.ts` spreads the default suite,
turns video on at 1280×800 and runs on 4180. The auth, auth-expired, auth-prod
and account configs set `workers: 1`; the auth, account and proxy servers are
never reused. Tests are in [`tests-playwright.md`](tests-playwright.md).

## Files

Paths are relative to the repository root. Every file named here is part of
this area; adjacent web modules are referenced from the module pages.

### Entry files and top-level `lib`

| file | role |
| --- | --- |
| [`apps/web/src/app.html`](../../../../apps/web/src/app.html) | HTML shell, viewport and theme-color metas, pre-paint theme script. |
| [`apps/web/src/app.css`](../../../../apps/web/src/app.css) | Global stylesheet: Tailwind, tokens, viewport lock, skip link, `sr-only`. |
| [`apps/web/src/env.ts`](../../../../apps/web/src/env.ts) | `variables`: the server env schema registry. |
| [`apps/web/src/hooks.server.ts`](../../../../apps/web/src/hooks.server.ts) | `handle`: the request gate and security headers for all three modes. |
| [`apps/web/src/lib/api.ts`](../../../../apps/web/src/lib/api.ts) | `request<T>`: the browser's JSON client for `/api/v1/`. |
| [`apps/web/src/lib/preferences.ts`](../../../../apps/web/src/lib/preferences.ts) | `storeCaptions`, `storeLanguage`: display preferences in `localStorage`. |
| [`apps/web/src/lib/storage.ts`](../../../../apps/web/src/lib/storage.ts) | `browserStorage`: a local-storage wrapper whose operations cannot throw. |
| [`apps/web/src/lib/proxy-deadline.ts`](../../../../apps/web/src/lib/proxy-deadline.ts) | `proxyTimeoutMs`: 15 s normally, 45 s for session creation. |
| [`apps/web/src/lib/proxy-path.ts`](../../../../apps/web/src/lib/proxy-path.ts) | `decodeProxyPath`, `resolveProxyTarget`: path allow-list and upstream URL. |
| [`apps/web/src/lib/proxyFetch.ts`](../../../../apps/web/src/lib/proxyFetch.ts) | `proxyFetch`: bounded retries and one deadline per upstream request. |

### `lib/auth`

| file | role |
| --- | --- |
| [`access.ts`](../../../../apps/web/src/lib/auth/access.ts) | `redeemAccessToken`: validation, expiry and counter order. |
| [`access-state.ts`](../../../../apps/web/src/lib/auth/access-state.ts) | `createAccessStateStore`: file-backed use counters keyed by token hash. |
| [`account.ts`](../../../../apps/web/src/lib/auth/account.ts) | `ACCOUNT_COOKIE`, account-public paths, failure copy, `issuedSession`. |
| [`account.server.ts`](../../../../apps/web/src/lib/auth/account.server.ts) | `accountSession`, `enterAccount`, `exchangeOAuthCode`, `leaveAccount`. |
| [`accountEntry.server.ts`](../../../../apps/web/src/lib/auth/accountEntry.server.ts) | `accountEntry`: the shared load/action for sign-in and sign-up. |
| [`config.ts`](../../../../apps/web/src/lib/auth/config.ts) | `parseProtectedMode`, `parseAccountMode`, `isLocalOrigin`. |
| [`entry.css`](../../../../apps/web/src/lib/auth/entry.css) | Shared door/account background, panel, field and error styles. |
| [`EntryGate.svelte`](../../../../apps/web/src/lib/auth/EntryGate.svelte) | The token door form and `#token=` handling. |
| [`expiry.ts`](../../../../apps/web/src/lib/auth/expiry.ts) | `resolveAccessExpiry`: absolute deadline parsing. |
| [`guard.server.ts`](../../../../apps/web/src/lib/auth/guard.server.ts) | Env wiring, boot assertions, cookie issue/verify/clear. |
| [`messages.ts`](../../../../apps/web/src/lib/auth/messages.ts) | `GENERIC_ACCESS_ERROR`, the single door failure copy. |
| [`oauth.ts`](../../../../apps/web/src/lib/auth/oauth.ts) | Provider allowlist, PKCE material, authorize URL, cookie parse. |
| [`rate-limit.ts`](../../../../apps/web/src/lib/auth/rate-limit.ts) | `failureKey`, `createFailureTrackers`, `createRateLimiter`. |
| [`redirect.ts`](../../../../apps/web/src/lib/auth/redirect.ts) | `safeNextPath`: same-origin post-login destinations only. |
| [`reviewer.ts`](../../../../apps/web/src/lib/auth/reviewer.ts) | `REVIEWER_COOKIE`, `isReviewerMode`, `isReviewerPublicPath`. |
| [`session.ts`](../../../../apps/web/src/lib/auth/session.ts) | Signed session format, `signSession`, `verifySession`, `secureEqual`. |
| [`AccountForm.svelte`](../../../../apps/web/src/lib/auth/AccountForm.svelte) | Sign-in/sign-up form, password toggle and OAuth links. |
| [`account.css`](../../../../apps/web/src/lib/auth/account.css) | Account title, hint, switch and provider-list styling. |
| [`SignOut.svelte`](../../../../apps/web/src/lib/auth/SignOut.svelte) | The header sign-out form posting to `/logout`. |
| [`signout.css`](../../../../apps/web/src/lib/auth/signout.css) | Icon-only sign-out button and its single tooltip. |

### Reviewer invite and Wordle

| file | role |
| --- | --- |
| [`apps/web/src/lib/reviewer/invite.ts`](../../../../apps/web/src/lib/reviewer/invite.ts) | `openInvitation` and the fragment-token exchange for `/review`. |
| [`wordle.md`](wordle.md) | Module page for `apps/web/src/lib/wordle/` with every file and symbol. |

### `lib/ui`

| file | role |
| --- | --- |
| [`AppShell.svelte`](../../../../apps/web/src/lib/ui/AppShell.svelte) | The three-column shell, drawer/modal ownership and focus handling. |
| [`AppRightDrawer.svelte`](../../../../apps/web/src/lib/ui/AppRightDrawer.svelte) | Adapter that fills `RightDrawer` with the chat panels. |
| [`RightDrawer.svelte`](../../../../apps/web/src/lib/ui/RightDrawer.svelte) | Settings/Transcript tablist and panels. |
| [`DrawerCloseButton.svelte`](../../../../apps/web/src/lib/ui/DrawerCloseButton.svelte) | 44 px close control using the shell's close context. |
| [`ThemeSwitch.svelte`](../../../../apps/web/src/lib/ui/ThemeSwitch.svelte) | Header light/dark segmented control. |
| [`dockGeometry.ts`](../../../../apps/web/src/lib/ui/dockGeometry.ts) | `observeDockGeometry`, `publishDockGeometry`: toast geometry vars. |
| [`drawerCloseContext.ts`](../../../../apps/web/src/lib/ui/drawerCloseContext.ts) | `DRAWER_CLOSE_CONTEXT`, `ClosePanel`. |
| [`drawerFocus.ts`](../../../../apps/web/src/lib/ui/drawerFocus.ts) | `focusableWithin`, `firstFocusable`, `wrapTab`. |
| [`drawerSession.svelte.ts`](../../../../apps/web/src/lib/ui/drawerSession.svelte.ts) | `createDrawerSession`: focus, Tab, breakpoint and handoff rules. |
| [`revealTranscript.ts`](../../../../apps/web/src/lib/ui/revealTranscript.ts) | `revealTranscript`: open the Transcript tab and focus it. |
| [`shellTypes.ts`](../../../../apps/web/src/lib/ui/shellTypes.ts) | `ShellProps`. |
| [`theme.ts`](../../../../apps/web/src/lib/ui/theme.ts) | Theme preference types, resolution, storage and attribute helpers. |
| [`themeSession.svelte.ts`](../../../../apps/web/src/lib/ui/themeSession.svelte.ts) | `createThemeSession`, `ThemeSession`, `ThemeControl`. |
| [`tokens.css`](../../../../apps/web/src/lib/ui/tokens.css) | The design tokens and global element/focus rules. |
| [`shell.css`](../../../../apps/web/src/lib/ui/shell.css) | Shell layout, drawers, scrim, z-order and breakpoints. |
| [`icons/Eye.svelte`](../../../../apps/web/src/lib/ui/icons/Eye.svelte) | Password-visible glyph. |
| [`icons/EyeOff.svelte`](../../../../apps/web/src/lib/ui/icons/EyeOff.svelte) | Password-hidden glyph. |
| [`icons/LogIn.svelte`](../../../../apps/web/src/lib/ui/icons/LogIn.svelte) | Submit glyph for the account form. |
| [`icons/LogOut.svelte`](../../../../apps/web/src/lib/ui/icons/LogOut.svelte) | Sign-out glyph. |
| [`icons/ProviderMark.svelte`](../../../../apps/web/src/lib/ui/icons/ProviderMark.svelte) | OAuth provider mark, prop `provider`. |
| [`icons/Mic.svelte`](../../../../apps/web/src/lib/ui/icons/Mic.svelte) | Microphone glyph for the call controls. |
| [`icons/MicOff.svelte`](../../../../apps/web/src/lib/ui/icons/MicOff.svelte) | Muted-microphone glyph. |
| [`icons/HangUp.svelte`](../../../../apps/web/src/lib/ui/icons/HangUp.svelte) | End-call glyph. |
| [`icons/Stop.svelte`](../../../../apps/web/src/lib/ui/icons/Stop.svelte) | Stop glyph. |

### `lib/wordle`

| file | role |
| --- | --- |
| [`wordleApi.ts`](../../../../apps/web/src/lib/wordle/wordleApi.ts) | Client and normalisers for the daily puzzle. |
| [`wordleState.ts`](../../../../apps/web/src/lib/wordle/wordleState.ts) | Board, keyboard, labels, copy, dates and countdown. |
| [`wordleCommands.ts`](../../../../apps/web/src/lib/wordle/wordleCommands.ts) | Deterministic parser for spoken commands. |
| [`wordleGamePort.ts`](../../../../apps/web/src/lib/wordle/wordleGamePort.ts) | Shared state and the rune-free port. |
| [`wordleGameApply.ts`](../../../../apps/web/src/lib/wordle/wordleGameApply.ts) | `remainingFor`, `statusLineFor`, `applyToday`, `applyResult`. |
| [`wordleGameReset.ts`](../../../../apps/web/src/lib/wordle/wordleGameReset.ts) | `resetGame`, `refreshGame`. |
| [`wordleGame.svelte.ts`](../../../../apps/web/src/lib/wordle/wordleGame.svelte.ts) | `createWordleGame`: the one runes game object. |
| [`wordleVoice.ts`](../../../../apps/web/src/lib/wordle/wordleVoice.ts) | Finalized-transcript adapter and spoken confirmations. |
| [`wordleActive.ts`](../../../../apps/web/src/lib/wordle/wordleActive.ts) | `wordle.active`/`wordle.pending` sync and tool events. |
| [`wordleOpen.svelte.ts`](../../../../apps/web/src/lib/wordle/wordleOpen.svelte.ts) | Cross-component open request, opener and dialog flag. |
| [`wordleVoiceSupport.ts`](../../../../apps/web/src/lib/wordle/wordleVoiceSupport.ts) | Test-only fake game and transcript helpers. |
| [`wordle.css`](../../../../apps/web/src/lib/wordle/wordle.css) | Backdrop, stage, tiles, keyboard, stats and motion rules. |
| [`WordleLauncher.svelte`](../../../../apps/web/src/lib/wordle/WordleLauncher.svelte) | Owns the game and voice adapter; portals the stage. |
| [`WordleStage.svelte`](../../../../apps/web/src/lib/wordle/WordleStage.svelte) | The dialog: header, board, keyboard, stats, keys and focus. |
| [`WordleHeader.svelte`](../../../../apps/web/src/lib/wordle/WordleHeader.svelte) | Date, countdown, reset and close. |
| [`WordleBoard.svelte`](../../../../apps/web/src/lib/wordle/WordleBoard.svelte) | Six-by-five ARIA grid. |
| [`WordleKeyboard.svelte`](../../../../apps/web/src/lib/wordle/WordleKeyboard.svelte) | On-screen keys with marks and labels. |
| [`WordleStats.svelte`](../../../../apps/web/src/lib/wordle/WordleStats.svelte) | Played/Won/Streak/Best or unavailable. |
| [`WordleStatus.svelte`](../../../../apps/web/src/lib/wordle/WordleStatus.svelte) | Status line or terminal result. |
| [`WordlePanel.svelte`](../../../../apps/web/src/lib/wordle/WordlePanel.svelte) | Loading or alert panel with Retry. |
| [`WordleResetConfirm.svelte`](../../../../apps/web/src/lib/wordle/WordleResetConfirm.svelte) | Alert dialog for the reset question. |
| [`WordleEntry.svelte`](../../../../apps/web/src/lib/wordle/WordleEntry.svelte) | The rail's "Daily Wordle" button. |

### Routes

| file | role |
| --- | --- |
| [`routes/+layout.server.ts`](../../../../apps/web/src/routes/+layout.server.ts) | `load`: entry decision and the `?token=` exchange. |
| [`routes/+layout.svelte`](../../../../apps/web/src/routes/+layout.svelte) | Chooses `EntryGate` or the page, adds the skip link and description. |
| [`routes/+page.server.ts`](../../../../apps/web/src/routes/+page.server.ts) | `actions.default`: the no-JavaScript token form. |
| [`routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte) | The studio page that binds every shell snippet. |
| [`routes/api/[...path]/+server.ts`](<../../../../apps/web/src/routes/api/[...path]/+server.ts>) | `GET`/`POST`/`PUT`/`DELETE`: the API proxy. |
| [`routes/auth/[provider]/+server.ts`](<../../../../apps/web/src/routes/auth/[provider]/+server.ts>) | Starts OAuth: PKCE cookies and the authorize redirect. |
| [`routes/auth/callback/+server.ts`](../../../../apps/web/src/routes/auth/callback/+server.ts) | Finishes OAuth: single-use cookies and code exchange. |
| [`routes/healthz/+server.ts`](../../../../apps/web/src/routes/healthz/+server.ts) | `GET` readiness JSON. |
| [`routes/logout/+server.ts`](../../../../apps/web/src/routes/logout/+server.ts) | `GET`/`POST` sign-out. |
| [`routes/review/+page.svelte`](../../../../apps/web/src/routes/review/+page.svelte) | Exchanges an invitation fragment and boots the app. |
| [`routes/sign-in/+page.server.ts`](../../../../apps/web/src/routes/sign-in/+page.server.ts) | Sign-in `load` and `actions` from `accountEntry`. |
| [`routes/sign-in/+page.svelte`](../../../../apps/web/src/routes/sign-in/+page.svelte) | Renders `AccountForm` for sign-in. |
| [`routes/sign-up/+page.server.ts`](../../../../apps/web/src/routes/sign-up/+page.server.ts) | Sign-up `load` and `actions` from `accountEntry`. |
| [`routes/sign-up/+page.svelte`](../../../../apps/web/src/routes/sign-up/+page.svelte) | Renders `AccountForm` for sign-up. |

### Build, test and config

| file | role |
| --- | --- |
| [`apps/web/package.json`](../../../../apps/web/package.json) | Scripts and dependency names. |
| [`apps/web/vite.config.ts`](../../../../apps/web/vite.config.ts) | Tailwind plugin plus SvelteKit with `adapter-node`. |
| [`apps/web/vitest.config.ts`](../../../../apps/web/vitest.config.ts) | Svelte plugin, Node environment, `src/**/*.test.ts`. |
| [`apps/web/tsconfig.json`](../../../../apps/web/tsconfig.json) | Strict TypeScript, bundler resolution, includes `src` and `test`. |
| [`apps/web/eslint.config.js`](../../../../apps/web/eslint.config.js) | Flat ESLint config and the 250-line file cap. |
| [`apps/web/server.js`](../../../../apps/web/server.js) | Binds the adapter-node handler. |
| [`apps/web/.prettierrc`](../../../../apps/web/.prettierrc) | Prettier: single quotes, 120 columns, Svelte plugin. |
| [`apps/web/.prettierignore`](../../../../apps/web/.prettierignore) | Build output, reports and the lockfile. |
| [`playwright.config.ts`](../../../../apps/web/playwright.config.ts) | Default studio suite on 4173 with a real API on 8000. |
| [`playwright.account.config.ts`](../../../../apps/web/playwright.account.config.ts) | Account form suite on 4179. |
| [`playwright.auth.config.ts`](../../../../apps/web/playwright.auth.config.ts) | Token door suite on 4176. |
| [`playwright.auth-expired.config.ts`](../../../../apps/web/playwright.auth-expired.config.ts) | Expired-deadline suite on 4178. |
| [`playwright.auth-prod.config.ts`](../../../../apps/web/playwright.auth-prod.config.ts) | Built output suite on 4181. |
| [`playwright.deadline.config.ts`](../../../../apps/web/playwright.deadline.config.ts) | Slow-upstream suite on 4174. |
| [`playwright.proxy.config.ts`](../../../../apps/web/playwright.proxy.config.ts) | Built proxy-security suite on 4175. |
| [`playwright.recording.config.ts`](../../../../apps/web/playwright.recording.config.ts) | Video-recording variant on 4180. |
| [`scripts/live-smoke.mjs`](../../../../apps/web/scripts/live-smoke.mjs) | Opt-in live acceptance run against a local server. |
| [`scripts/live-smoke-setup.test.mjs`](../../../../apps/web/scripts/live-smoke-setup.test.mjs) | `node --test` checks for the smoke script's option handling. |

### Unit tests

Run with `pnpm --dir apps/web test:unit`. Full descriptions are in
[`tests-unit.md`](tests-unit.md).

| file | pins |
| --- | --- |
| [`lib/api.test.ts`](../../../../apps/web/src/lib/api.test.ts) | `request` status codes, safe codes and malformed bodies. |
| [`lib/proxy-deadline.test.ts`](../../../../apps/web/src/lib/proxy-deadline.test.ts) | Only session creation gets 45 s. |
| [`lib/proxy-path.test.ts`](../../../../apps/web/src/lib/proxy-path.test.ts) | Traversal shapes, benign decoding and origin pinning. |
| [`lib/proxyFetch.test.ts`](../../../../apps/web/src/lib/proxyFetch.test.ts) | Retry classes, timeout, allow-list and the log line. |
| [`lib/proxyFetch.retry.test.ts`](../../../../apps/web/src/lib/proxyFetch.retry.test.ts) | Three attempts, jitter, shared budget and resendable body. |
| [`lib/proxyFetch.post.test.ts`](../../../../apps/web/src/lib/proxyFetch.post.test.ts) | Allow-list matches the normalized pathname only. |
| [`routes/api/[...path]/+server.test.ts`](<../../../../apps/web/src/routes/api/[...path]/+server.test.ts>) | Route status, headers, origin gate and 503. |
| [`lib/auth/access.test.ts`](../../../../apps/web/src/lib/auth/access.test.ts) | N uses, one concurrency winner, fail-closed state. |
| [`lib/auth/account.test.ts`](../../../../apps/web/src/lib/auth/account.test.ts) | Public paths, message map and cookie shape. |
| [`lib/auth/account.server.test.ts`](../../../../apps/web/src/lib/auth/account.server.test.ts) | Session retry, unavailable logging and redaction. |
| [`lib/auth/config.test.ts`](../../../../apps/web/src/lib/auth/config.test.ts) | Strict mode parsing and local origins. |
| [`lib/auth/expiry.test.ts`](../../../../apps/web/src/lib/auth/expiry.test.ts) | Deterministic absolute deadline. |
| [`lib/auth/oauth.test.ts`](../../../../apps/web/src/lib/auth/oauth.test.ts) | Provider list, PKCE vector, URL and cookie. |
| [`lib/auth/rate-limit.test.ts`](../../../../apps/web/src/lib/auth/rate-limit.test.ts) | Keys, windows and the two-layer caps. |
| [`lib/auth/redirect.test.ts`](../../../../apps/web/src/lib/auth/redirect.test.ts) | `safeNextPath` table. |
| [`lib/auth/reviewer.test.ts`](../../../../apps/web/src/lib/auth/reviewer.test.ts) | Literal switch and public paths. |
| [`lib/auth/session.test.ts`](../../../../apps/web/src/lib/auth/session.test.ts) | Format, tampering, expiry, rotation and cap. |
| [`lib/reviewer/invite.test.ts`](../../../../apps/web/src/lib/reviewer/invite.test.ts) | Fragment parsing and exchange outcomes. |
| [`lib/ui/dockGeometry.test.ts`](../../../../apps/web/src/lib/ui/dockGeometry.test.ts) | Toast band measurement and fallbacks. |
| [`lib/ui/theme.test.ts`](../../../../apps/web/src/lib/ui/theme.test.ts) | Parsing, resolution, cycle and guarded storage. |
| [`lib/ui/tokens.contrast.test.ts`](../../../../apps/web/src/lib/ui/tokens.contrast.test.ts) | Contrast of the token blocks. |
| [`lib/wordle/wordleApi.test.ts`](../../../../apps/web/src/lib/wordle/wordleApi.test.ts) | Normalisers, client paths and answer hiding. |
| [`lib/wordle/wordleState.test.ts`](../../../../apps/web/src/lib/wordle/wordleState.test.ts) | Board, labels, copy and dates. |
| [`lib/wordle/wordleCommands.test.ts`](../../../../apps/web/src/lib/wordle/wordleCommands.test.ts) | Utterance parsing and parity fixtures. |
| [`lib/wordle/wordleVoice.test.ts`](../../../../apps/web/src/lib/wordle/wordleVoice.test.ts) | The voice adapter's full behaviour. |
| [`lib/wordle/wordleVoiceConfirm.test.ts`](../../../../apps/web/src/lib/wordle/wordleVoiceConfirm.test.ts) | Spoken/spelled guess confirmations. |
| [`lib/wordle/wordleVoiceReset.test.ts`](../../../../apps/web/src/lib/wordle/wordleVoiceReset.test.ts) | Reset confirmation. |
| [`lib/wordle/wordleActive.test.ts`](../../../../apps/web/src/lib/wordle/wordleActive.test.ts) | Active/pending sync and tool events. |

### Playwright specs

Full descriptions, ports and environment are in
[`tests-playwright.md`](tests-playwright.md).

| file | covers |
| --- | --- |
| [`test/auth.spec.ts`](../../../../apps/web/test/auth.spec.ts) | Token door, cookie, limits, logout and keyboard use. |
| [`test/auth-expired.spec.ts`](../../../../apps/web/test/auth-expired.spec.ts) | A past absolute deadline refuses everything. |
| [`test/auth-prod.spec.ts`](../../../../apps/web/test/auth-prod.spec.ts) | The built server's door, no-JS form and hash token. |
| [`test/account-form.spec.ts`](../../../../apps/web/test/account-form.spec.ts) | Account form pending state, title and password toggle. |
| [`test/proxy.security.ts`](../../../../apps/web/test/proxy.security.ts) | Forwarded path/headers, traversal, origin and methods. |
| [`test/proxy.deadline.ts`](../../../../apps/web/test/proxy.deadline.ts) | 45 s session creation versus the 15 s default. |
| [`test/shell-a11y.spec.ts`](../../../../apps/web/test/shell-a11y.spec.ts) | Titles, theme-color, skip link, drawer close and tap sizes. |
| [`test/shell-drawer.spec.ts`](../../../../apps/web/test/shell-drawer.spec.ts) | Drawer focus, inert background, Tab trap and resizing. |
| [`test/shell-drawer-live.spec.ts`](../../../../apps/web/test/shell-drawer-live.spec.ts) | Drawer and modal handoff during a live call. |
| [`test/shell-storage.spec.ts`](../../../../apps/web/test/shell-storage.spec.ts) | Throwing or blocked storage never aborts the shell. |
| [`test/theme.spec.ts`](../../../../apps/web/test/theme.spec.ts) | Theme cycling, pre-paint apply, layout and contrast. |
| [`test/layout-overlap.spec.ts`](../../../../apps/web/test/layout-overlap.spec.ts) | Toast, notices, composer and captions do not overlap. |
| [`test/layout-short-viewports.spec.ts`](../../../../apps/web/test/layout-short-viewports.spec.ts) | Toast bounds on short and RTL viewports. |
| [`test/smoke-setup.spec.ts`](../../../../apps/web/test/smoke-setup.spec.ts) | English selectors reach the real controls. |
| [`test/wordle.spec.ts`](../../../../apps/web/test/wordle.spec.ts) | Board, guesses, availability, stats, themes and fit. |
| [`test/wordle-narrow.spec.ts`](../../../../apps/web/test/wordle-narrow.spec.ts) | Wordle escapes the rail at narrow and short sizes. |
| [`test/wordle-reset.spec.ts`](../../../../apps/web/test/wordle-reset.spec.ts) | Reset asks first and replays the puzzle. |
| [`test/wordle-runtime-wiring.spec.ts`](../../../../apps/web/test/wordle-runtime-wiring.spec.ts) | Runtime open and spoken reset reach the launcher. |
| [`test/wordle-tool.spec.ts`](../../../../apps/web/test/wordle-tool.spec.ts) | Model tool events open and refresh the popup. |
| [`test/wordle-voice.spec.ts`](../../../../apps/web/test/wordle-voice.spec.ts) | Spoken guesses, spoilers, quitting and `say` replies. |
| [`test/support/wordleHarness.ts`](../../../../apps/web/test/support/wordleHarness.ts) | Wordle route mocks and the DEV voice bridge driver. |
| [`test/support/layoutHarness.ts`](../../../../apps/web/test/support/layoutHarness.ts) | Layout fixtures, toast contract helpers and geometry. |

## Read next

- [`request-proxy.md`](request-proxy.md) — the proxy route, `api.ts`,
  `proxyFetch`, `proxy-path`, `proxy-deadline` and `env.ts`.
- [`hooks-and-session.md`](hooks-and-session.md) — the request gate, the token
  door, the signed cookie, reviewer invitations and logout.
- [`accounts-and-oauth.md`](accounts-and-oauth.md) — account mode, sessions,
  the sign-in/sign-up pages and PKCE OAuth.
- [`app-shell.md`](app-shell.md) — the shell, drawers, dialogs and focus rules.
- [`theming-and-tokens.md`](theming-and-tokens.md) — theme resolution and every
  design token.
- [`wordle.md`](wordle.md) — the daily puzzle, its state, voice adapter and
  components.
- [`pages-and-routes.md`](pages-and-routes.md) — every route in `apps/web`.
- [`build-and-config.md`](build-and-config.md) — build, lint, type-check and
  server configuration.
- [`tests-unit.md`](tests-unit.md) and [`tests-playwright.md`](tests-playwright.md)
  — the two test layers.
