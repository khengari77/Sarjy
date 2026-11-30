# Accounts and reviewer routes

Two small, mutually exclusive, feature-flagged groups: account sign-up/sign-in
(routes/accounts.py) and the reviewer invitation exchange (routes/reviewer.py).
Both are identity-provider adapters, so almost every rule here is about bounded
input, attempt limiting and never echoing a credential or a provider message.

Sources: [`apps/api/app/routes/accounts.py`](../../../../apps/api/app/routes/accounts.py)
(`register_account_routes`) and
[`apps/api/app/routes/reviewer.py`](../../../../apps/api/app/routes/reviewer.py)
(`register_reviewer_routes`).

## Where it sits

- The account router is included only when `account_access_enabled`; the reviewer
  router only when `reviewer_access_enabled`. When a mode is off the paths simply
  404 — they are not registered.
- Both groups sit behind the `/v1/` **web-service gate** when
  `development_protected` is on. The four account auth paths are listed in
  `ACCOUNT_PUBLIC_PATHS`, so the account session gate lets them through; the two
  reviewer paths are exempt from the reviewer gate by path.
- Account mode and reviewer mode are mutually exclusive (`Settings` validation),
  so the two groups never both exist.
- Cookies: `sarjy_account` for accounts, `sarjy_demo` for reviewer (and demo)
  identities. Flags on both: HttpOnly, `SameSite=Lax`, `path=/`, Secure when
  `cookie_secure` is set.

Services behind them:
[`apps/api/app/services/accounts.py`](../../../../apps/api/app/services/accounts.py)
(sessions, attempt windows),
[`apps/api/app/services/account_auth.py`](../../../../apps/api/app/services/account_auth.py)
(the credential provider boundary) and
[`apps/api/app/services/reviewer_access.py`](../../../../apps/api/app/services/reviewer_access.py)
(invitations, attempt and creation windows).

## Accounts

Body handling is manual by design. `_body` streams the request and stops at 4096
bytes (422 `ACCOUNT_INPUT_INVALID`), and `_credentials` parses and validates with
`Credentials` **inside** a `try` so the framework's validation errors can never
echo the submitted password. `Credentials` and `OAuthCode` both set
`hide_input_in_errors=True`; `password`/`code_verifier` also set `repr=False`.
`_answers` is a context manager that turns the expected failures into coded
responses: `CredentialsRejected` → its mapped status, `AccountAttemptLimit` →
429 `ACCOUNT_ATTEMPT_LIMIT` with `Retry-After`, and
`CredentialServiceUnavailable`/`SQLAlchemyError` → 503
`ACCOUNT_SERVICE_UNAVAILABLE`. `_error` builds those `HTTPException`s with
`Cache-Control: no-store`.

### Models and helpers

| Symbol | Role |
|---|---|
| `Credentials` | `email` ≤400, `password` ≤400 (hidden), `extra="forbid"` |
| `OAuthCode` | `code` ≤256, `code_verifier` ≤256 (hidden), `extra="forbid"` |
| `_body` | bounded raw body reader (4096 bytes) |
| `_credentials` | parse + normalise: `normalized_email` ≤254, `acceptable_password` (≥8 chars, ≤72 bytes, no NUL) |
| `_oauth_code` | parse + both parameters must match `[A-Za-z0-9._~-]{16,256}` |
| `_keyed` | hash each `(AttemptLimit, value)` into a storage key with `attempt_key(config.web_service_secret, …)`, so no raw address or email is stored |
| `_set_session` | set the `sarjy_account` cookie with the 30-day session TTL |
| `start` | `open_session`, converting a session error to `ACCOUNT_CREDENTIALS_INVALID`, and build the no-store response |
| `enter` | the shared sign-in/sign-up flow (below) |

`STATUS` maps provider codes to HTTP status: 401
`ACCOUNT_CREDENTIALS_INVALID`, 403 `ACCOUNT_EMAIL_UNCONFIRMED`, 409
`ACCOUNT_EXISTS`, 422 `ACCOUNT_PASSWORD_WEAK`/`ACCOUNT_INPUT_INVALID`, 400
`ACCOUNT_OAUTH_FAILED`, 409 `ACCOUNT_OAUTH_EMAIL_TAKEN`.

The limits (`apps/api/app/domain/accounts.py`): 30 failures per source per 10
minutes, 10 per email+source per 10 minutes, 60 sign-ups per source per hour.
They are **failure** counters: a success forgives the source and email+source
attempts, and success does not forgive sign-up attempts. There is deliberately no
per-email-only limit — it would let a stranger lock an owner out.

### `POST /v1/auth/sign-up` — `sign_up`

Public. `enter(..., new=True)`: record the source, email+source and sign-up
attempts, call `credentials.sign_up` (no transaction is held across the provider
call), forgive the two failure windows, then `start` (open a session and set the
cookie). Response **200** `{"id": identity_id}` with `Cache-Control: no-store`.

Tables: `account_attempt_windows`, `accounts`, `identities`, `account_sessions`.
Each success opens a new session and revokes the session behind the previous
cookie token, so a stolen old cookie stops working.

### `POST /v1/auth/sign-in` — `sign_in`

Same flow with `new=False`, so no sign-up counter. `credentials.sign_in`,
forgive source and email+source, open the session. Same response, tables and
errors as sign-up minus the sign-up-specific provider codes.

### `POST /v1/auth/oauth/exchange` — `oauth_exchange`

Public. `_oauth_code` validates the pair, then the route records the source
attempt and, separately, the sign-up attempt (a provider sign-up counts against
both caps), calls `credentials.exchange_code(code, verifier)`, and forgives only
the **source** attempt before opening the session. Errors include 400
`ACCOUNT_OAUTH_FAILED` and 409 `ACCOUNT_OAUTH_EMAIL_TAKEN`.

### `POST /v1/auth/sign-out` — `sign_out`

Public. `close_session` revokes the session behind the `sarjy_account` cookie if
it is valid; a missing or invalid token is a silent no-op. Always returns **200**
`{"ok": true}`, no-store, and deletes the cookie with the same flags it was set
with. A database failure is 503.

### `GET /v1/auth/session` — `session`

Not public: the account gate already requires a live session and the handler
calls `authorize_account` again (the second line of defence). Returns
`{"id": identity_id}` no-store; 401 `ACCOUNT_SESSION_REQUIRED`; 503
`ACCOUNT_SERVICE_UNAVAILABLE`. Tables: `account_sessions` joined to
`accounts`/`identities`.

## Reviewer access

The reviewer middleware exempts both methods on `/v1/reviewer/session`
(`_reviewer_gate_exempt` is path-based, not method-based), so these handlers are
the only gate on those paths.

Body and token handling: `_bounded_body` streams up to 1024 bytes and raises 413
`REVIEWER_REQUEST_TOO_LARGE`; `_invitation_token` parses JSON, requires an object
whose keys are exactly `{"invitation_token"}`, and requires `valid_token_shape`
(43 characters of `[A-Za-z0-9_-]`). Any failure is `_denied()` → 403
`REVIEWER_ACCESS_DENIED`, so a malformed request cannot distinguish "wrong
shape" from "bad invitation".

`attempt_source` builds the limiter bucket. The web proxy holds the
web-service secret and overwrites `x-reviewer-source` from the socket peer; the
function accepts that header only when `x-web-service-secret` matches
(`secret_matches`), normalises it as an IP address, and otherwise falls back to
the immediate peer address. A malformed or spoofed value therefore never creates
an attacker-chosen bucket. `_limit_error` maps `ReviewerLimitExceeded` to 429
`REVIEWER_ADMISSION_LIMIT` with `Retry-After`; `_unavailable` maps database
errors to 503 `REVIEWER_UNAVAILABLE`.

### `POST /v1/reviewer/session` — `create_reviewer_session`

Flow: read the invitation token, `record_attempt` per source and globally (60
per source per minute, 600 globally; successful exchanges are counted too,
because the limiter bounds request volume, not failures), then `admit`:

- lock the invitation and reject missing/revoked/expired links;
- an existing valid reviewer cookie is preserved, even when another invitation is
  presented — the response has no `Set-Cookie` in that case;
- otherwise claim a lifetime identity slot (`identities_created <
  max_identities`, default 8) and an hourly creation slot (30/hour), create an
  `identities` row with a 7-day expiry and the invitation id, and return a fresh
  43-character cookie token.

Response **200** `{"id","expires_at"}` no-store; `Set-Cookie sarjy_demo` only
when a new identity was created. Tables: `reviewer_invitations`,
`reviewer_attempt_windows`, `reviewer_source_attempt_windows`,
`reviewer_creation_windows`, `identities`.

Idempotency: an existing valid cookie returns its identity without minting
another, and the counters bound creation even under repeated invites.

### `GET /v1/reviewer/session` — `read_reviewer_session`

`authorize` on the `sarjy_demo` cookie: 401 `REVIEWER_SESSION_REQUIRED` for a
missing, expired or legacy non-reviewer identity; 403 `REVIEWER_ACCESS_DENIED`
for a revoked/expired invitation; 503 `REVIEWER_UNAVAILABLE` for a database
error. Response **200** `{"id","expires_at"}` no-store. Tables: `identities`,
`reviewer_invitations`.

## Invariants and gotchas

- **Deny by default.** The account gate only lets through the paths in
  `ACCOUNT_PUBLIC_PATHS`; a new `/v1/` route is closed in account mode until
  listed. Reviewer paths are exempt by explicit pattern, not by method.
- **Nothing provider-supplied escapes.** `_answers` converts every expected
  failure to a code, and credentials are parsed by hand.
- **No raw identifiers in attempt windows** — they are HMAC-derived keys.
- **`Retry-After` accompanies every 429** in both groups.
- **Account end-call is not exempt.** `POST /v1/voice/sessions/{id}/end` is
  exempt from the reviewer gate but needs a live account session in account mode;
  only the reviewer path has the revoked-invitation fallback (see
  [`voice-sessions.md`](voice-sessions.md)).
- **Feature-off is a 404**, so a client cannot tell a disabled deployment from a
  missing path.

## Symbol map

| Symbol | Role | Inputs → outputs |
|---|---|---|
| `register_account_routes` | account composition | app, config, db, clock, credential provider → registers the five auth handlers and defines `start`/`enter` |
| `register_reviewer_routes` | reviewer composition | app, config, db, clock → registers `create_reviewer_session` and `read_reviewer_session` |
| `sign_up`, `sign_in`, `oauth_exchange`, `sign_out`, `session` | account handlers | request/db → identity response, cookie, or coded error |
| `create_reviewer_session`, `read_reviewer_session` | reviewer handlers | request/db → identity + optional cookie, or coded error |

## Tests

`tests/test_accounts.py`, `tests/test_web_accounts.py`,
`tests/test_reviewer_access.py`, `tests/test_reviewer_access_postgres.py`,
`tests/test_development_access.py`, `tests/test_web_access.py`,
`tests/test_identity.py`.
