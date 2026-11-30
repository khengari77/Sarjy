# Tests for the voice and chat area

Two layers pin this area: vitest unit tests next to the source under
`apps/web/src/lib/`, and Playwright browser specs under `apps/web/test/`. The
unit tests use `voice/greetingHarness.ts` for the connection/greeting cases; the
browser specs use the shared harnesses under `apps/web/test/support/` to inject
a fake runtime and scripted events.

## Unit tests next to the source

### Voice

| test | what it pins |
| --- | --- |
| `../../../../apps/web/src/lib/voice/callTiming.test.ts` | Mark ordering, first-occurrence-wins, single report, `reportOn` cap and cancel. |
| `../../../../apps/web/src/lib/voice/catalog.test.ts` | Paged search, settings load, save, one revision-conflict retry and revert. |
| `../../../../apps/web/src/lib/voice/commandEffects.test.ts` | Client effects, the spoken-reply wait, the 6-second cap, idempotent replay and cancellation. |
| `../../../../apps/web/src/lib/voice/commandEffects.wiring.test.ts` | The action surface wiring: end/cancel/reconnect invalidate a pending command. |
| `../../../../apps/web/src/lib/voice/connection.test.ts` | Server-owned voice resolution and terminal startup cleanup. |
| `../../../../apps/web/src/lib/voice/connection-attempt-ownership.test.ts` | Which attempt may write state and claim a session. |
| `../../../../apps/web/src/lib/voice/connection-attempt-release.test.ts` | Release on a superseded attempt. |
| `../../../../apps/web/src/lib/voice/connection-cancel.test.ts` | Cancel state and transport. |
| `../../../../apps/web/src/lib/voice/connection-cancel-release.test.ts` | Cancel releases a live or pending session. |
| `../../../../apps/web/src/lib/voice/connection-cleanup-retry.test.ts` | `retryFailedCleanup` success and failure. |
| `../../../../apps/web/src/lib/voice/connection-connecting-replacement.test.ts` | A replacement call while the previous attempt is connecting. |
| `../../../../apps/web/src/lib/voice/connection-greeting.test.ts` | Greeting start and the live-but-muted window. |
| `../../../../apps/web/src/lib/voice/connection-greeting-failure.test.ts` | A failed or cut-off clip and its error code. |
| `../../../../apps/web/src/lib/voice/connection-greeting-hold.test.ts` | Hold deadline, connected, late response and swap. |
| `../../../../apps/web/src/lib/voice/connection-greeting-lifecycle.test.ts` | Cancel/end during the clip and release of the admitted session. |
| `../../../../apps/web/src/lib/voice/connection-ledger-review.test.ts` | Teardown ordering and the session ledger. |
| `../../../../apps/web/src/lib/voice/connection-parallel.test.ts` | Conversation creation and microphone probe in parallel. |
| `../../../../apps/web/src/lib/voice/connection-session-release.test.ts` | Release success and failure paths. |
| `../../../../apps/web/src/lib/voice/connection-timing.test.ts` | The call-start marks through a start. |
| `../../../../apps/web/src/lib/voice/conversations.test.ts` | List load, selection, history and delete. |
| `../../../../apps/web/src/lib/voice/conversations.retry.test.ts` | Automatic list retry after an empty-list failure. |
| `../../../../apps/web/src/lib/voice/errors.test.ts` | Fatal set, clearability and error-code mapping. |
| `../../../../apps/web/src/lib/voice/greeting.test.ts` | Play cap, first `playing`, stale events, remembered intro and malformed storage. |
| `../../../../apps/web/src/lib/voice/selection.test.ts` | Switch, create, confirm and remove around a live or connecting call. |
| `../../../../apps/web/src/lib/voice/sessionRelease.test.ts` | Idempotency, in-flight sharing, bounded memory and retry after failure. |
| `../../../../apps/web/src/lib/voice/stageView.test.ts` | Phase precedence, error overlay, reconnecting label and theme use. |
| `../../../../apps/web/src/lib/voice/voiceControls.test.ts` | Mute, unmute, interrupt, retry, replacement guards and fatal-error survival. |

### Audio

| test | what it pins |
| --- | --- |
| `../../../../apps/web/src/lib/audio/controlFlag.test.ts` | Control flags are dropped unless the room is connected. |
| `../../../../apps/web/src/lib/audio/controlPayload.test.ts` | Topic parsing, accepted wordle actions and the rejected guess. |
| `../../../../apps/web/src/lib/audio/disposeAudio.test.ts` | Disposal is synchronous while context closure is pending. |
| `../../../../apps/web/src/lib/audio/livekitAdapter.test.ts` | Transport/agent mapping and copy fallback. |
| `../../../../apps/web/src/lib/audio/microphone.test.ts` | Permission mapping and probe-track cleanup. |
| `../../../../apps/web/src/lib/audio/roomLifecycle.test.ts` | Listener and text-stream cleanup. |
| `../../../../apps/web/src/lib/audio/transcriptMetadata.test.ts` | Speaker attribution and the final flag. |
| `../../../../apps/web/src/lib/audio/voice-runtime.test.ts` | Connect order, audio attachment, startup wake on disconnect, teardown on a rejected room disconnect. |
| `../../../../apps/web/src/lib/audio/voice-runtime-wordle.test.ts` | Wordle events through the data channel. |

### Orb

| test | what it pins |
| --- | --- |
| `../../../../apps/web/src/lib/orb/orbActions.test.ts` | One dispatch per reachable state; the name matches the action. |
| `../../../../apps/web/src/lib/orb/orbState.test.ts` | Priority matrix, labels, purity, motion, tier selection and one-way demotion. |
| `../../../../apps/web/src/lib/orb/orbState.aria.test.ts` | Accessible names for overlays and actions. |
| `../../../../apps/web/src/lib/orb/orbState.theme.test.ts` | Theme colours, blending and the disconnected fade. |
| `../../../../apps/web/src/lib/orb/palette.test.ts` | Palette values agree with `ui/tokens.css`. |
| `../../../../apps/web/src/lib/orb/render/backingSize.test.ts` | DPR cap, write de-duplication and dispose. |
| `../../../../apps/web/src/lib/orb/render/colors.test.ts` | Strict hex parsing, blending and `UNSUPPORTED_COLOR`. |

### Chat, API and proxy

| test | what it pins |
| --- | --- |
| `../../../../apps/web/src/lib/chat/changeToastTiming.test.ts` | Dismiss, status and the undo/error guards. |
| `../../../../apps/web/src/lib/chat/session.test.ts` | Request bodies, request ids, delete and undo semantics. |
| `../../../../apps/web/src/lib/chat/voice-state.test.ts` | Status selection and bilingual text. |
| `../../../../apps/web/src/lib/chat/words.test.ts` | Both copy tables are complete. |
| `../../../../apps/web/src/lib/api.test.ts` | Error-code parsing for HTTP statuses and one successful JSON response. |
| `../../../../apps/web/src/lib/proxy-deadline.test.ts` | The session-start deadline is the only long one. |
| `../../../../apps/web/src/lib/proxy-path.test.ts` | Decoding, traversal and unsafe input. |
| `../../../../apps/web/src/lib/proxyFetch.test.ts` | One retry for GET/DELETE, no retry for a POST outside the list, diagnostics and rate limiting. |
| `../../../../apps/web/src/lib/proxyFetch.retry.test.ts` | Three attempts, jitter order, shared budget, same body bytes and body preservation. |
| `../../../../apps/web/src/lib/proxyFetch.post.test.ts` | The exact POST allow-list and pathname-only matching. |

## Playwright specs

| spec | what it covers |
| --- | --- |
| `../../../../apps/web/test/voice-lifecycle.spec.ts` | Denied microphone, session creation and exact release, cancel during connect, transport loss and reconnect, the muted envelope, and stale epochs. |
| `../../../../apps/web/test/voice-races.spec.ts` | Switching conversations while connecting; stale responses. |
| `../../../../apps/web/test/voice-races-cleanup.spec.ts` | Cancelling during microphone startup clears the live session and skips meters. |
| `../../../../apps/web/test/voice-call-commands.spec.ts` | Typed and spoken EndCall/Mute/NewConversation effects and the no-call replies. |
| `../../../../apps/web/test/voice-cleanup-retry.spec.ts` | A failed startup cleanup stays actionable instead of becoming Start. |
| `../../../../apps/web/test/voice-command-parity.spec.ts` | A GUI action and a voice result converge through the same settings path. |
| `../../../../apps/web/test/call-greeting.spec.ts` | The greeting captions first and the microphone waits for it. |
| `../../../../apps/web/test/call-state.spec.ts` | Live/muted/lost/cleanup states, mute label, announcement and retry. |
| `../../../../apps/web/test/orb.spec.ts` | The orb is one keyboard-operable control; tier and data attributes. |
| `../../../../apps/web/test/orb-cloud.spec.ts` | WebGL fill and motion, theme propagation, lost context and low-FPS downgrade. |
| `../../../../apps/web/test/orb-buffer.spec.ts` | WebGL frames do not reset the backing buffer. |
| `../../../../apps/web/test/orb-muted.spec.ts` | The muted speaking orb renders a supported non-black colour. |
| `../../../../apps/web/test/captions.spec.ts` | The quoted caption, the transcript drawer and tool results. |
| `../../../../apps/web/test/transcript-tab.spec.ts` | Only interrupted or failed turns show a status. |
| `../../../../apps/web/test/chat.spec.ts` | Boot, demo session, proxy CSRF, history and the voice payload. |
| `../../../../apps/web/test/calm-centre.spec.ts` | Stage geometry, contrast, 44 px targets, tab order and caption caps. |
| `../../../../apps/web/test/english-first.spec.ts` | A saved Arabic preference does not start an Arabic session or reveal the switch. |
| `../../../../apps/web/test/history.spec.ts` | Client-side title search and the empty result. |
| `../../../../apps/web/test/history-retry.spec.ts` | Automatic list retry after a transient failure. |
| `../../../../apps/web/test/settings-tabs.spec.ts` | Voice, speed and captions grouped in the controls tab. |
| `../../../../apps/web/test/memory-control.spec.ts` | Memory mode control and toast behaviour. |
| `../../../../apps/web/test/shell-storage.spec.ts` | A storage object whose `getItem` throws does not abort shell initialisation. |
| `../../../../apps/web/test/theme.spec.ts` | Theme cycling without creating a session or recreating the orb. |
| `../../../../apps/web/test/layout-overlap.spec.ts` | The live change toast clears the bottom dock. |
| `../../../../apps/web/test/layout-short-viewports.spec.ts` | Toast horizontal bounds in LTR and RTL. |
| `../../../../apps/web/test/proxy.security.ts` | The built proxy forwards only allowed headers and refuses traversal/CSRF. |
| `../../../../apps/web/test/proxy.deadline.ts` | A slow session start survives the normal deadline. |
| `../../../../apps/web/test/auth-expired.spec.ts` | Reviewer access past `REVIEW_ACCESS_EXPIRES_AT` is refused and the token form returns. |

Adjacent specs outside this area that exercise the same runtime or data channel:
`../../../../apps/web/test/wordle-voice.spec.ts` and
`../../../../apps/web/test/wordle-runtime-wiring.spec.ts`.

## Shared browser harnesses

| file | what it provides |
| --- | --- |
| `../../../../apps/web/test/support/voiceCommandHarness.ts` | A fake runtime plus scripted voice events for the command specs. |
| `../../../../apps/web/test/support/callStateHarness.ts` | A scripted call-state page for the live/muted/lost cases. |
| `../../../../apps/web/test/support/calmCentreHarness.ts` | Stage measurement helpers and the geometry fixtures. |
| `../../../../apps/web/test/support/raceHarness.ts` | Deferred chat-list requests and conversation fixtures for the race specs. |
| `../../../../apps/web/test/support/historyHarness.ts` | Conversation list fixtures for the history specs. |
| `../../../../apps/web/test/support/layoutHarness.ts` | Viewport and bounding-box helpers for the layout specs. |
| `../../../../apps/web/test/support/wordleHarness.ts` | Wordle board and event fixtures used by the wordle specs. |

The unit-test harness `../../../../apps/web/src/lib/voice/greetingHarness.ts`
is documented in [`greeting.md`](greeting.md); it imports `vitest` and must not
be imported by app code.

## What is not covered here

- `voice/pageLifecycle.ts` has no dedicated unit or browser test: the `pagehide`
  handler, the expiry poll and the unmount cleanup are unpinned.
- The Python API's voice-session lifecycle is documented in the API area.
- The worker's greeting and command handling is documented in the voice-agent
  area.
- The shell, auth and memory areas own their own specs; this page only lists the
  ones that touch the voice stage or the proxy.
