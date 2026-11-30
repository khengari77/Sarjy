# Browser tests (Playwright)

Playwright covers the parts that only exist in a browser: the token door and its
cookie, the account form's client behaviour, the built proxy boundary and its
deadline, the shell's focus and modal rules, theme application and contrast,
layout on short and narrow viewports, and the daily Wordle with mouse, keyboard,
tool events and voice. Each behaviour gets the server it needs: the default
suite starts a real Python API and the Vite dev server; the gate suites start
only the web server and point the API at an unreachable port; the proxy suites
start the Python fake API.

## How it runs

From the repository root, after `pnpm --dir apps/web install --frozen-lockfile`:

```sh
flock /tmp/sarjy-browser-tests.lock pnpm --dir apps/web test:browser
pnpm --dir apps/web test:auth
pnpm --dir apps/web test:account
pnpm --dir apps/web build && pnpm --dir apps/web test:proxy
pnpm --dir apps/web test:deadline
pnpm --dir apps/web test:videos
```

The browser suites bind reserved ports and are serialised with the `flock`
lock in the project's test instructions. `test:proxy` needs a build first;
`test:auth` runs the token, expired and production suites in that order.

## Configurations

All configs use `testDir: 'test'`. The auth, expired, production and account
configs use one worker; the auth, expired, production, account and proxy
configs set `reuseExistingServer: false`. The default, deadline and recording
configs leave parallel, worker and server-reuse settings at Playwright's
defaults.

| config | `testMatch`/`testIgnore` | base URL | web servers and environment |
| --- | --- | --- | --- |
| [`playwright.config.ts`](../../../../apps/web/playwright.config.ts) | ignores `account-form.spec.ts`, `auth.spec.ts`, `auth-expired.spec.ts`, `auth-prod.spec.ts` | `http://127.0.0.1:4173` | API `uvicorn app.main:create_app --factory --app-dir ../api` on 8000 with SQLite `browser-test.db`, `COOKIE_SECURE=false`, `DEVELOPMENT_PROTECTED=false`, provider keys and agent secret empty; web `npm run dev -- --host 127.0.0.1 --port 4173` with `API_INTERNAL_URL=http://127.0.0.1:8000` and protection off. Both have a 180 s boot timeout; `expect.timeout` is 15 s. |
| [`playwright.account.config.ts`](../../../../apps/web/playwright.account.config.ts) | `account-form.spec.ts` | `http://localhost:4179` | dev server on 4179 with readiness `/sign-in`; `API_INTERNAL_URL=http://127.0.0.1:1`, `DEVELOPMENT_PROTECTED=true`, `ACCOUNT_ACCESS_ENABLED=true`, `ADDRESS_HEADER=x-forwarded-for`, a fixed test web-service secret. |
| [`playwright.auth.config.ts`](../../../../apps/web/playwright.auth.config.ts) | `auth.spec.ts` | `http://localhost:4176` | dev server on 4176; `API_INTERNAL_URL=http://127.0.0.1:1`, protection on, a fixed test token, `REVIEW_ACCESS_MAX_USES=2`, a future absolute expiry, a state file under `test-results/`, session and web-service secrets. |
| [`playwright.auth-expired.config.ts`](../../../../apps/web/playwright.auth-expired.config.ts) | `auth-expired.spec.ts` | `http://localhost:4178` | same shape on 4178, with the absolute expiry in the past so the token and every session are dead. |
| [`playwright.auth-prod.config.ts`](../../../../apps/web/playwright.auth-prod.config.ts) | `auth-prod.spec.ts` | `http://localhost:4181` | `npm run build && node server.js` on 4181, readiness `/healthz`, 300 s timeout; `HOST`, `PORT`, `ORIGIN=http://localhost:4181` (so native form posts pass production CSRF), protection on, max uses 10, future expiry, a state file, secrets. |
| [`playwright.deadline.config.ts`](../../../../apps/web/playwright.deadline.config.ts) | `proxy.deadline.ts` | `http://127.0.0.1:4174` | `scripts/fake_api.py` on `FAKE_API_PORT` (default 8010) with `FAKE_API_DELAY=20`; dev server on 4174 pointing at it, protection off. Suite timeout 90 s, expect 20 s. |
| [`playwright.proxy.config.ts`](../../../../apps/web/playwright.proxy.config.ts) | `proxy.security.ts` | `http://127.0.0.1:<PROXY_PORT>` (default 4175) | `fake_api.py` on `FAKE_API_PORT` (default 8011) with delay 0; `node build/index.js` on the proxy port with `API_INTERNAL_URL`, a fixed web-service secret, protection off, `PORT`, `HOST`, `ORIGIN`. Suite timeout 60 s. |
| [`playwright.recording.config.ts`](../../../../apps/web/playwright.recording.config.ts) | inherits the default ignore list | `http://127.0.0.1:4180` | spreads the default config, changes `outputDir` to `artifacts/test-videos/ui-raw`, forces one project `recorded-ui`, viewport 1280×800, video on, `slowMo` 180; the API runs on 8001 with `browser-video.db`, the dev server on 4180 with `--strictPort`. |

The Python fake API, [`scripts/fake_api.py`](../../../../scripts/fake_api.py),
serves `/healthz`, `/v1/echo` (returning the path and which of
`x-agent-secret`, `authorization`, `x-web-service-secret`, `cookie` and
`idempotency-key` arrived), delayed GET/POST and a DELETE echo with
`body_bytes`.

## Specs in this area

### Token door and accounts

| spec | what it asserts |
| --- | --- |
| [`test/auth.spec.ts`](../../../../apps/web/test/auth.spec.ts) | Unauthenticated `/` is the door: 200, `#access-token`, a `role="alert"` line, no `#voice-stage`, no "Conversations", no `Set-Cookie`, `referrer-policy: same-origin`, `cache-control: no-store`. One `<title>` ("Sarjy — Access") and no skip link. A wrong token shows the generic copy and sets no cookie. A valid token answers `303 /`, `no-referrer`/`no-store`, and `sarjy_review_session` with HttpOnly, Secure, SameSite=Lax, Path=/ and a Max-Age. The browser flow lands on `/` with no token in the URL and consumes one use; a reload consumes none. A mid-string cookie flip and an expired signed cookie both return the door. With max uses 2, two exchanges succeed and the third is refused; eight concurrent exchanges at the last use produce exactly one `303` and seven `200`s. `next=https://evil.example` becomes `/`; a token on a non-root path is stripped from `next` (`/?next=%2Fsome%2Fpage%3Fkeep%3D1`). Logout clears the cookie and returns to the door; on a 390×844 phone the icon-only sign-out is at least 44 px, the header does not scroll sideways and the right trigger stays at least 36 px. The form is labelled and keyboard-operable, the password→text toggle is at least 44 px with `aria-pressed`, Enter works through the Tab order, and the door works with JavaScript disabled. 100 tokens from one `X-Forwarded-For` address block that address ("Too many attempts…") while a different address with the valid token still gets `303`. |
| [`test/auth-expired.spec.ts`](../../../../apps/web/test/auth-expired.spec.ts) | With the absolute deadline in the past, the token exchange is refused with the generic copy and no cookie; a cookie with a valid signature but a future expiry is still treated as absent; the refused exchange created no state file, proving expiry is checked before accounting. |
| [`test/auth-prod.spec.ts`](../../../../apps/web/test/auth-prod.spec.ts) | In the built adapter-node server the door sends `same-origin` and `no-store`; manual token entry works with JavaScript disabled (no CSRF 403); a `#token=` fragment lands in the app; a token on a non-root path is stripped from `next`. |
| [`test/account-form.spec.ts`](../../../../apps/web/test/account-form.spec.ts) | `/sign-in` and `/sign-up` each have exactly one title ("Sarjy — Sign in", "Sarjy — Create your account") and no skip link. The password toggle flips the input type and `aria-pressed`, keeps the stable accessible name "Show password", is at least 44 px, has a CSS tooltip and no native `title`. An enhanced submit shows "Signing in..." / "Creating account..." and disables the button; a POST route holds the request for 2 s so the pending state is observable. |

### Proxy

| spec | what it asserts |
| --- | --- |
| [`test/proxy.security.ts`](../../../../apps/web/test/proxy.security.ts) | The built proxy forwards a legitimate path with its query (`/v1/echo?q=hello`); it never forwards `x-agent-secret` or `authorization` but does forward `x-web-service-secret` and `cookie`. Traversal shapes (`%252e%252e`, `%252E%252E`, `..%2f`, `//`, `%252e%252e%252f`) return `404`. A cross-origin POST is `403 INVALID_ORIGIN`, a same-origin POST is `200`. A same-origin DELETE forwards the secret and cookie with `body_bytes: 0`; a cross-origin or origin-less DELETE is `403`. `PATCH` is `405`; a cross-origin or origin-less PUT is `403`. |
| [`test/proxy.deadline.ts`](../../../../apps/web/test/proxy.deadline.ts) | The `proxyTimeoutMs` policy table matches the route; a 20-second session POST returns `201` in more than 18 s and under 45 s; a normal GET is cut off after 14 s and before 30 s with `503 API_UNAVAILABLE`. |

### Shell, theme and layout

| spec | what it asserts |
| --- | --- |
| [`test/shell-a11y.spec.ts`](../../../../apps/web/test/shell-a11y.spec.ts) | An overlay drawer's 44 px close control is focused on open and returns focus to its toggle; Escape leaves a docked rail open with focus inside it; the drawer tabs are renamed while the ARIA ids stay stable; the conversation row menu follows the menu-button keyboard pattern and Tab does not strand focus; the viewport meta and both theme-colour values are declared; the studio has exactly one title and `/review` exactly one; the theme-color meta collapses to one and follows the resolved theme (dark `#080f29`, light `#dceaf7`); "Skip to voice" is the first Tab stop, targets `#voice-stage` and moves focus there; the help dialog traps Tab, closes on Escape and returns focus to the "?" button; with a coarse pointer the theme buttons, header toggles, drawer tabs, conversation rows, row menu and search clear are at least 44 px. |
| [`test/shell-drawer.spec.ts`](../../../../apps/web/test/shell-drawer.spec.ts) | At 390×844 and 900×720 opening each drawer focuses its close button, sets `role="dialog"`, `aria-modal` and `aria-expanded`, makes `.topbar` and `.stage-content` inert (property and attribute), leaves `.stage-controls` interactive, keeps 16 Tab presses inside the drawer plus controls, refuses programmatic focus on inert background controls, and closes with Escape restoring focus. Every trigger's `aria-controls` resolves to exactly one labelled `ASIDE` with no dangling reference. At ≥1200 the left menu button is hidden and the rail docked. Resizing across 1200 keeps focus inside a panel or restores it to the trigger. Docking with only the right drawer open opens the left rail. Escape in the stage does not close a docked panel behind a stage dialog. |
| [`test/shell-drawer-live.spec.ts`](../../../../apps/web/test/shell-drawer-live.spec.ts) | During a live call, switching or creating a conversation hands the modal layer to the confirmation dialog (focusable and usable); Mute and End stay reachable and operable while the drawer is modal; Escape leaves both docked rails open with focus in place. |
| [`test/shell-storage.spec.ts`](../../../../apps/web/test/shell-storage.spec.ts) | A throwing `localStorage` getter, a throwing `getItem` and a throwing `setItem` (quota) never abort shell initialisation; the left dock still hydrates and opens; unreadable storage degrades to the system theme; a failed write still advances the preference; there are no uncaught `SecurityError`/`QuotaExceededError` page errors. |
| [`test/theme.spec.ts`](../../../../apps/web/test/theme.spec.ts) | Theme buttons cycle system → light → dark → system without creating a voice session or recreating the orb canvas; the orb and status line follow the shell-resolved theme, including an OS change while in system; a saved theme applies before paint on reload and SSR emits no theme attributes. Desktop starts with the left rail open and the right closed and fits 1280×720; tablet and mobile start with both closed and the triggers reachable. Measured contrast of functional tokens in both themes (border 3:1 on four surfaces, focus/accent/status 3:1, text 4.5:1) with evidence attached. Tablet drawers overlay without shrinking the orb and the scrim closes and restores focus. The right dock toggles while the left stays docked, exposes Settings/Transcript (no memories tab), ignores Escape and closes from its toggle. |
| [`test/layout-overlap.spec.ts`](../../../../apps/web/test/layout-overlap.spec.ts) | The change toast clears the dock, call controls and composer, is centred on the main column and clears the dock in dark theme; the mic-denied notice never overlaps the status, controls or composer; a three-line composer grows and re-fits when the viewport narrows; a long caption caps at three lines and scrolls; Undo keeps its accent colour and 44 px target. |
| [`test/layout-short-viewports.spec.ts`](../../../../apps/web/test/layout-short-viewports.spec.ts) | The toast follows `dir` in LTR and RTL, sits below an open drawer, re-measures when the dock scrolls into view, never covers a fully revealed dock, stays inside short viewports and gives its dismiss control a 44 px target on touch pointers. |
| [`test/smoke-setup.spec.ts`](../../../../apps/web/test/smoke-setup.spec.ts) | English selectors reach real controls (Settings trigger, voice search, voice picker, composer, Send) without creating a voice session; the test waits for hydration before clicking. |

### Wordle

| spec | what it asserts |
| --- | --- |
| [`test/wordle.spec.ts`](../../../../apps/web/test/wordle.spec.ts) | Loads and resumes the server board and never shows the answer early; a terminal game shows the server answer and disables Enter. An invalid word keeps the draft and the request id, and a retry reveals marks (including duplicate letters); a changed word after a failure gets a new id. On-screen keyboard play works and disables after a win. An unavailable puzzle shows Retry and no fabricated board; a disabled build is distinguished from a missing puzzle; unavailable stats are shown honestly. Open and close do not touch the voice session and restore focus. Reduced motion disables the reveal. A 360 px viewport fits without horizontal scroll and keeps 44 px keys; hover keeps fill and AA label; screenshots are taken per theme and width. |
| [`test/wordle-narrow.spec.ts`](../../../../apps/web/test/wordle-narrow.spec.ts) | At 390×844 and 900×1000 a voice/tool-opened Wordle is fully inside the viewport and hit-testable even with the rail closed; with the overlay rail open the dialog still opens (mounted in the shell dialog region) and refreshes in place on a tool signal; Escape closes the dialog but leaves the rail open; the rail entry works at 640×400. |
| [`test/wordle-reset.spec.ts`](../../../../apps/web/test/wordle-reset.spec.ts) | The reset button asks first, then clears the board and status without a reload; a reset after a finished game replays the same puzzle. |
| [`test/wordle-runtime-wiring.spec.ts`](../../../../apps/web/test/wordle-runtime-wiring.spec.ts) | A `wordle` open event from the connected runtime reaches the launcher and refreshes the board; a spoken reset confirmed over the runtime resets and refreshes the popup. Uses the fake runtime from `support/raceHarness.ts` and the API mock from `support/wordleHarness.ts`. |
| [`test/wordle-tool.spec.ts`](../../../../apps/web/test/wordle-tool.spec.ts) | Model tool events open the popup and update the board live without a reload; a refresh signal while the popup is closed does not open it. |
| [`test/wordle-voice.spec.ts`](../../../../apps/web/test/wordle-voice.spec.ts) | Only finalized transcripts act; a spelled guess normalises, submits once and speaks the marks; a malformed guess re-prompts without submitting; ambiguous speech clarifies without mutating; a retry after a network failure reuses the request id. Remaining attempts and prior guesses come from the server board. No answer before terminal and a live spoiler is refused; the answer is returned only after explicit confirmation at terminal; cancelling keeps it hidden. Quitting closes the stage without ending voice; an unavailable puzzle creates no board. No guesses are written to conversation or memory endpoints; replies go through the runtime `say` RPC; closing the popup ends a pending reset so a later yes cannot reset the game. |

## Support harnesses

These files live under [`apps/web/test/support/`](../../../../apps/web/test/support/)
and are shared by several suites. The suites that exercise memory and voice
internals belong to the sibling areas; the list is included because the tests in
this area use them.

| harness | what it provides |
| --- | --- |
| [`wordleHarness.ts`](../../../../apps/web/test/support/wordleHarness.ts) | `mockWordle(page, options)` routes `wordle/today`, `wordle/guesses` (records `{guess, request_id}`, optional `onGuess`/error code), `wordle/reset`, `wordle/stats` (optional failure status) and makes `voice/sessions` 503. Options include initial guesses/status/answer, a `todayDelayMs` race, a `leakAnswer` adversarial fixture and `statsCode`. `openWordle(page, theme?)` navigates, reveals the rail if needed, clicks the entry until the dialog appears and waits for `data-view != loading`. `wordleVoice(page)` drives the DEV `window.__sarjyWordleVoice` bridge (`finalize`, `spoken`, `state`). Exports the `Mark`, `Guess`, `Status`, `Options`, `VoiceDebugResult`, `VoiceDebugInput` and `VoiceDebug` types and the `DATE`/`STATS` fixtures. |
| [`layoutHarness.ts`](../../../../apps/web/test/support/layoutHarness.ts) | `mockApi` (demo session, conversations, turns, tool calls, settings, voice sessions), `installRuntime` (stores language/theme, mic allow/deny, a fake `VoiceRuntime` exposed as `window.__layoutRuntime` and through `__SARJY_VOICE_RUNTIME_FACTORY__`), `boot`, `startLive`, `showChangeToast`, the geometry helpers `intersects`, `boxOf`, `expectHit`, `hitTarget`, the toast contract constants `TOAST_GAP_MIN`, `TOAST_GAP_MAX`, `CLEARANCE`, and `expectToastClearsDock`/`expectToastInsideViewport`. Used by the layout specs. |
| [`historyHarness.ts`](../../../../apps/web/test/support/historyHarness.ts) | `mockHistory` (list/create/delete/turns/tool-calls/demo session, call counters), `allowMicrophone`, `installFakeRuntime`, `mockSessions`, `gotoHistory` (retries navigation until the hydrated orb appears) and `expectSelectionBackground` (compares against `--surface-raised`). Used by the shell accessibility spec here and by the history specs in the memory-and-context area. |
| [`raceHarness.ts`](../../../../apps/web/test/support/raceHarness.ts) | A deferred fake runtime for connection races: `mockConversations`, `mockSessions({failEnds})`, `installRaceRuntime` exposing `window.__race` (resolve connect, pending checks, connect/disconnect/cancel/sent stats, `startMicFail`, deferred disconnect), `allowMicrophone`, `deferMicrophone` (`window.__permission`) and `ready`. Used by `wordle-runtime-wiring.spec.ts` here and by the voice race specs. |
| [`callStateHarness.ts`](../../../../apps/web/test/support/callStateHarness.ts) | A fake runtime plus `mockSessions` and `simulate(event)` that pushes events to all subscribers; helpers `allowMicrophone`, `installFakeRuntime`, `startCall`, `simulate`. Voice area. |
| [`calmCentreHarness.ts`](../../../../apps/web/test/support/calmCentreHarness.ts) | `VIEWPORTS`, `TURNS`, `simulateRuntime`, `captionContrast`, `expectLiveControlLayout`, `expectHiddenConversationHeading` and `expectCalmCentre` for the chat area. |
| [`voiceCommandHarness.ts`](../../../../apps/web/test/support/voiceCommandHarness.ts) | The voice-command backend: `mockBackend` records settings/action writes; `installFakeRuntime` exposes `window.__emit`; `boot`, `emit`, `command`, `snapshot`, `withPage`; constants `INITIAL_SETTINGS`, `HIDDEN_SETTINGS`, `VOICE_SETTINGS`. Command area. |

[`apps/web/test/memory-harness.ts`](../../../../apps/web/test/memory-harness.ts)
is a top-level memory fixture (`mockApi`, `waitForShell`, `openMemoryPopup`,
`FACTS` and the `Fact`/`VisibilityCall`/`Calls` types) used only by the memory
specs in the sibling area.

## Specs owned by sibling areas

Listed so their coverage is not duplicated here: `call-greeting.spec.ts`,
`call-state.spec.ts`, `voice-call-commands.spec.ts`,
`voice-cleanup-retry.spec.ts`, `voice-command-parity.spec.ts`,
`voice-lifecycle.spec.ts`, `voice-races.spec.ts`,
`voice-races-cleanup.spec.ts`, `calm-centre.spec.ts`, `captions.spec.ts`,
`chat.spec.ts`, `english-first.spec.ts`, `history.spec.ts`,
`history-retry.spec.ts`, `settings-tabs.spec.ts`, `transcript-tab.spec.ts`,
`memory-control.spec.ts`, `memory-panel.spec.ts`,
`memory-panel-recovery.spec.ts`, `memory-popup.spec.ts`,
`memory-scroll.spec.ts`, `orb.spec.ts`, `orb-buffer.spec.ts`,
`orb-cloud.spec.ts` and `orb-muted.spec.ts`. Their maps are in
[`../voice-and-chat/tests.md`](../voice-and-chat/tests.md) and
[`../memory-and-context/README.md`](../memory-and-context/README.md).

## Invariants and gotchas

- The default suite excludes the four gate specs because they need different
  servers and because account mode is off there (`/sign-in` is a 404).
- The auth, expired, production and account configs point
  `API_INTERNAL_URL` at `http://127.0.0.1:1`, so a test cannot pass by reaching
  a real API.
- `playwright.auth-prod.config.ts` must declare `ORIGIN` for its local HTTP
  build: adapter-node otherwise assumes `https`, and a native form POST would
  fail SvelteKit's CSRF self-origin check.
- `playwright.proxy.config.ts` runs the built `build/index.js`; without a prior
  `pnpm build` the server cannot start.
- The auth and expired configs share no state file; each uses its own path
  under `test-results/`, and the specs delete it in `beforeEach`/at start.
- Tests wait for hydration (an orb with a non-`static` renderer, a password
  toggle that flips the input type, a hydrated shell) before asserting, because
  SSR markup exists before Svelte has attached handlers.
- The wordle harness makes `voice/sessions` answer `503`, so a Wordle test never
  depends on a live voice backend.
- The DEV-only `window.__sarjyWordleVoice` bridge exists only in a development
  build; the voice specs that use it run under the default dev-server config.
