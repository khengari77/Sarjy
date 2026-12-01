# Request gate and admission modes

This module group decides who may see the app. `apps/web/src/hooks.server.ts`
is the single SvelteKit `handle` hook: it implements the unprotected and account
gates and adds the security headers. `apps/web/src/lib/auth/` holds the policy
modules, namely strict mode parsing, the same-origin redirect rule and the
server-side guard wiring, plus the shared entry and sign-out components and the
small CSS that styles them. The shared-token door, the reviewer invitation door
and the signed review-session cookie were removed once accounts (#211) and OAuth
(#220) replaced them; this page documents only what remains.

## Where it sits

`hooks.server.ts` runs on every request, so it is on the path to the first
paint and on the call-start path (a page or data request must clear the gate
before the voice session can begin). The web edge holds no persistent state of
its own: the account session lives in the Python API and the cookie is the only
client-side piece. Accounts and the data itself are owned by the Python API.

## The two admission modes

| mode | switch | what the edge does |
| --- | --- | --- |
| unprotected (local development) | `DEVELOPMENT_PROTECTED` unset or `false`, `ACCOUNT_ACCESS_ENABLED` not `true` | `handle` returns `resolve(event)` immediately: no gate, no redirects, no security headers. The API uses the `sarjy_demo` cookie. |
| accounts | `DEVELOPMENT_PROTECTED=true`, `ACCOUNT_ACCESS_ENABLED=true` | asks the API about the account cookie on every page request and exempts `/api/`; details in [`accounts-and-oauth.md`](accounts-and-oauth.md). |

Any other combination does not boot. `assertAccessConfigured()` is called at
module load of `hooks.server.ts` (the hook imports the guard) and throws
`ACCOUNT_ACCESS_CONFIGURATION_INVALID` when either switch is on without the
other (so `DEVELOPMENT_PROTECTED=true` without accounts refuses to boot, and so
does account mode without protection) or when `WEB_SERVICE_SECRET` is empty, so a
misconfigured deployment fails boot instead of serving.

## hooks.server.ts

File: [`apps/web/src/hooks.server.ts`](../../../../apps/web/src/hooks.server.ts).

`handle` is the only export. Module-private constants are `PUBLIC_PATHS`
(`/healthz`, `/logout`, `/favicon.ico`, `/favicon.svg`, `/favicon.png`,
`/robots.txt`) and `PUBLIC_PREFIXES` (`/_app/`, `/@vite/`, `/@fs/`, `/@id/`,
`/node_modules/`, `/src/`, `/.svelte-kit/`).

Helpers:

- `isPublic(pathname)` — exact public path or a public prefix.
- `isPageRequest(request)` — GET or HEAD whose `Accept` contains `text/html`.
- `secure(response)` — sets `referrer-policy: same-origin` for HTML and
  `no-referrer` otherwise, and `cache-control: no-store` for HTML, a redirect
  carrying `Location`, or any response with `set-cookie`. The comment explains
  both choices: a `no-referrer` document sends `Origin: null` on native form
  posts and fails SvelteKit's production CSRF check, and `no-store` must have
  one owner so a load and a form action do not both set it.
- `nextPath(pathname, search)` — removes a `token` query parameter (old
  shared-token links) from the query and rebuilds the path.
- `refused(status, message)` and `redirected(location)` — small responses with
  `no-store`/`no-referrer`; redirects are `303`.

### Account gate

`accountGate` is what `handle` runs when protection is on:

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
| `handle` | The single SvelteKit handle hook. | `{event, resolve}` -> `Response` | Unprotected passes through; otherwise it delegates to `accountGate`. Importing the hook runs `assertAccessConfigured()` for the boot check. |

## guard.server.ts

File: [`apps/web/src/lib/auth/guard.server.ts`](../../../../apps/web/src/lib/auth/guard.server.ts).
Server-only wiring between `$app/env/private`, the pure policy modules and the
cookies.

At module load it computes `protectedMode` with `parseProtectedMode` and throws
`DEVELOPMENT_PROTECTED must be set explicitly when ORIGIN is not localhost`
when the variable is unset and `process.env.ORIGIN` is not a local host. The
comment: a deploy that forgets the flag but configures a real origin must not
serve unprotected.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `protectedMode` | Parsed `DEVELOPMENT_PROTECTED`. | — | `boolean`; throws on an ambiguous value. |
| `accountMode` | Account switch. | — | `parseAccountMode(ACCOUNT_ACCESS_ENABLED)`. |
| `assertAccessConfigured` | Boot assertions. | — -> `void` | Returns when neither switch is on. Otherwise throws `ACCOUNT_ACCESS_CONFIGURATION_INVALID` unless both `protectedMode` and `accountMode` hold and `WEB_SERVICE_SECRET` is set, then `ACCOUNT_ACCESS_REQUIRES_ADDRESS_HEADER` without `process.env.ADDRESS_HEADER`, then `ACCOUNT_OAUTH_REQUIRES_HTTPS` when providers are configured and the Supabase URL is not `https:` (or `http:` on localhost/127.0.0.1). |

Private helpers: `protectedSetting` and `isSafeSupabaseUrl`.

## config.ts and redirect.ts

Files:
[`config.ts`](../../../../apps/web/src/lib/auth/config.ts),
[`redirect.ts`](../../../../apps/web/src/lib/auth/redirect.ts). Both pure.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `PROTECTED_MODE_ERROR` | Exact error copy for a bad switch. | — | `DEVELOPMENT_PROTECTED must be exactly "true" or "false"`. |
| `parseProtectedMode` | Parses the gate switch. | `string \| null \| undefined` -> `boolean` | `'true'` -> true; `'false'`, unset or null -> false; anything else throws. |
| `parseAccountMode` | Parses the account switch with the same strictness. | `string \| null \| undefined` -> `boolean` | Throws `ACCOUNT_ACCESS_ENABLED must be exactly "true" or "false"`. |
| `isLocalOrigin` | Whether an ORIGIN is a developer machine. | `string \| undefined` -> `boolean` | Missing/empty is local; only `localhost`, `127.0.0.1` and `::1`; an unparseable value is not local. |
| `safeNextPath` | Sanitises a post-login destination. | `string \| null \| undefined` -> `string` | Returns a same-origin absolute path or `/`. Rejects non-`/` starts, `//`, `/\`, any backslash, control characters and DEL, a URL that resolves off `https://sarjy.invalid`, a pathname that no longer starts with `/` or starts with `//`, and exactly `/logout`. Removes a `token` query parameter; keeps `search` and `hash`. |

## The shell layout and entry styling

Files:
[`routes/+layout.server.ts`](../../../../apps/web/src/routes/+layout.server.ts).

`+layout.server.ts` returns `{protectedMode}` for every page, so the shell knows
whether to offer sign-out. It does no gating; pages are gated in
`hooks.server.ts`. The root `routes/+page.server.ts` that used to host the
no-JavaScript token form no longer exists.

`lib/auth/entry.css` styles the account entry surface (`AccountForm.svelte`): a
radial gradient over `--bg-app`, a blurred orb, a frosted panel, fields,
buttons, the password toggle and the error line, all from tokens, with 44 px
controls.

## Logout and the sign-out control

Files: [`routes/logout/+server.ts`](../../../../apps/web/src/routes/logout/+server.ts),
[`SignOut.svelte`](../../../../apps/web/src/lib/auth/SignOut.svelte),
[`signout.css`](../../../../apps/web/src/lib/auth/signout.css).

`GET` answers `303 /` without clearing anything in account mode, because another
site can make a browser follow a link and only the form signs out; without
accounts it runs the shared logout. `POST` always runs the shared logout: in
account mode it calls `leaveAccount(cookies)` and answers `303 /sign-in`;
without accounts there is nothing to end and it answers `303 /`. Both answers
carry `no-store` and `no-referrer`.

`SignOut.svelte` is a `POST /logout` form containing one 44 px icon button with
`aria-label="Sign out"`. It imports `signout.css`, which makes the form
`display: contents` and draws a single tooltip from the accessible name on
hover/focus, with no native `title`.

## Invariants and gotchas

- Fail closed: an ambiguous switch, protection without accounts, accounts
  without protection, a missing web-service secret or a missing
  `ADDRESS_HEADER` throws at boot.
- `/api/` is exempt at the edge in account mode, because the API authorises each
  call there.
- `GET /logout` only redirects in account mode; the sign-out form is a POST.
- `secure()` owns `cache-control: no-store` for HTML, redirects and
  session-issuing responses; a load must not set it again.
- Unprotected development adds no gate and no security headers.

## Tests

- `apps/web/src/lib/auth/config.test.ts` — accepted values, ambiguous values,
  local and remote origins.
- `apps/web/src/lib/auth/redirect.test.ts` — the `safeNextPath` table.
- `tests/test_web_accounts.py` — starts the built server against the API: the
  gate, the refusal to boot a protected deployment without accounts, and the
  account flows end to end.
