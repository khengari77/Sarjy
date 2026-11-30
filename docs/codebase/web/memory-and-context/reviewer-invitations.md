# Reviewer invitations

The reviewer invitation flow exchanges a one-time token from the URL fragment
for a reviewer session and then boots the app. The token travels in the
fragment because browsers do not send it to the server; it is removed from the
address bar and history before the exchange request, so it does not linger in a
`Referer` header, access log or back/forward entry. Expired, revoked and
exhausted invitations all look the same to the page.

## Where it sits

[`apps/web/src/routes/review/+page.svelte`](../../../../apps/web/src/routes/review/+page.svelte) is the invitation landing page. On
mount it calls `openInvitation` from
[`apps/web/src/lib/reviewer/invite.ts`](../../../../apps/web/src/lib/reviewer/invite.ts). A successful exchange calls the route's
`onBoot`, which navigates to `/` and replaces the history entry. A failed
exchange leaves the page in its "invitation unavailable" state.

The only route is `POST /api/v1/reviewer/session`. The module is independent of
the memory, context and command stores and runs once per landing-page load.

## Walkthrough

`readInvitationToken` accepts only a hash that starts with
`#invitation=` and whose remainder matches `^[A-Za-z0-9_-]{43}$`, the
base64url-shaped token length used by the server. Anything else is `null`.
`openInvitation` calls `readInvitationToken(rawHash)`, then always calls
`history.replaceState(null, '', pathname)` before the exchange request, so a
malformed fragment is cleared too; it then returns `invalid` for a missing or
malformed token.

`exchangeInvitation` posts JSON `{"invitation_token": token}` to
`/api/v1/reviewer/session` with a JSON content type. Any 2xx response is `ok`; a
non-ok response is `invalid`; a network throw is also `invalid`. No response body is needed or read. When the result is `ok`,
`openInvitation` calls `onBoot` and returns `ok`; otherwise it returns `invalid`
without booting.

The route keeps a local `state` of `exchanging` or `invalid`. While exchanging
it shows "Opening your review session…"; after an invalid result it shows
"Invitation unavailable" and asks the person to request a new link. The page
sets a `noindex` robots meta tag and is not linked from the main shell.

## Symbols

### [`apps/web/src/lib/reviewer/invite.ts`](../../../../apps/web/src/lib/reviewer/invite.ts)

| Symbol | Behaviour |
| --- | --- |
| `INVITATION_FRAGMENT_PREFIX` | The exact fragment prefix `#invitation=`. |
| `INVITATION_TOKEN_PATTERN` | The accepted token shape `/^[A-Za-z0-9_-]{43}$/`. |
| `readInvitationToken` | Returns the token for the exact prefix and a matching pattern, otherwise `null`; takes the raw hash. |
| `ExchangeResult` | `'ok'` or `'invalid'`. |
| `exchangeInvitation` | POSTs the invitation token and returns `ok` for any 2xx, `invalid` for a non-ok response or a network throw; takes a fetcher and the token. |
| `OpenInvitationOptions` | `fetcher`, `history.replaceState`, `pathname` and `onBoot`. |
| `openInvitation` | Reads and clears the fragment, exchanges a valid token, and calls `onBoot` only on success; takes the raw hash and the options. |

## Route

| Route | Behaviour |
| --- | --- |
| [`apps/web/src/routes/review/+page.svelte`](../../../../apps/web/src/routes/review/+page.svelte) | Calls `openInvitation` with the live hash, `fetch`, `history`, the current path and search, and an `onBoot` that navigates to `/` with `replaceState`. Renders the exchanging or invalid message. |

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/reviewer/invite.ts`](../../../../apps/web/src/lib/reviewer/invite.ts) | Fragment token read, exchange and boot decision. |
| [`apps/web/src/routes/review/+page.svelte`](../../../../apps/web/src/routes/review/+page.svelte) | Invitation landing page and its exchanging/invalid states. |

## Invariants and failure handling

- **The token is not in the request URL.** It lives in the fragment and is sent
  in the POST body.
- **The fragment is cleared first.** `replaceState` runs before the exchange, so
  even a malformed or failed invitation leaves no token in the address bar or
  history.
- **All invalid invitations look identical.** Expired, revoked and exhausted
  invitations produce the same `invalid` result and the same page copy; the
  flow does not reveal which case applied.
- **Boot only after success.** `onBoot` is never called for an invalid token or
  a failed exchange.
- **No retry.** The page performs one exchange; a failed one asks for a new
  link.
- **No logging of the token.** The module neither prints nor stores it.

## Tests

- [`apps/web/src/lib/reviewer/invite.test.ts`](../../../../apps/web/src/lib/reviewer/invite.test.ts) pins the token pattern, rejection
  of a query-string form and a short token, fragment clearing before the fetch,
  the exchange request body, boot on success, and identical invalid results for
  401, 403 and 429.
