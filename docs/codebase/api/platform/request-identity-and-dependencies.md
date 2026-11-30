# Request identity: dependencies, accounts and the credential provider

Every request that reaches a route handler gets exactly one database session and,
if it is a `/v1/` request, exactly one owner identity. This file documents the
module that builds those dependencies
([`dependencies.py`](../../../../apps/api/app/dependencies.py)), the service that
owns durable accounts and revocable sessions
([`accounts.py`](../../../../apps/api/app/services/accounts.py)), and the Supabase
Auth boundary that verifies a password or exchanges a PKCE code
([`account_auth.py`](../../../../apps/api/app/services/account_auth.py)). The
gates that run *before* these dependencies are in
[`composition-and-lifecycle.md`](composition-and-lifecycle.md); reviewer
invitations are in [`reviewer-access.md`](reviewer-access.md).

---

## `apps/api/app/dependencies.py` — request dependencies

### Purpose

Defines the four FastAPI dependencies once per application and binds them to the
app's session factory and clock: the request session, the owner identity, the
narrower cleanup identity, and the conversation-ownership check. Authentication
mode is read from `Settings` at construction time, so a dependency's branch never
changes while the app runs.

### Where it sits

Called by `main.create_app`, which passes the returned tuple to every route
registration. It calls `accounts.authorize_account`,
`reviewer_access.authorize`/`cleanup_identity` and
`authorization.owned_conversation`, and reads `identities`, `accounts`,
`account_sessions` and `conversations`. `database` and `identity` run on every
`/v1` request (HOT); `owned` runs on every conversation-scoped request.

### Cookies

- `COOKIE = "sarjy_demo"` — demo or reviewer identity cookie.
- `ACCOUNT_COOKIE = "sarjy_account"` — account session cookie.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `_reviewer_user` | Resolves a reviewer identity, or the cleaner cleanup identity when `cleanup=True`. | session, token, clock value, `cleanup` flag -> `Identity` | `ReviewerSessionRequired` → `HTTPException(401, {"code": "REVIEWER_SESSION_REQUIRED"})`; `ReviewerAccessDenied` → 403 `REVIEWER_ACCESS_DENIED`; `SQLAlchemyError` → 503 `REVIEWER_UNAVAILABLE`. Any other exception propagates. |
| `_account_user` | Resolves an account-session identity. | session, token, clock value -> `Identity` | `AccountSessionRequired` → 401 `ACCOUNT_SESSION_REQUIRED`; `SQLAlchemyError` → 503 `ACCOUNT_SERVICE_UNAVAILABLE`. |
| `_demo_user` | Looks up an `Identity` by the SHA-256 of the cookie and checks its expiry. | session, token -> `Identity` | Missing or expired → 401 `DEMO_SESSION_REQUIRED`. Uses the wall clock (`datetime.now(UTC)`), not the injected clock. |
| `_database_dependency` | Returns the async generator dependency that opens one `AsyncSession` and closes it after the response. | session factory -> dependency | One session per request; the dependency never commits on its own. |
| `_identity_dependency` | Chooses the owner by configured mode. | `Settings`, clock, database dependency -> dependency | Account mode reuses `request.state._account_identity` when the gate already authorized, else calls `_account_user`; reviewer mode calls `_reviewer_user(cleanup=False)`; otherwise `_demo_user`. |
| `_cleanup_dependency` | The end-call variant of the identity dependency. | `Settings`, clock, database dependency -> dependency | Reviewer mode uses `cleanup=True`: `cleanup_identity` ignores invitation revocation and expiry, but the identity itself must be unexpired and reviewer-linked. Account mode authorizes normally; demo mode is `_demo_user`. |
| `_owned_dependency` | Returns `owned(conversation_id, user, db)`. | none -> dependency | Delegates to `owned_conversation`; a missing, foreign or deleted conversation becomes 404 `CONVERSATION_NOT_FOUND`. |
| `build_dependencies` | Builds the database dependency first, then the identity and cleanup dependencies over it, plus `owned`. | session factory, `Settings`, clock -> `(database, identity, cleanup_user, owned)` | The same session factory is shared by all four; a test that injects a factory gets all of them. |

### Invariants and gotchas

- The account gate and the identity dependency deliberately share one lookup: the
  gate writes `request.state._account_identity` and the dependency returns it.
  A route that the gate skips (a public auth path, or account mode off) falls
  back to authorizing in the dependency.
- Reviewer mode re-reads the invitation on every dependency call, so a revoked
  reviewer is denied even though the gate already passed for the same request.
- Only `_demo_user` bypasses the injected clock: it compares the identity's
  expiry with `datetime.now(UTC)`. `_cleanup_dependency` uses the injected
  `clock()` for account and reviewer modes and calls `_demo_user` only in demo
  mode, so tests that freeze the clock exercise the account and reviewer paths;
  the demo expiry check always uses wall time.
- Ownership has exactly one definition; `tests/test_architecture.py` asserts the
  app declares `owned_conversation` only once.

### Tests

`tests/test_accounts.py`, `tests/test_reviewer_access.py`,
`tests/test_day2_boundaries.py`, `tests/test_identity.py`,
`tests/test_architecture.py`.

---

## `apps/api/app/services/accounts.py` — durable accounts and sessions

### Purpose

Owns durable accounts, revocable account sessions and the durable attempt
counters that bound sign-up and sign-in. Only digests are stored: the SHA-256 of
a session token, and keyed HMAC digests of the address/source used for counting.

### Where it sits

Called by `routes/accounts.py` (sign-up, sign-in, sign-out, session read, OAuth
exchange), by `main._account_gate` and `dependencies._account_user`, and by
`routes/system.py` for the account-mode demo-session echo. It calls the policy
helpers in `app/domain/accounts.py` and
`infrastructure.upsert.insert_ignore`. Tables: `identities`, `accounts`,
`account_sessions`, `account_attempt_windows`. On the account gate path, so HOT
in account mode.

### Walkthrough

A sign-in or sign-up (`routes/accounts.py::enter`) does, in order:

1. Parse the body and normalize the email.
2. `record_attempts` counts one attempt against the source, the email+source and
   (for sign-up) the sign-up window, durably and before any provider call. A
   refused limit rolls back and raises `AccountAttemptLimit`.
3. The provider call happens with **no open transaction**; a successful answer
   calls `forgive_attempts` to give the source/email attempts back.
4. `open_session` finds or creates the account, deletes that account's dead
   sessions, mints a new token, stores its digest and revokes the previous
   cookie's session. The route sets the `sarjy_account` cookie.

`authorize_account` is the read side used by the gate and dependency: one join
from `Identity` to `Account` to `AccountSession` on the token digest, requiring
an unrevoked, unexpired session and an enabled account.

```mermaid
sequenceDiagram
    participant R as routes/accounts.py
    participant S as accounts.py
    participant W as account_attempt_windows
    participant P as credential provider
    participant T as accounts / sessions tables
    R->>S: record_attempts(db, keyed limits, now)
    S->>W: delete windows older than 1 day, insert-ignore, conditional +1
    alt a limit is reached
        S-->>R: rollback + AccountAttemptLimit(retry_after)
    end
    R->>P: sign_in / sign_up / exchange_code
    P-->>R: provider user id (or a coded failure)
    R->>S: forgive_attempts(db, source and email limits, now)
    R->>S: open_session(db, auth_user_id, previous_token, now)
    S->>T: find/create account, delete dead sessions, insert digest, revoke old
    S-->>R: (Identity, raw token)
```

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `AccountSessionRequired` | Signals "no live account session". | — | Mapped to 401 `ACCOUNT_SESSION_REQUIRED` by the gate and dependency; also raised for a disabled account during `open_session`. |
| `AccountAttemptLimit` | Signals a durable attempt limit was reached. | `retry_after: int` -> exception | Message `ACCOUNT_ATTEMPT_LIMIT`; routes map it to 429 with a `Retry-After` header. |
| `token_digest` | SHA-256 hex of a token. | `str` -> 64-char hex | The raw session token is never stored. |
| `attempt_key` | HMAC-SHA256 of `"{limit.name}:{value}"` keyed by the server secret. | secret, `AttemptLimit`, value -> hex digest | Keeps raw emails and addresses out of the database and makes buckets unguessable; the route keys it with `config.web_service_secret`. |
| `record_attempts` | Prunes expired windows, insert-ignores a zero row per key/window, then increments each only while `attempts < limit.attempts`; commits at the end. | session, `[(key, AttemptLimit)]`, datetime -> `None` | "Count one attempt against every limit, durably and before any provider call, or against none." `rowcount != 1` on any key rolls back the whole transaction and raises. |
| `forgive_attempts` | Decrements each keyed window while `attempts > 0`. | session, list, datetime -> `None` | Does not commit; the caller's next commit (inside `open_session`) makes it durable. A success gives the attempt back so shared addresses do not exhaust each other. |
| `open_session` | Finds or creates the account, rejects a disabled one, deletes that account's revoked/expired sessions, mints a 32-byte URL-safe token, stores its digest with `SESSION_TTL`, revokes the presented token, and returns the account's identity plus the new raw token. | session, `auth_user_id`, `previous_token`, datetime -> `(Identity, token)` | One durable identity per account. `AccountSessionRequired` for a disabled account (after a rollback). The identity's own token hash is random and discarded — accounts are reachable only through sessions. |
| `_create_account` | Creates an `Identity` with `IDENTITY_EXPIRY`, flushes, then insert-ignores the `Account` on `auth_user_id`. | session, provider id, datetime -> `Account` | If a concurrent first sign-in won (`rowcount != 1`), the losing identity is deleted and the winner's account is read. |
| `authorize_account` | Validates the token shape, then selects the identity through `Account` and `AccountSession` requiring the digest, `revoked_at IS NULL`, a future expiry and `Account.disabled_at IS NULL`. | session, cookie, datetime -> `Identity` | Any miss raises `AccountSessionRequired`; a bad token shape never reaches the database. |
| `close_session` | Revokes the presented token and commits. | session, cookie, datetime -> `None` | Only unrevoked rows update, so it is idempotent; an invalid token shape is a no-op. |
| `_revoke` | `UPDATE account_sessions SET revoked_at = now WHERE token_hash = digest AND revoked_at IS NULL`. | session, token, datetime -> `None` | Does not commit; `open_session` and `close_session` own the commit. |

Constants: `IDENTITY_EXPIRY = "9999-12-31T00:00:00+00:00"` (the account identity
outlives any single session). The policy constants come from
`app/domain/accounts.py`: `SESSION_TTL` (30 days), `ATTEMPT_RETENTION` (1 day),
`SOURCE_LIMIT` (30 per 10 minutes), `EMAIL_SOURCE_LIMIT` (10 per 10 minutes) and
`SIGN_UP_LIMIT` (60 per hour). The domain comment explains that limits count
failures only and that there is deliberately no email-only limit, because it
would let a stranger lock an owner out.

### Error mapping

`routes/accounts.py` maps `CredentialsRejected` codes to 400/401/403/409/422
(`ACCOUNT_OAUTH_FAILED` is the 400), `AccountAttemptLimit` to 429 plus
`Retry-After`, and `CredentialServiceUnavailable`/`SQLAlchemyError` to 503
`ACCOUNT_SERVICE_UNAVAILABLE`. `open_session`'s disabled-account
`AccountSessionRequired` is re-raised as `CredentialsRejected("ACCOUNT_CREDENTIALS_INVALID")`
by the route, so a disabled account cannot even sign in.

### Invariants and gotchas

- Attempt counting is durable and precedes the provider call, so a process
  restart cannot reset a limiter, and a provider outage still counts.
- A successful sign-in gives back the source and email attempts but not the
  sign-up attempt; for OAuth only the source attempt is given back, as the route
  comment says ("a success gives back only the source attempt").
- The signed-in user's `Identity.token_hash` is random and never handed out, so
  account identities cannot be used as `sarjy_demo` cookies.
- Dead sessions are deleted only for the account that just signed in, so each
  sign-in clears that account's revoked and expired rows and the table does not
  accumulate one dead row per login.

### Tests

`tests/test_accounts.py`, `tests/test_web_accounts.py`,
`tests/test_reviewer_access.py` (mode interaction), `tests/test_migrations.py`
(tables and foreign keys), `tests/test_development_access.py` (auth paths behind
the web-service gate).

---

## `apps/api/app/services/account_auth.py` — Supabase credential provider

### Purpose

A thin Supabase Auth client: verify a password, create an account, or exchange a
PKCE authorization code, and return the provider user id. It maps provider error
codes to the application's own codes and never persists, logs or reflects a
credential.

### Where it sits

Constructed in `main.create_app` as `SupabaseCredentials(config.supabase_url,
config.supabase_publishable_key)` and injected into `routes/accounts.py` as a
`CredentialProvider`. It calls no database and no other service; it talks to
`{base_url}/auth/v1/*` with the publishable key in the `apikey` header. Tests
substitute a fake provider through the `credentials` argument of `create_app`.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `CredentialsRejected` | "The provider answered, and the answer is no." | our `code` -> exception | The code is always ours, never the provider's text. Routes map it to an HTTP status. |
| `CredentialServiceUnavailable` | No usable answer: timeout, transport failure, throttling, unexpected body or an unusable user id. | — | Routes map it to 503. |
| `CredentialProvider` | Protocol declaring `sign_up`, `sign_in` and `exchange_code`, each returning the provider user id. | — | The test seam (`tests/test_accounts.py` substitutes a fake). |
| `SupabaseCredentials` | Constructor stores the trailing-slash-stripped base URL, the publishable key and an optional `httpx` transport. | `base_url`, `publishable_key`, keyword `transport` -> instance | The key is a publishable key because `Settings.validate_account_access` requires the `sb_publishable_` prefix. |
| `SupabaseCredentials.sign_up` | POSTs `/auth/v1/signup` and requires an `access_token` in the answer. | email, password -> provider user id | A missing token means the project still requires email confirmation: `CredentialsRejected("ACCOUNT_EMAIL_UNCONFIRMED")`. |
| `SupabaseCredentials.sign_in` | POSTs `/auth/v1/token?grant_type=password`. | email, password -> provider user id | Uses `SIGN_IN_CODES`. |
| `SupabaseCredentials.exchange_code` | POSTs `/auth/v1/token?grant_type=pkce` with `{auth_code, code_verifier}`. | code, verifier -> provider user id | If the answer shows an `email` identity linked with another provider, raises `CredentialsRejected("ACCOUNT_OAUTH_EMAIL_TAKEN")`; the comment explains Supabase auto-links same-email identities, so an account with a password must use that password. Uses `OAUTH_CODES`. |
| `SupabaseCredentials._post` | Sends `{email, password}` through `_send`. | path, email, password, codes -> body dict | — |
| `SupabaseCredentials._send` | Opens a short-lived `httpx.AsyncClient` (8 s timeout, no redirects), POSTs with the `apikey` header, parses a bounded JSON object and maps provider errors. | path, payload, codes -> body dict | Success only for HTTP 200 with a dict body. A known `error_code`/`error` with status 400/401/403/409/422 raises `CredentialsRejected(our code)`. Everything else logs only the exception class or the HTTP status and raises `CredentialServiceUnavailable`. |
| `_object` | Returns the JSON object body or `None`. | response -> dict or `None` | Rejects bodies over 64 KiB, invalid JSON and non-dict JSON. |
| `_linked_email_and_provider` | True when `body["user"]["identities"]` lists an `email` provider plus at least one other provider. | body -> `bool` | Defensive `isinstance` checks; an unknown shape returns `False`. |
| `_user_id` | Returns `body["user"]["id"]` when it is a string of 1..64 characters. | body -> `str` | Otherwise raises `CredentialServiceUnavailable`. |

Constants: `TIMEOUT_SECONDS = 8.0`, `MAX_RESPONSE_BYTES = 64 * 1024`, and the
three error-code maps `SIGN_UP_CODES`, `SIGN_IN_CODES`, `OAUTH_CODES`. `__all__`
exports the protocol, both exceptions and `SupabaseCredentials`.

### Invariants and gotchas

- No credential is logged: the transport-failure log line contains only the
  exception class, and the unexpected-answer line only the HTTP status.
- A success requires both HTTP 200 *and* a parsable dict; a 200 with an HTML body
  is unavailable, not success.
- Provider text never reaches the client; only the mapped code does.
- The client is created per call (`async with httpx.AsyncClient(...)`), so there
  is no parked connection between sign-ins.

### Tests

`tests/test_accounts.py` (exact request shape, refusal mapping, unexpected
answers, transport failure logs no credential, email confirmation still
required, OAuth email-taken), `tests/test_web_accounts.py` (provider round trip),
`tests/test_accounts.py::test_the_exchange_is_closed_to_callers_without_the_web_secret`
(the OAuth exchange requires the web secret), and
`tests/test_development_access.py` (`test_protection_fails_closed` and
`test_api_requires_proxy_secret_and_disables_docs` cover `/v1/demo-session` and
the hidden docs, not the exchange).
