# Glossary

The domain and implementation terms used across these documentation areas, in
alphabetical order. Each entry is one or two sentences and links to the page that
explains it in context; identifiers are written exactly as the code names them.

**accent (orb)** — A secondary colour and label an orb overlay adds without
replacing the live phase colour; confirming and memory work are accents.
([orb-state.md](web/voice-and-chat/orb-state.md))

**access expiry** — The absolute instant parsed from `REVIEW_ACCESS_EXPIRES_AT`;
the access token and every signed session become invalid at or after it, with no
clock-relative fallback.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**access token** — The shared secret in `REVIEW_ACCESS_TOKEN`; a visitor
exchanges it for a signed session cookie, and each successful exchange spends
one use. Also called the shared access token.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**account cookie** — The `sarjy_account` cookie the web server adopts from the
API after sign-in, sign-up or an OAuth exchange; it carries an opaque token and
the API's max-age.
([accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md))

**account mode** — The admission mode enabled by `ACCOUNT_ACCESS_ENABLED=true`;
the API owns accounts and sessions, and the web edge checks each page by calling
`GET /v1/auth/session`.
([accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md))

**active sync** — The Wordle bridge that sends `wordle.active` and
`wordle.pending` control events to the voice worker whenever the room or agent
reports a status that is neither `disconnected` nor `reconnecting`.
([wordle.md](web/shell-and-auth/wordle.md))

**admission** — The server's acceptance of one voice session, represented by the
`SessionConfig` returned from `POST /v1/voice/sessions`; the session occupies a
slot until it is released.
([session-attempt.md](web/voice-and-chat/session-attempt.md))

**admission mode** — One of unprotected development, shared access token
(optionally with reviewer invitations), or accounts; exactly one applies per
deployment. ([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**API_INTERNAL_URL** — The origin the SvelteKit server uses to reach the Python
API; the browser never uses it directly.
([request-proxy.md](web/shell-and-auth/request-proxy.md))

**attempt** — One `connect()` invocation, from the press until success, failure,
cancel or supersession; the connection's ownership counter identifies it.
([call-connection.md](web/voice-and-chat/call-connection.md))

**auth proxy** — The `/api/[...path]` SvelteKit endpoint that validates a path,
applies origin and method rules, and forwards the request to `API_INTERNAL_URL`.
([request-proxy.md](web/shell-and-auth/request-proxy.md))

**block inventory** — The read-only list built by `context_blocks` of every
block the assembler considered, each with a kind, state, truncated text and
token estimate. ([context-blocks-and-receipts.md](api/context/context-blocks-and-receipts.md))

**blocked memory** — A memory whose id is in the exclusion lineage for a
conversation; its text can be policy evidence but it is never a model candidate.
([context-assembly.md](api/context/context-assembly.md))

**blocked source turn** — The `memories.source_turn_id` of a blocked memory: the
user turn that stated a forgotten fact, dropped from history so it cannot
restate it. ([context-assembly.md](api/context/context-assembly.md))

**browser greeting** — The greeting clip played by the browser when the session
uses `intro_delivery: 'browser'`; the alternative is the worker greeting spoken
by the agent. ([greeting.md](web/voice-and-chat/greeting.md))

**budget record** — A memory whose content matches the money or cost pattern,
labelled "budget" and removable only by exact id or exact normalised full
content. ([context-operations.md](api/context/context-operations.md))

**call-start report** — The development or opt-in timing marks emitted by the
call timer after first agent audio or at the cap.
([voice-support.md](web/voice-and-chat/voice-support.md))

**candidate** — One `ContextCandidate` (id, role, text, origin, optional source,
status, dependencies and creation time) before permission filtering.
([context-assembly.md](api/context/context-assembly.md))

**candidate window** — The newest active, visible memories considered for
inclusion in one revision; older active memories are outside it, but exclusions
and correction lineage remain authoritative by id.
([context-assembly.md](api/context/context-assembly.md))

**caption** — The one quoted line above the composer: the greeting text, else
the live partial, else the last assistant turn; it opens the transcript drawer.
([chat-components.md](web/voice-and-chat/chat-components.md))

**change toast** — The toast for an auto-saved memory change, with Undo and a
short "Undone." status after a successful undo.
([change-toast.md](web/memory-and-context/change-toast.md))

**charge** — The amount a reservation adds to `development_budgets` for one
provider and Tripoli day; there is no settle, refund or release path.
([budget.md](api/commands-and-budget/budget.md))

**CI job** — One of the two jobs in the GitHub Actions workflow: `checks`
(quality, tests, web build) and `postgres` (the PostgreSQL suites). ([ci-and-quality.md](ops/ci-and-quality.md))

**clarification** — A memory proposal revision that cannot be saved blindly
because an active fact of the same subject exists; the user must say replace or
keep, and the revision binds the target id and version. ([capture-consent-and-ledger.md](api/memory/capture-consent-and-ledger.md#clarification-revisions))

**cleanup identity** — The `cleanup_user` dependency: like `identity`, but a
reviewer whose invitation was revoked still passes, and only the end-call route
uses it. ([README.md](api/routes/README.md))

**combined read** — The single `UNION ALL` statement that fetches blocked
memories, active candidates, tool results and the turn window in one round trip
for turn start. ([context-assembly.md](api/context/context-assembly.md))

**command grammar** — The pure whole-utterance parser in `domain/commands.py`:
only an exact phrase is a command, never quoted, negated or compound speech.
([commands.md](api/commands-and-budget/commands.md))

**compiled context** — The immutable result of
`domain.context.compile_turn_context`: provider-bound messages, included and
excluded ids, selection, manifest, canonical prompt and its SHA-256.
([context-assembly.md](api/context/context-assembly.md))

**connected room** — The state in which `state.live` is the current
`SessionConfig` and `runtime.connect` has resolved; the call can still be muted
while a greeting clip plays.
([session-attempt.md](web/voice-and-chat/session-attempt.md))

**context block** — One entry in the block inventory: id, kind (`memory`,
`turn`, `tool_result`, `retraction`), role, truncated text, state and reason.
([context-blocks-and-receipts.md](api/context/context-blocks-and-receipts.md))

**context revision** — The monotonic integer on `conversations.revision` that
every compiled context and every confirmation or undo compare-and-set uses;
advancing it makes a stale proposal fail.
([context-operations.md](api/context/context-operations.md))

**context strip** — The browser's read-only "In Sarjy's context" lens over `GET
/v1/conversations/{id}/context/blocks`, showing included, hidden, forgotten or
over-budget memory blocks as chips. ([context-strip-and-chips.md](web/memory-and-context/context-strip-and-chips.md))

**contract artifact** — A checked-in generated file
(`packages/contracts/openapi.json`, `api.d.ts`, or the Wordle grammar)
regenerated from the domain contracts and guarded by a drift check.
([api/domain-and-data/README.md](api/domain-and-data/README.md))

**conversation exclusion** — An active `context_exclusions` row that hides one
memory only in one conversation; undo deactivates it rather than deleting it.
([context-operations.md](api/context/context-operations.md))

**cookie forwarding** — The proxy's rule of forwarding only `content-type`,
`cookie` and `idempotency-key` from the browser, plus the web-service secret it
adds itself. ([request-proxy.md](web/shell-and-auth/request-proxy.md))

**daily limit** — The per-provider cap `DAILY_LIMITS` or a configured override;
a reservation above it is refused with `DAILY_BUDGET_EXHAUSTED` before any SQL.
([budget.md](api/commands-and-budget/budget.md))

**delete-memory dialog** — `DeleteMemoryDialog`, the only surface that can
permanently delete a memory; it names the fact and says the action cannot be
undone. ([memory-explorer.md](web/memory-and-context/memory-explorer.md))

**dependency closure** — The bounded walk that loads turns and tool calls
referenced by snapshots so an exclusion can propagate through older derivations.
([context-assembly.md](api/context/context-assembly.md))

**deploy** — The `deploy/api` and `deploy/web` release branches, each carrying
a root Dockerfile copied from the matching `infra/` file. ([infra-and-deploy.md](ops/infra-and-deploy.md))

**design token** — A CSS custom property in `lib/ui/tokens.css` that names a
colour, spacing, radius, size, font or transition; components consume tokens
instead of literal values.
([theming-and-tokens.md](web/shell-and-auth/theming-and-tokens.md))

**dev overlay** — The `?overlay=` and `?phase=` query fixtures that force an orb
state in a development build.
([voice-support.md](web/voice-and-chat/voice-support.md))

**development budget** — The `development_budgets` ledger — one row per provider
and Tripoli day — that every paid model, TTS, Jev and producer call reserves
against. ([budget.md](api/commands-and-budget/budget.md))

**dialog region** — The never-inert `.stage-dialog` element inside the shell's
stage, used as the portal target for stage dialogs.
([app-shell.md](web/shell-and-auth/app-shell.md))

**dispatch action** — `dispatch_action`, the live effect layer used by
`handle_finalized_utterance` and `POST /v1/actions`; `dispatch_setting` is its
owner-scoped settings counterpart. ([routing-and-dispatch.md](api/commands-and-budget/routing-and-dispatch.md))

**dock breakpoint** — The `min-width: 1200px` threshold at which the left and
right panels are docked complementary regions instead of overlay drawers.
([app-shell.md](web/shell-and-auth/app-shell.md))

**docked panel** — A side panel rendered as an ordinary `<aside>` at the dock
breakpoint; it does not trap focus and Escape does not close it.
([app-shell.md](web/shell-and-auth/app-shell.md))

**early classification** — The Jev UI classification started in `turn/start` and
awaited by `/command`, so the classifier runs in parallel with context
compilation. ([command-classification-and-jev-ui.md](api/commands-and-budget/command-classification-and-jev-ui.md))

**early turn** — A speculative turn opened from a final speech-to-text segment
before the SDK turn hook runs, so the model can start sooner; the hook adopts it
or it is retired. ([voice-worker/main/README.md](voice-worker/main/README.md))

**entry door** — The access-token form rendered by `EntryGate` when no valid
session exists.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**envelope meter** — The local microphone amplitude analyser feeding `micLevel`;
it measures only and records nothing.
([orb-state.md](web/voice-and-chat/orb-state.md))

**erasure lock** — A per-owner PostgreSQL advisory lock that serialises every
memory write against every erase; callers that also lock a conversation row take
that row first. ([scope-visibility-and-erasure.md](api/memory/scope-visibility-and-erasure.md))

**exclusion lineage** — The recursive rule that a memory blocked by an active
conversation exclusion or by hidden or deleted status also blocks every memory
that supersedes it. ([context-assembly.md](api/context/context-assembly.md))

**fail closed / fail open** — Fail closed means unknown provenance or an
exhausted closure blocks derived content while an exclusion exists; fail open
means an ordinary turn with nothing forgotten does no traversal and keeps
independent history. ([context-assembly.md](api/context/context-assembly.md))

**failure key** — The rate-limit key built from the socket address plus the
first `X-Forwarded-For` value, so clients behind one proxy socket get separate
buckets. ([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**failure trackers** — The two in-memory failure caps for the token door: by
default 100 failures per address and 10 per address and token in a 15-minute
window. ([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**fingerprint (session)** — A keyed HMAC of the access token embedded in the
session HMAC input, so rotating the access token invalidates every outstanding
session without storing the token.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**fixpoint (blocking)** — The loop that keeps adding derived assistant turns and
tool results to the blocked set until neither grows, so a reply derived from a
newly blocked tool result cannot escape.
([context-assembly.md](api/context/context-assembly.md))

**Git hook** — The local `pre-commit` and `pre-push` hooks in `.githooks/`,
which run the quality gate and the selected tests; they never replace CI. ([ci-and-quality.md](ops/ci-and-quality.md))

**greeting hold** — The state that starts a browser clip at the first of a
connected room or `GREETING_MAX_HOLD_MS` after the press; before the session
response it can only replay the remembered intro.
([greeting.md](web/voice-and-chat/greeting.md))

**greeting watchdog** — `GREETING_MAX_WAIT_MS`, measured from the room becoming
live; on expiry the clip is stopped and the call continues without it.
([session-attempt.md](web/voice-and-chat/session-attempt.md))

**held reply** — An `EarlyReply` whose provider stream runs immediately but
whose output stays hidden until the command answer is known and the reply is
released. ([reply-pipeline.md](voice-worker/main/reply-pipeline.md))

**hide / unhide** — Status transitions on `memories` (`active` to `hidden` and
back) performed by voice commands; a hidden memory is blocked everywhere through
lineage, unlike a conversation exclusion.
([voice-exclusions.md](api/context/voice-exclusions.md))

**history window** — The completed turns read for retrieval, of which at most
`HISTORY_LIMIT` reach the model. ([README.md](api/context/README.md))

**idempotency key** — A derived, namespaced SHA-256 stored uniquely on
`context_operations.idempotency_key`; a repeat returns the stored response and a
different request under the same key is rejected.
([context-operations.md](api/context/context-operations.md))

**identity dependency** — The `identity` FastAPI dependency that resolves the
current owner from an account session, reviewer invitation or demo cookie, or
raises a coded 401/403/503. ([README.md](api/routes/README.md))

**in-place promotion** — Turning an active temporary memory into a permanent one
on the same row with `version + 1`, leaving no superseded row behind. ([scope-visibility-and-erasure.md](api/memory/scope-visibility-and-erasure.md))

**included / excluded / blocked / outside_window / not_sent** — The block states
returned by `list_context_blocks`: sent to the model, conversation-excluded,
blocked by status or lineage, older than the history window, or dropped by the
character budget.
([context-blocks-and-receipts.md](api/context/context-blocks-and-receipts.md))

**inert** — The HTML `inert` attribute or property, used by the shell to remove
background content from focus and the accessibility tree while a drawer, stage
dialog or memory popup is modal.
([app-shell.md](web/shell-and-auth/app-shell.md))

**intro** — The server-provided `{kind, text, asset}` for a greeting; `kind` is
`full` for a product introduction or `short` for a returning visitor.
([greeting.md](web/voice-and-chat/greeting.md))

**Jev UI classifier** — The live classifier that turns an eligible paraphrased
utterance into a UI action, gender choice or clarification; it runs only after
every deterministic path missed. ([command-classification-and-jev-ui.md](api/commands-and-budget/command-classification-and-jev-ui.md))

**keep authority** — A term or id in a signed proposal that protects a record
from exclusion; it is re-evaluated against the database at confirmation and wins
over exclusion. ([context-operations.md](api/context/context-operations.md))

**legacy turn** — A stored turn without a compiled snapshot, such as an
assistant turn that stores only derivation; receipts fall back to the nearest
preceding user snapshot.
([context-blocks-and-receipts.md](api/context/context-blocks-and-receipts.md))

**Living Cloud** — The orb's visual model: a soft circular cloud built from the
theme's six hues and rendered in WebGL or Canvas2D.
([orb-render.md](web/voice-and-chat/orb-render.md))

**manifest** — The part of the compiled context carrying revision, current turn
id, pipeline id and hash, included and excluded ids, prompt hash and token
estimate; `validate_assembly` re-checks it against the snapshot.
([context-assembly.md](api/context/context-assembly.md))

**memory explorer** — The popup that lists saved facts with their scope, status,
provenance and state chips, and issues hide, restore and delete calls. ([memory-explorer.md](web/memory-and-context/memory-explorer.md))

**memory mode** — The effective per-conversation setting `off`, `ask` or `auto`;
it gates permanent memory only, while temporary memory is written regardless.
([policy-and-modes.md](api/memory/policy-and-modes.md))

**memory proposal** — A `memory_write_requests` row in `state="proposed"` that
carries a signed token and option text; it arms one yes/no question and is
separate from a context proposal. ([capture-and-proposals.md](api/memory/capture-and-proposals.md))

**memory revision key** — `memoryRevisionKey`, the
`current:turns.length:undoRevision` value recomputed when a turn finalises so an
open memory panel refreshes in place. ([commands-and-undo.md](web/memory-and-context/commands-and-undo.md))

**middleware gate** — One of the `/v1` gates installed in `create_app` (web-service secret, account session, reviewer identity); `/internal` is outside
them. ([README.md](api/routes/README.md))

**migration revision** — One Alembic file under `migrations/versions/`; the
chain is checked against `Base.metadata` by `alembic check` and the migration
tests. ([migrations.md](api/domain-and-data/migrations.md))

**modal scope** — The set of elements a Tab trap allows: an open overlay drawer
plus the always-reachable control strip.
([app-shell.md](web/shell-and-auth/app-shell.md))

**next path** — The same-origin destination carried through sign-in as `?next=`,
validated by `safeNextPath` and stripped of any `token` parameter.
([accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md))

**one-shot consent** — The rule that only the next turn can answer a pending
question; a later "yes" to another question cannot apply it.
([voice-exclusions.md](api/context/voice-exclusions.md))

**operation journal** — The `context_operations` row stream for a conversation:
exclude and restore operations plus hide, unhide and dispatcher bookkeeping
rows. ([context-operations.md](api/context/context-operations.md))

**orb overlay** — A non-phase orb decoration: `none`, `memory_work`,
`confirming`, `muted` or `error`. Error and disconnected outrank accents, and
accents outrank the plain phase.
([orb-state.md](web/voice-and-chat/orb-state.md))

**overlay drawer** — A side panel below the dock breakpoint, rendered fixed
off-canvas with `role="dialog"` and `aria-modal="true"` while open.
([app-shell.md](web/shell-and-auth/app-shell.md))

**owned dependency** — The `owned` dependency: `identity` plus
`owned_conversation`, so a missing, foreign or deleted conversation is 404
`CONVERSATION_NOT_FOUND`. ([README.md](api/routes/README.md))

**ownership epoch / generation** — The monotonically increasing integer bumped
before an attempt or teardown starts; asynchronous work compares it before
writing state so a stale attempt cannot touch a replacement.
([call-connection.md](web/voice-and-chat/call-connection.md))

**palette weights** — The per-phase list of `{index, weight}` entries blended
into the phase colour and handed to the renderer.
([orb-state.md](web/voice-and-chat/orb-state.md))

**pending cleanup** — `VoiceState.pendingCleanup`, an admission whose release
failed while a replacement call owns the UI, or a startup cleanup that failed;
the stage offers a retry. A plain end-call failure instead restores the session
as live and retryable.
([call-connection.md](web/voice-and-chat/call-connection.md))

**pending confirmation** — A Wordle yes/no question armed by the voice adapter
for reveal, reset or a spoken guess; nothing mutates until the user says yes.
([wordle.md](web/shell-and-auth/wordle.md))

**pending intent** — The `{type: 'switch' | 'create'}` request held while a live
call must be ended first; it drives the stage confirmation dialog.
([chat-stores.md](web/voice-and-chat/chat-stores.md))

**pending proposal** — A `context_operations` row with `outcome="proposed"` and
a namespaced idempotency key that arms one yes/no question; a new request or
unrelated utterance supersedes it.
([voice-exclusions.md](api/context/voice-exclusions.md))

**permanent memory** — A memory with `scope="global"`: the owner's explicit
choice, visible in every chat and written only after consent.
([api/memory/README.md](api/memory/README.md))

**PKCE** — Proof Key for Code Exchange; the OAuth flow stores a random verifier
in a short-lived `sarjy_oauth` cookie and sends its S256 challenge to Supabase.
([accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md))

**PostgreSQL twin** — A pytest file ending `_postgres.py` that runs the same
suite against PostgreSQL in the `postgres` CI job. ([tests.md](ops/tests.md))

**prepayment** — A model reservation started early, with the turn hook or a tool
call, and consumed by the next model call of that turn. ([voice-worker/main/README.md](voice-worker/main/README.md))

**projection receipt** — The user-safe view of one turn's snapshot returned by
`get_turn_context_receipt`: projected records, excluded reasons, budget and a
digest of the receipt's own content.
([context-blocks-and-receipts.md](api/context/context-blocks-and-receipts.md))

**proposal card** — The Ask-mode card that shows one pending memory proposal and
sends Save or Not now. ([memory-modes-and-proposals.md](web/memory-and-context/memory-modes-and-proposals.md))

**proposal preview** — A read-only description of what an exclusion would
remove, returned with a signed token; it writes no context state.
([context-operations.md](api/context/context-operations.md))

**proposal token** — The opaque HMAC-SHA256 token carrying owner, conversation,
revision and the exact id set; confirmation trusts only this token.
([context-operations.md](api/context/context-operations.md))

**protected mode** — `DEVELOPMENT_PROTECTED=true`; the web edge enforces an
admission mode, and an unset value with a non-local `ORIGIN` fails boot.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**provenance / derivation** — The record of what a turn or tool result was built
from: the assistant turn's `snapshot.derivation.record_ids` or the parent
prompt's `snapshot.included_record_ids`, with `reply:<turn id>` linking a reply
to its user turn. ([context-assembly.md](api/context/context-assembly.md))

**provisional transcript** — The in-flight caption segment in
`state.provisional`, cleared by the final segment; it is shown but not
announced. ([chat-stores.md](web/voice-and-chat/chat-stores.md))

**proxy allow-list** — The exact set of POST paths the proxy may retry because
the API implements them idempotently, such as memory visibility and voice
session end. ([request-proxy.md](web/shell-and-auth/request-proxy.md))

**proxy deadline** — The per-request upstream timeout: a normal deadline and a
longer one only for `POST /v1/voice/sessions`.
([request-proxy.md](web/shell-and-auth/request-proxy.md))

**proxy leg** — The web-to-API hop inside SvelteKit (`/api/[...path]` into
`proxyFetch`) that may fail transiently and is retried.
([proxy-fetch.md](web/voice-and-chat/proxy-fetch.md))

**quality gate** — `scripts/check_quality.sh`, which runs `ruff check`, `ruff
format --check` and `check_types.sh` for every commit. ([ci-and-quality.md](ops/ci-and-quality.md))

**reassurance filler** — One short phrase spoken once per turn while the reply
is slow or before a tool result. ([turn-timing-and-budget.md](voice-worker/modules/turn-timing-and-budget.md))

**release (session release)** — `POST /v1/voice/sessions/<id>/end` after the
backend acknowledges; it is idempotent, remembers recent ids, and leaves a
failure retryable. ([call-connection.md](web/voice-and-chat/call-connection.md))

**release branch** — The `deploy/api` or `deploy/web` branch, which carries a
root `Dockerfile` copied from `infra/`; the repository does not contain the
platform's app specification. ([infra-and-deploy.md](ops/infra-and-deploy.md))

**remembered intro** — The last intro stored under `sarjy-last-intro` so a slow
connect can still play something.
([greeting.md](web/voice-and-chat/greeting.md))

**renderer tier** — The orb renderer chosen from capability: `enhanced` for
WebGL2, `light` for Canvas2D and `static` for a glyph. Reduced motion selects
static, and demotion is one-way for the session.
([orb-state.md](web/voice-and-chat/orb-state.md))

**repeatable request** — A request the proxy may send more than once: GET,
DELETE, or a POST whose exact path is on the retry allow-list.
([proxy-fetch.md](web/voice-and-chat/proxy-fetch.md))

**request gate** — The `handle` hook in `hooks.server.ts` that decides whether a
request reaches a page, redirects to the entry door, or is refused.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**reservation** — One request to charge the shared development-budget ledger for
a model or speech call; it is never refunded, and a speech refusal forwards no
text. ([voice-worker/main/README.md](voice-worker/main/README.md))

**resolved theme** — The concrete `light` or `dark` value stamped as
`data-theme`, after applying the saved preference to the operating system colour
scheme. ([theming-and-tokens.md](web/shell-and-auth/theming-and-tokens.md))

**restating turn** — A history turn that shares enough distinctive words with a
forgotten fact to risk repeating it; it is blocked even when it is not the
source turn. ([context-assembly.md](api/context/context-assembly.md))

**retired turn** — An early turn closed as `failed` and never finalized again.
([voice-worker/main/README.md](voice-worker/main/README.md))

**retraction block** — A synthetic, non-privileged reminder added for a hidden
memory from the same conversation so the model does not confirm a forgotten
fact; it never quotes the fact.
([context-assembly.md](api/context/context-assembly.md))

**retrieval states** — The separate browser labels `stored`, `retrieved`,
`candidate`, `eligible` and `excluded`; candidacy is never presented as
inclusion. ([memory-explorer.md](web/memory-and-context/memory-explorer.md))

**retry budget** — The single per-request deadline shared by all proxy attempts;
a retry starts only with enough time remaining.
([proxy-fetch.md](web/voice-and-chat/proxy-fetch.md))

**review session cookie** — `sarjy_review_session`, the HMAC-signed cookie
issued after a token exchange; its format is
`<nonce>.<issued_at>.<expires_at>.<hmac>`.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**reviewer cookie** — `sarjy_demo`, the API-owned session cookie set by the
reviewer invitation exchange and forwarded to the browser by the proxy.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**reviewer mode** — The additive admission door enabled by
`REVIEWER_ACCESS_ENABLED=true`; invitations are exchanged at `/review` and every
`/v1/*` call is still authorised by the API.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**runtime epoch** — The voice runtime's own counter, bumped on `connect` and
`disconnect` and stamped on every event so an old room cannot deliver events
into a new call. ([audio-runtime.md](web/voice-and-chat/audio-runtime.md))

**safe next path** — A destination accepted by `safeNextPath`: a same-origin
absolute path with no backslash, control characters, protocol-relative prefix,
off-origin URL or `/logout`, and with `token` removed.
([accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md))

**scrim** — The full-screen pointer-only button under an overlay drawer that
closes it; it is not a Tab stop.
([app-shell.md](web/shell-and-auth/app-shell.md))

**scrub** — Wiping every stored copy of a deleted fact — proposals, decisions,
turn snapshots, tool results and journal text — while keeping ids for audit.
([scope-visibility-and-erasure.md](api/memory/scope-visibility-and-erasure.md))

**sensitivity tier** — One of `normal`, `third_party`, `health`, `finance` or
`credential`, combined by maximum; the tier and the mode select save, ask or
skip. ([policy-and-modes.md](api/memory/policy-and-modes.md))

**session gate** — The singleton `session_gate` row updated as the first
statement of context mutations and dispatcher transactions to serialise
read-modify-write work on SQLite and PostgreSQL.
([context-operations.md](api/context/context-operations.md))

**stage dialog** — A dialog opened from the stage, such as the end-call
confirmation, that takes over the shell's modal layer and is portalled into the
dialog region. ([app-shell.md](web/shell-and-auth/app-shell.md))

**subject** — The parsed slot used for contradiction detection (`location`,
`preference:<topic>`, `attribute:<key>` or an explicit hash); every new capture
has one. ([capture-and-proposals.md](api/memory/capture-and-proposals.md))

**suppressed message** — A user message answered by the web client (an exact
Wordle command) and never sent to the model. ([voice-worker/main/README.md](voice-worker/main/README.md))

**temporary memory** — A memory with `scope="conversation"`: written
automatically for one chat, never embedded, and erased with that chat.
([api/memory/README.md](api/memory/README.md))

**theme preference** — The stored choice `system`, `light` or `dark` under
`sarjy-theme`, stamped as `data-theme-preference`.
([theming-and-tokens.md](web/shell-and-auth/theming-and-tokens.md))

**tier demotion** — A measured-FPS or WebGL-failure downgrade recorded in
`OrbTierState.demoted` so a canvas remount starts one step down.
([orb-render.md](web/voice-and-chat/orb-render.md))

**token door** — The entry form that accepts a shared access token and performs
the exchange server-side, or through a no-JavaScript form POST.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**token estimate** — A coarse characters-divided-by-four estimate reported by
the block list and used in the manifest; it is not a real tokenizer count.
([context-blocks-and-receipts.md](api/context/context-blocks-and-receipts.md))

**tombstone** — The permanent-delete state of a memory row: its content and
embedding are blanked while the row, id and request keys remain. ([scope-visibility-and-erasure.md](api/memory/scope-visibility-and-erasure.md))

**tool claim** — A `tool_calls` row inserted as `pending` before an external
tool call, bound to the turn, tool name and normalized arguments; a duplicate
key replays the stored outcome. ([tool-operations.md](api/commands-and-budget/tool-operations.md))

**tool trace** — The audit chip for one tool call, rendered only in the
transcript and not on the stage.
([chat-components.md](web/voice-and-chat/chat-components.md))

**transcript tab** — The right drawer's transcript view with speaker labels,
turn status and tool traces.
([chat-components.md](web/voice-and-chat/chat-components.md))

**turn** — One user utterance and its answer, normally from the SDK turn hook
until the speech handle's playout is persisted; an early turn can start before
the hook. ([voice-worker/main/turn-lifecycle.md](voice-worker/main/turn-lifecycle.md))

**turn snapshot** — The JSON stored on `turns.snapshot`: the compiled context's
`to_snapshot()` output plus the weather policy, the memory-proposal lookup key
and the model request. ([context-assembly.md](api/context/context-assembly.md))

**untrusted-data envelope** — The inert JSON prefix `Memory (untrusted memory
data, id=…)` or `Tool result (untrusted tool data, id=…)` used to render
memories and tool output as data, never instructions.
([context-assembly.md](api/context/context-assembly.md))

**upsert** — The dialect-aware insert helpers in `infrastructure/upsert.py`
(`insert_ignore`, `insert_or_increment`) used for idempotent writes. ([domain-runtime.md](api/domain-and-data/domain-runtime.md))

**voice phase** — One of `idle`, `connecting`, `listening`, `thinking`,
`speaking` or `disconnected`; onboarding and Wordle are not phases.
([orb-state.md](web/voice-and-chat/orb-state.md))

**weather policy** — `ContextInputs.weather_policy`, the frozen location
evidence (included and excluded memory ids and locations) stored in the turn
snapshot. ([context-assembly.md](api/context/context-assembly.md))

**web-service secret** — `WEB_SERVICE_SECRET`, sent by the web server to the API
as `x-web-service-secret`; it is also the fallback signing secret when
`SESSION_SECRET` is unset.
([hooks-and-session.md](web/shell-and-auth/hooks-and-session.md))

**withheld** — The receipt marker for an included record whose text is blanked
because live policy now blocks it; the id stays visible, the text does not.
([context-blocks-and-receipts.md](api/context/context-blocks-and-receipts.md))

**Wordle mark** — The server-owned per-letter result `correct`, `present` or
`absent`; the client never derives marks from the answer.
([wordle.md](web/shell-and-auth/wordle.md))

**Wordle view** — The shared game state's presentation mode: `loading`,
`playing`, `won`, `lost`, `unavailable` or `error`.
([wordle.md](web/shell-and-auth/wordle.md))

**worker packaging** — `scripts/prepare_worker_deployment.py`, which writes the
worker deployment context and a Dockerfile copy under
`artifacts/deployment/worker`. ([infra-and-deploy.md](ops/infra-and-deploy.md))

**worker session guard** — `_session_guard`, which checks `x-agent-secret`,
matches `VoiceSession` by `x-session-id` and `x-room-name`, and applies
`_session_window`; optionally it also accepts an ended session for 60 seconds.
([worker-routes.md](api/routes/worker-routes.md))

**write claim** — A `memory_write_requests` row that reserves one idempotency
key before delivery (`reserved → embedded → completed`, or `failed`/`unknown`).
([direct-writes-and-embeddings.md](api/memory/direct-writes-and-embeddings.md))

**x-reviewer-source** — The header carrying the client address to the API, set
by the proxy only for reviewer and account session paths and trusted only
alongside the web-service secret.
([accounts-and-oauth.md](web/shell-and-auth/accounts-and-oauth.md))
