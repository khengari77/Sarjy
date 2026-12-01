# Accounts routes

The feature-flagged account group: sign-up, sign-in, OAuth exchange, sign-out and
session inspection (routes/accounts.py). It is an identity-provider adapter, so
almost every rule here is about bounded input, attempt limiting and never echoing a
credential or a provider message.

Source: [`apps/api/app/routes/accounts.py`](../../../../apps/api/app/routes/accounts.py)
(`register_account_routes`).

## Where it sits

- The account router is included only when `account_access_enabled`. When account
  mode is off the paths simply 404 — they are not registered.
- It sits behind the `/v1/` **web-service gate** when `development_protected` is
  on. The four account auth paths are listed in `ACCOUNT_PUBLIC_PATHS`, so the
  account session gate lets them through.
- Cookie: `sarjy_account`. Flags: HttpOnly, `SameSite=Lax`, `path=/`, Secure when
  `cookie_secure` is set.

Services behind them:
[`apps/api/app/services/accounts.py`](../../../../apps/api/app/services/accounts.py)
(sessions, attempt windows) and
[`apps/api/app/services/account_auth.py`](../../../../apps/api/app/services/account_auth.py)
(the credential provider boundary).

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
| `attempt_source` | the limiter bucket for a request. The web proxy holds the web-service secret and overwrites `x-client-source` from the socket peer; the function accepts that header only when `x-web-service-secret` matches (`secret_matches`), normalises it as an IP address, and otherwise falls back to the immediate peer address, so a malformed or spoofed value never creates an attacker-chosen bucket |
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

## Invariants and gotchas

- **Deny by default.** The account gate only lets through the paths in
  `ACCOUNT_PUBLIC_PATHS`; a new `/v1/` route is closed in account mode until
  listed.
- **Nothing provider-supplied escapes.** `_answers` converts every expected
  failure to a code, and credentials are parsed by hand.
- **No raw identifiers in attempt windows** — they are HMAC-derived keys.
- **`Retry-After` accompanies every 429.**
- **End-call needs a live session.** `POST /v1/voice/sessions/{id}/end` is not
  exempt from the account gate (see [`voice-sessions.md`](voice-sessions.md)).
- **Feature-off is a 404**, so a client cannot tell a disabled deployment from a
  missing path.

## Symbol map

| Symbol | Role | Inputs → outputs |
|---|---|---|
| `register_account_routes` | account composition | app, config, db, clock, credential provider → registers the five auth handlers and defines `start`/`enter` |
| `sign_up`, `sign_in`, `oauth_exchange`, `sign_out`, `session` | account handlers | request/db → identity response, cookie, or coded error |

## Tests

`tests/test_accounts.py`, `tests/test_web_accounts.py`,
`tests/test_development_access.py`, `tests/test_identity.py`.
