# Reviewer access

Reviewer mode lets invited people try the product without an account. This file
documents
[`apps/api/app/services/reviewer_access.py`](../../../../apps/api/app/services/reviewer_access.py),
which generates invitation and identity tokens, stores only their SHA-256
digests, admits a browser through a short invitation exchange, authorizes the
resulting cookie on later requests, and owns the short transactions that make
limits and revocation authoritative across API processes on both SQLite and
PostgreSQL. The gate that calls it on every `/v1` request is
`_reviewer_gate` in [`composition-and-lifecycle.md`](composition-and-lifecycle.md);
the endpoints are in
[`../routes/accounts-reviewer-routes.md`](../routes/accounts-reviewer-routes.md).

## Where it sits

Called by:

- `main._reviewer_gate` — `authorize` on every `/v1` request in reviewer mode;
- `dependencies._reviewer_user` — `authorize` (normal requests) and
  `cleanup_identity` (the end-session route);
- `routes/reviewer.py` — `record_attempt` + `admit` on `POST /v1/reviewer/session`,
  `authorize` on `GET /v1/reviewer/session`;
- `routes/system.py` — the demo-session endpoint echoes an existing reviewer
  identity but never mints one;
- `scripts/reviewer_invitations.py` — `create_invitation`, `list_invitations`,
  `revoke_invitation` for operators.

Tables: `reviewer_invitations`, `identities`, `reviewer_attempt_windows`,
`reviewer_source_attempt_windows`, `reviewer_creation_windows`. The reviewer gate
makes it HOT in reviewer mode.

## Constants

`TOKEN_BYTES = 32`, `TOKEN_PATTERN = ^[A-Za-z0-9_-]{43}$`, `IDENTITY_TTL = 7
days`, `INVITATION_TTL = 72 hours`, `SOURCE_ATTEMPT_LIMIT = 60` per source per
minute, `ATTEMPT_LIMIT = 600` globally per minute (a backstop no single source
can reach alone), `CREATION_LIMIT = 30` identities per invitation per hour,
`DEFAULT_MAX_IDENTITIES = 8`, `MAX_IDENTITIES_LIMIT = 50`.

## Walkthrough

**Admission** (`POST /v1/reviewer/session`). The route first bounds and parses
the body, then calls `record_attempt(db, now, source)`; that counts the attempt
per source and globally, committing both counters *before* the invitation is
looked at, so a flood cannot bypass the limiter by sending bad tokens. It then
calls `admit(db, cookie_token, invitation_token, now)`:

1. Select the invitation by `token_hash` `FOR UPDATE`. Missing, revoked or
   expired → `ReviewerAccessDenied` (the same answer in all three cases, so the
   response reveals nothing).
2. If the presented cookie is a live identity, keep its owner: a legacy demo
   identity (no `invitation_id`) or a dead invitation is denied rather than
   rebound. Nothing is created and `cookie_token` stays `None`.
3. Otherwise `_claim_creation` takes the lifetime identity slot first, then the
   hourly window, and the service mints a 7-day identity carrying the
   invitation id and returns the raw cookie token.

**Authorization** (`authorize`). Look the identity up by digest; require an
unexpired expiry and a non-null `invitation_id`; then re-read the invitation and
require `invitation_active`. A dead invitation raises `ReviewerAccessDenied`, so
revocation and expiry deny subsequent reads, actions and new calls. A missing or
expired identity (including a legacy demo identity) raises
`ReviewerSessionRequired`.

**Cleanup exception** (`cleanup_identity`). The end-session route must work for a
reviewer whose invitation was just revoked, so this variant checks only that the
identity exists, is unexpired and is reviewer-linked. Invitation state is
deliberately not consulted.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `ReviewerSessionRequired` | No usable reviewer identity cookie. | — | Routes and dependencies map it to 401. |
| `ReviewerAccessDenied` | The identity or the submitted invitation is not authorized. | — | Routes map it to 403 `REVIEWER_ACCESS_DENIED`; also raised for lifetime-cap exhaustion. |
| `ReviewerLimitExceeded` | An admission limit was hit. | `retry_after: int` -> exception | Message `REVIEWER_ADMISSION_LIMIT`; routes map it to 429 plus `Retry-After`. |
| `AdmittedIdentity` | Frozen result of `admit`. | `identity`, `created`, `cookie_token: str \| None` | `cookie_token` is set only when a new identity was minted. |
| `now_utc` | Current UTC time. | -> `datetime` | Used by scripts and routes as the clock default. |
| `utc_iso` | Converts to UTC and calls `isoformat()`. | datetime -> `str` | Window keys and expiries compare as fixed-shape UTC strings. |
| `token_hash` | SHA-256 hex of a token. | `str` -> `str` | Raw invitation and identity tokens are never stored. |
| `new_token` | `secrets.token_urlsafe(32)`. | -> 43-char token | Matches `TOKEN_PATTERN`. |
| `valid_token_shape` | True iff the value is a 43-character URL-safe token. | object -> `bool` | The route checks it before any database work. |
| `_minute_key` | UTC timestamp truncated to the minute, as ISO. | datetime -> `str` | Attempt-window key. |
| `_hour_key` | UTC timestamp truncated to the hour, as ISO. | datetime -> `str` | Creation-window key. |
| `_window_end` | Next minute or hour boundary. | datetime, `hourly` flag -> `datetime` | Used only to compute `Retry-After`. |
| `retry_after` | Whole seconds to the end of the window, floored at 1. | datetime, `hourly` flag -> `int` | Never zero, so a client always has a positive wait. |
| `invitation_active` | False when revoked; otherwise True only when an expiry exists and is in the future. | invitation, datetime -> `bool` | "A reviewer credential is never unbounded; a missing expiry is inactive." |
| `remaining_identities` | `max(0, max_identities - identities_created)`. | invitation -> `int` | Never negative even if a row is inconsistent. |
| `_lookup_identity` | Selects an identity by the digest of the presented token. | session, token -> `Identity` or `None` | An empty token returns `None` without a query. |
| `_active_invitation` | Reads an invitation (optionally `FOR UPDATE`) and applies `invitation_active`. | session, invitation id, datetime, `lock` -> `bool` | This re-read is what makes revocation authoritative per request. |
| `authorize` | Resolves and authorizes an identity cookie for reviewer access. | session, token, datetime, keyword `lock=False` -> `Identity` | Missing/expired/legacy identity → `ReviewerSessionRequired`; dead invitation → `ReviewerAccessDenied`. |
| `cleanup_identity` | Authenticates the narrow end-session exception. | session, token, datetime -> `Identity` | Identity must be unexpired and reviewer-linked; invitation state is not consulted. |
| `_claim_source_attempt` | Insert-ignores the `(source, minute)` row, then increments while `< SOURCE_ATTEMPT_LIMIT`. | session, source, datetime -> `None` | On refusal rolls back and raises `ReviewerLimitExceeded`; does not commit on success. |
| `_claim_global_attempt` | Insert-ignores the minute row, increments while `< ATTEMPT_LIMIT`, commits. | session, datetime -> `None` | Rolls back and raises `ReviewerLimitExceeded` on refusal. |
| `record_attempt` | Counts one POST attempt per source, with the global row as a backstop. | session, datetime, source -> `None` | Both counters commit before the invitation is inspected. Successful exchanges are counted too: the limiter bounds request volume, not failures. |
| `_claim_creation` | First increments the lifetime `identities_created` while `< max_identities`, then insert-ignores and increments the hourly creation window while `< CREATION_LIMIT`. | session, invitation, datetime -> `None` | Lifetime exhaustion rolls back and raises `ReviewerAccessDenied` — "report it exactly like a revoked or expired link so it reveals nothing"; the hourly limit raises `ReviewerLimitExceeded` with an hourly `Retry-After`. |
| `admit` | Exchanges an invitation for a fixed-expiry 7-day reviewer identity, or returns the existing live one. | session, cookie token, invitation token, datetime -> `AdmittedIdentity` | Locks the invitation row. "A still-valid reviewer cookie preserves its owner. A different invitation never switches that owner, and a revoked identity is never rebound." Invalid/expired invitation → `ReviewerAccessDenied`. |
| `create_invitation` | Defaults the expiry to `now + 72 h`; rejects naive, past and invalid-cap values; mints a token, stores its hash with `identities_created=0`, commits. | session, keyword `expires_at`, `now`, `max_identities` -> `(ReviewerInvitation, token)` | `ValueError` codes: `INVITATION_EXPIRY_REQUIRES_UTC_OFFSET`, `INVITATION_EXPIRY_IN_PAST`, `INVITATION_MAX_IDENTITIES_INVALID`. Admission does not cap calls per link; `max_calls` is retained data only. |
| `list_invitations` | Returns dicts with id, created/expires/revoked timestamps, max/created/remaining identities, ordered by `created_at`. | session -> `list[dict]` | Never returns tokens or token hashes. |
| `revoke_invitation` | Returns `False` when the invitation is missing; otherwise sets `revoked_at` once and commits. | session, invitation id, datetime -> `bool` | Idempotent, and does not touch identities or the attempt/creation ledgers, so existing browsers fail on their next `authorize`. |

### Error mapping

`routes/reviewer.py` maps `ReviewerAccessDenied` → 403
`REVIEWER_ACCESS_DENIED`, `ReviewerLimitExceeded` → 429
`REVIEWER_ADMISSION_LIMIT` with `Retry-After`, `ReviewerSessionRequired` → 401,
and `SQLAlchemyError` → 503 `REVIEWER_UNAVAILABLE`. The gate in `main.py` maps
the same three classes plus a generic 503 for anything else.

## Invariants and gotchas

- Everything durable commits in short transactions before or around the
  invitation read; nothing holds a transaction across an external call (this
  module makes none).
- Revocation is checked on every `authorize`, not cached: the gate passing for a
  request does not grant the rest of the request a stale grant, because the
  dependency re-reads the invitation.
- Only digests are persisted; a database leak does not yield a usable cookie or
  invitation link.
- The lifetime identity cap is enforced with a conditional `UPDATE … WHERE
  identities_created < max_identities`, so two concurrent admissions cannot both
  take the last slot.
- `max_calls` on `reviewer_invitations` is a retained column: the service never
  reads it, and `create_invitation` documents that calls per link are not capped.
- The source key is decided by the route (`attempt_source`), which only trusts
  `x-reviewer-source` when the request also carries the matching web-service
  secret; otherwise it uses the socket peer.

## Tests

`tests/test_reviewer_access.py` (two browsers on one invitation, re-entry,
generic failures, legacy identity rejection, revocation versus cleanup, GET
creating nothing, exact source and creation limits, limits surviving a restart,
no side effects on denial, concurrent admission/revocation, permanent lifetime
cap, mandatory expiry, no call cap, CLI, proxy-secret boundary, root-path bypass,
only the hash stored), `tests/test_reviewer_access_postgres.py`,
`tests/test_migrations.py`, `tests/test_development_access.py`.
