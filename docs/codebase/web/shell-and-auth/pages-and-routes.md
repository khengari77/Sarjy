# Pages and routes

`apps/web/src/routes/` contains the whole SvelteKit route tree of the studio
app: one root layout, the studio page, the account entry
pages, the OAuth start and callback, the proxy and a
health endpoint. Every page is wrapped by the root layout, which renders the page
with a skip link; the gate itself lives in `hooks.server.ts`. There is no custom error page.
This page is the map — what each route renders, which module owns the work, and
which behaviours the tests pin.

## Route tree

```text
src/routes/
  +layout.server.ts        returns { protectedMode }
  +layout.svelte           the page, skip link, description
  +page.svelte             the studio, binds every AppShell snippet
  api/[...path]/+server.ts GET/POST/PUT/DELETE proxy
  auth/[provider]/+server.ts   OAuth start (PKCE)
  auth/callback/+server.ts     OAuth finish
  healthz/+server.ts       readiness JSON
  logout/+server.ts        GET/POST sign-out
  sign-in/+page.server.ts  accountEntry('sign-in')
  sign-in/+page.svelte     AccountForm
  sign-up/+page.server.ts  accountEntry('sign-up')
  sign-up/+page.svelte     AccountForm
```

## Root layout

### `+layout.server.ts`

File: [`routes/+layout.server.ts`](../../../../apps/web/src/routes/+layout.server.ts).
Export: `load` (a `LayoutServerLoad`).

It returns `{protectedMode}` for every page, so the shell knows whether to
offer sign-out. It does no gating: unprotected development and account mode are
both handled in `hooks.server.ts`, and account pages are ordinary routes.

### `+layout.svelte`

File: [`routes/+layout.svelte`](../../../../apps/web/src/routes/+layout.svelte).

Props: `children: Snippet` and `data` (`{protectedMode}`). It imports `app.css`,
reads `page` from `$app/state`, and declares the page description meta. It
renders an optional "Skip to voice" link (`#voice-stage`, only when the path is
`/`) followed by the page. It has no events and no custom stores beyond `page`.

### `+page.svelte`

File: [`routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte).

Props: none. It is the studio page and the only consumer of `AppShell`.

It renders `<AppShell>` with every snippet:

- `left` — `HistoryPanel` (history area);
- `stage` — `WordleLauncher` and `VoiceStage` (Wordle and voice/chat areas);
- `controls` — a `.composer-dock` with `Composer` and `CallControls`;
- `memory` — `MemoryPanel` (memory area);
- `right` — `AppRightDrawer`, which fills the Settings and Transcript tabs.

It binds `leftOpen` to `panels.history`, `rightOpen` to `drawer.rightOpen`,
`memoryOpen` to `panels.memory_explorer` and `rightOpener` to `drawerOpener`;
sets `stageDialogOpen` from `pendingIntent` and the
theme callbacks; mounts `GetStarted` (the first-run checklist, see below); and renders below the shell a polite live region
(`announcement`), `CommandStatus` and `ChangeToast`.

Page-local state includes `catalog`, `conversation`, `draft`,
`pendingIntent`, `theme`, `voice`, `runtime` and the `panels`/`drawer` objects.
The page calls `bootStudio` on mount and keeps the returned runtime, connection,
conversation store and catalog store. The voice, chat, memory and command work
belongs to the sibling areas; the shell bindings are documented in
[`app-shell.md`](app-shell.md).

### First-run checklist (`lib/onboarding/`)

The "Get started" card. The server owns the state (`/v1/onboarding`); the browser ticks
optimistically. The card shows after the introduction finishes, until all four steps are
ticked or the user presses Skip.

[`onboarding.ts`](../../../../apps/web/src/lib/onboarding/onboarding.ts) — the pure reducer:

| Symbol | Behaviour |
|---|---|
| `OnboardingView` | The API response type from the contracts. |
| `OnboardingStep`, `STEPS` | `weather`, `command`, `memory`, `inspector`, in order. |
| `OnboardingState` | `view` (server state or `null`) and `celebrating`. |
| `initialOnboarding` | Empty state. |
| `isDone` | Every step is ticked. |
| `isVisible` | `celebrating` or the server says `show`. |
| `loaded` | Replace the view. |
| `ticked` | Optimistic tick; no-op when hidden or already ticked; the last step sets `done`, hides it and starts `celebrating`. |
| `skipped` | Hide and mark skipped. |
| `celebrationOver` | End the "You're set" moment. |
| `GET_STARTED_IN_FLOW_MAX_PX` | 897. At this stage width and below, the open card would cover the orb (measured on the live site at every width from 1199 px down, 6 Dec), so the card moves into the stage's flow. It is the stage's width (the shell's `stage` container), so docked drawers count: at 1280 px with both docked the stage is ~688 px. |
| `stageInFlow` | Whether a stage element is at most `GET_STARTED_IN_FLOW_MAX_PX` wide; decides whether the card starts folded. |

[`onboarding.svelte.ts`](../../../../apps/web/src/lib/onboarding/onboarding.svelte.ts):

| Symbol | Behaviour |
|---|---|
| `OnboardingStore` | Rune state over the reducer. `load` reads once; `refresh` re-reads; `tick` PUTs one step and rolls back only that step on failure; `skip` POSTs. A failed read leaves the card hidden. |
| `onboarding` | The singleton store. |
| `tickOnboarding` | Fire-and-forget `onboarding.tick(step)` for the hooks. |
| `CELEBRATION_MS` | 3000 ms of "You're set" after the last tick. |

[`GetStarted.svelte`](../../../../apps/web/src/lib/onboarding/GetStarted.svelte) — no
props. Loads on mount and renders the steps, the Skip button and the celebration.
Placement is a container query on the stage (`.stage-content` is the `stage`
container), not a viewport media query.
- **On a stage wider than 897 px** it floats in the stage's top-right corner, as before.
- **On a stage ≤ `GET_STARTED_IN_FLOW_MAX_PX`** it sits in the stage's flow under the orb
  (`order: 1`, like the lesson strip). The orb shrinks to make room instead of
  being covered, and the card starts folded to its "Get started · n/4" chip.
- **In both placements,** "Show me what to say" takes the full row as the main action,
  and Later and Skip are plain text below it, so the narrow floating card never squeezes
  three outlined buttons into tall boxes.

Tick hooks:

| Step | Where |
|---|---|
| `command` | `voice/commandEffects.ts`, when a voice command other than a memory change executes. |
| `memory` | `commands/commandStore.ts`, when a memory command returns a change. |
| `weather` | `voice/conversations.ts`, from loaded weather tool calls. An older chat that used weather can tick it too; harmless while the card is hidden. |
| `inspector` | `context/receipt.svelte.ts`, when a turn's context receipt is opened (`TurnContextReceipts.open`). |
| refresh | `voice/sessionAttempt.ts` calls `onboarding.refresh()` after `markIntroComplete`, so the card appears once the intro is recorded. |

Tests: `src/lib/onboarding/onboarding.test.ts`, `onboarding.svelte.test.ts` and
`apps/web/test/onboarding.spec.ts`.

## Proxy and infrastructure

### `api/[...path]/+server.ts`

File: [`routes/api/[...path]/+server.ts`](<../../../../apps/web/src/routes/api/[...path]/+server.ts>).
Exports: `GET`, `POST`, `PUT`, `DELETE`, all aliases of one handler.

The only HTTP door from the browser to the Python API. Method gate, origin gate,
`resolveProxyTarget`, query copy, allow-listed headers, `POST`/`PUT` body,
`proxyTimeoutMs`, `proxyFetch`, response forwarding and `503
API_UNAVAILABLE`. Full detail in [`request-proxy.md`](request-proxy.md).

### `healthz/+server.ts`

File: [`routes/healthz/+server.ts`](../../../../apps/web/src/routes/healthz/+server.ts).
Export: `GET`.

Returns `200 {"status":"ok"}` with `cache-control: no-store`. It is in the
gate's public-path list and is the readiness URL of the Playwright web servers
for the API and the built app.

## Auth routes

### `sign-in/+page.server.ts` and `sign-up/+page.server.ts`

Files:
[`routes/sign-in/+page.server.ts`](../../../../apps/web/src/routes/sign-in/+page.server.ts),
[`routes/sign-up/+page.server.ts`](../../../../apps/web/src/routes/sign-up/+page.server.ts).
Exports: `load`, `actions` in each.

Each file builds one `accountEntry('sign-in' | 'sign-up')` and delegates
`load` and `actions.default` to it. With account mode off both loads and both
actions answer `404`, so the pages do not exist in the default suite.

### `sign-in/+page.svelte` and `sign-up/+page.svelte`

Files:
[`routes/sign-in/+page.svelte`](../../../../apps/web/src/routes/sign-in/+page.svelte),
[`routes/sign-up/+page.svelte`](../../../../apps/web/src/routes/sign-up/+page.svelte).

Props: `data: PageData`, `form: ActionData`. Each renders one `AccountForm`
with `action="sign-in"`/`"sign-up"`, `next` from the form then the load,
`email` from the form else an empty string, `message` from the form then the
load, and `providers` from the load.
The account flow is in [`accounts-and-oauth.md`](accounts-and-oauth.md).

### `auth/[provider]/+server.ts`

File: [`routes/auth/[provider]/+server.ts`](<../../../../apps/web/src/routes/auth/[provider]/+server.ts>).
Export: `GET`.

Starts OAuth. It parses `OAUTH_PROVIDERS` at module load and answers `404`
unless account mode is on, the route parameter is allowlisted and
`SUPABASE_URL` is set. It mints a verifier and S256 challenge, sets
`sarjy_oauth` and `sarjy_oauth_next` (path `/auth`, 600 s), computes
`process.env.ORIGIN || url.origin` with trailing slashes stripped, and answers
`303` to the Supabase authorize URL with `no-store`/`no-referrer`.

### `auth/callback/+server.ts`

File: [`routes/auth/callback/+server.ts`](../../../../apps/web/src/routes/auth/callback/+server.ts).
Export: `GET`.

Finishes OAuth. It answers `404` unless account mode is on, reads and
immediately clears both PKCE cookies, and refuses (`303
/sign-in?oauth=failed[&next=…]`) when the provider returned an error, when
`code` is missing, when the pending cookie is unparseable, or when the provider
is not allowlisted. Otherwise it exchanges the code and redirects `303 next`,
mapping `ACCOUNT_ATTEMPT_LIMIT`, `ACCOUNT_SERVICE_UNAVAILABLE` and
`ACCOUNT_OAUTH_EMAIL_TAKEN` to `limit`, `unavailable` and `taken`.

### `logout/+server.ts`

File: [`routes/logout/+server.ts`](../../../../apps/web/src/routes/logout/+server.ts).
Exports: `GET`, `POST`.

`POST` is the shared logout: `leaveAccount` in account mode, then
`303 /sign-in` (accounts) or `303 /` with `no-store`/`no-referrer`. `GET` runs
the same without accounts but answers `303 /` without clearing anything in
account mode, because a link from another site must not sign the visitor out. The route is in the
gate's public-path list.

## Rendering summary

| route | kind | renders | owner module |
| --- | --- | --- | --- |
| `/` | page | `AppShell` with history, stage, controls, memory and right drawer | `routes/+page.svelte`, `lib/ui/AppShell.svelte` |
| `/sign-in` | page | `AccountForm` (sign-in) | `lib/auth/AccountForm.svelte` |
| `/sign-up` | page | `AccountForm` (sign-up) | `lib/auth/AccountForm.svelte` |
| `/auth/<provider>` | endpoint | `303` to Supabase | `lib/auth/oauth.ts` |
| `/auth/callback` | endpoint | `303` back to the app or sign-in | `lib/auth/account.server.ts` |
| `/logout` | endpoint | `303` to `/` or `/sign-in` | `routes/logout/+server.ts`, `lib/auth/account.server.ts` |
| `/api/<path>` | endpoint | proxied API response or `503` | `routes/api/[...path]/+server.ts` |
| `/healthz` | endpoint | `{"status":"ok"}` | `routes/healthz/+server.ts` |

## Invariants and gotchas

- The root layout does no gating: `hooks.server.ts` decides whether a request
  reaches a page, so the layout load only reports `protectedMode`.
- The skip link is rendered only on `/`, because only the studio has the
  `#voice-stage` landmark.
- `/sign-in`, `/sign-up`, `/auth/callback` and `/auth/<allowlisted provider>`
  are the only account-public pages; the `/api/` proxy is exempt from the
  account-mode page check because the API authorises each data call, and every
  other page needs a session.
- `/healthz` and `/logout` are public at the gate, but only the sign-out form
  (a POST) signs out in account mode.
- The OAuth start route answers a raw `303` instead of calling `redirect()`,
  because SvelteKit's helper refuses another origin.
- There is no `+error.svelte`: an unexpected route error uses SvelteKit's
  default page. The account loads and actions use `error(404, 'Not found')`
  deliberately when their mode is off.

## Tests

The behaviour of these routes is covered by
`apps/web/test/account-form.spec.ts`, `proxy.security.ts`, `proxy.deadline.ts`,
`smoke-setup.spec.ts` and `shell-a11y.spec.ts`, and by the unit tests for the
modules they call. See [`tests-unit.md`](tests-unit.md) and
[`tests-playwright.md`](tests-playwright.md).
