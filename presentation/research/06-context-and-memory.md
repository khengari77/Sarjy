## Summary
The context compiler is a pure, deterministic function (`compile_turn_context`) that turns permission-filtered history, memories and tool results into one provider message list plus a manifest; `turn/start` calls it once per user turn, freezes the result into `Turn.snapshot` with a canonical SHA-256, and the "Why this answer" receipt projects that snapshot back for the user. Memory is two-layered: permanent (`global`) facts gated by an off/ask/auto mode, and temporary (`conversation`) facts written by a background producer that are always on. Voice commands are split into an exact whole-utterance grammar (safe, no model), and a Jev option-classifier used only when the grammar misses.

## Relevant Files
- `apps/api/app/domain/context.py` — the compiler itself (selection, truncation, hash, manifest, `validate_assembly`).
- `apps/api/app/services/context_assembly.py` — reads what the compiler may consider (limits, exclusion lineage, retractions).
- `apps/api/app/routes/worker.py` — `turn/start` / `turn/finalize`: builds instructions, compiles, stores the snapshot, schedules background work.
- `apps/api/app/services/turn_context_receipt.py` — the per-turn "why this answer" projection (redacts system rules and excluded text).
- `apps/api/app/services/memory_mode.py`, `memory_scope.py`, `temporary_memory.py`, `memory_visibility.py`, `memory_auto.py`, `conversation_delete.py` — modes, scope, hide/delete/scrub.
- `apps/api/app/services/voice_exclusions.py`, `context_operations.py` — consent-first forget/restore and signed exclusion + undo.
- `apps/api/app/domain/commands.py`, `services/commands.py`, `services/jev.py`, `domain/ui_routing.py`, `services/command_classification.py` — command grammar and Jev gate.
- `apps/web/src/lib/commands/*`, `chat/ChangeToast.svelte`, `memory/{memory,scope,chatMemoryMode}.ts`, `context/*` — toast, undo-by-id, scope badges, receipt UI.
- `services/voice-agent/main.py` — per-turn ordering: compile -> command -> reply; early Jev classification.

## Findings

**1. One turn's prompt: blocks, order, bounds**
- Order is fixed (apps/api/app/domain/context.py:297-317): 1 one synthetic `system` message (system rules); 2 memories; 3 history; 4 tool results; 5 current user turn last. Memories and tool results sorted chronologically with retractions forced last (context.py:268-275); history/current turn keep caller order.
- There is no separate "preferences block". System rules = `BASE_INSTRUCTIONS` + Wordle rule + tier length guidance + voice/prose rules, composed deterministically (domain/policy.py:188-203, called at routes/worker.py:351). Speaking speed, captions, voice and response preference travel as `ModelRequest.settings` / `response_policy`, not prompt text (routes/worker.py:780-803).
- Memory and tool content never gets a privileged role: both wrapped as inert JSON envelopes labelled "untrusted memory/tool data, id=..." and sent as `user` (context.py:102-130, 80-99, 302-313). Only the synthetic instruction entry is `system`.
- Bounds: total 16,000 chars (`DEFAULT_MAX_CHARS`, context.py:22, enforced in `_truncate` 331-356); a single entry >16,000 raises `CONTEXT_ENTRY_TOO_LONG` (366-369); current turn alone over the remainder -> `CONTEXT_BUDGET_EXCEEDED` (HTTP 413, routes/worker.py:611-613); truncation keeps newest records (348-356). `token_estimate = len(prompt)//4` (context.py:395).
- Retrieval bounds: 20 history turns sent (100 read for dependency closure); 200 memory candidates; 50 tool results; 5 retractions; 200-node closure (services/context_assembly.py:25-35, 77-78). Worker caps: 64,000 context bytes / 1,024 output tokens (services/voice-agent/main.py:88-110); 16,384 input-token byte bound (domain/budget.py:14,30-31).
- Exclusions cascade via joint fixpoint: blocking a memory also blocks history turns restating it, assistant replies derived from it, and tool results derived from those (context_assembly.py:838-902); unknown provenance fails closed while any exclusion is active (863, 876-898).
- Storage/hash: `turn.snapshot = compiled.to_snapshot()` + `weather_policy` + `memory_proposal` lookup key + full `model_request` (routes/worker.py:767-820). Hash = SHA-256 over canonical JSON `[{role,content}]` (context.py:72-77, 214-215), stored top-level and in manifest; `validate_assembly` re-checks revision, message hash and pipeline-config hash before commit (context.py:409-427, worker.py:828). Replay re-validates (services/voice-agent/snapshot_request.py:48-68, 122-141). A `context_snapshots` table exists (infrastructure/database.py:278-286) but the live path writes only `turns.snapshot`; no writer found.
- "Why this answer" receipt (turn_context_receipt.py:350-403): `turn_id`, `revision`, 12-char projection digest (deliberately NOT the prompt hash, 333-342), `history_count`, `included[]` (id, kind, text<=400, trust, withheld), `excluded[]` with reason (hidden|deleted|excluded_in_conversation|source_of_blocked_memory|restates_forgotten_fact|derived, 289-315), `budget{used_chars,limit_chars}`, `previous_turn_id`, `diff{added,removed}`. System instructions, pipeline config, excluded text never read back (1-8, 232-265). UI: `TurnContextReceipt.svelte` -> `ContextReceiptPanel.svelte`.

**2. Memory modes and act -> show -> undo**
- off / ask / auto: conversation override if valid, else account default, else `auto`; unknown stored value fails closed to `off` (services/memory_mode.py:20-29). Per-chat override `PUT /conversations/{id}/memory-mode`, `mode: null` = follow default (apps/web/src/lib/memory/chatMemoryMode.ts:135-153).
- Mode gates capture only. `off` -> no proposal armed (routes/worker.py:334-346); existing facts still reach the prompt. `off` leaves temporary memory on (domain/commands.py:627-629; temporary_memory.py:3-4).
- ask: `turn/start` records a signed proposal (worker.py:822-827), appends an "ask to confirm" instruction; confirm via `/internal/agent/memory/confirm`, re-checks mode, refuses credentials (worker.py:405-431).
- auto: `/internal/agent/memory/auto` -> `auto_commit_memory`: re-checks policy, saves (replacing same-subject fact), journals `ContextOperation(command_type="memory_auto_save", outcome="applied")` (memory_auto.py:67-191). Response `change = {id, kind, label, undoable, memory_id}` (50-58).
- show/undo: client stores `state.change`, renders toast with label + Undo (commandStore.ts:228-238; chat/ChangeToast.svelte:44-63). Undo posts the change id; `performUndo` per-id guarded, shows "Undone." (changeUndo.ts:26-50). Server `undo_change` loads journal row, re-verifies status+version via `revert_decision`, tombstones new row, restores superseded one, scrubs withdrawn fact's copies, marks journal `undone` (memory_auto.py:269-366; domain/memory_changes.py:38-54; refuses on conflict).
- Forget/restore is a separate consented act: `hide_target` previews exact ids, stores pending op + signed token (TTL 300s), applies active->hidden only on "yes", returns `operation_id` (voice_exclusions.py:480-598, 1155-1182); "undo" unhides most recent hide (740-814); explorer exclusion uses signed proposals + `confirm_proposal`/`undo_operation` with revision bump + idempotency key (context_operations.py:412-524, 643-750).

**3. Scope, cascade, "scrub every copy"**
- `global` = permanent, every chat; `conversation` = temporary, source chat only (memory_scope.py:15-26); UI copy "This chat only / deleted with this chat" (memory/scope.ts:10-19). Temporary: 30 per chat, 200 chars, no embeddings (temporary_memory.py:32-34, 58-62).
- Hide: memory-level, reversible, no consent, hides everywhere (memory_visibility.py:1-10, 109-114). Delete: tombstone (status=deleted, content/subject/embedding wiped, `_lineage` walks correction versions), never reachable by voice or model tool (memory_visibility.py:8-9, 514-521; domain/commands.py:311-321).
- `scrub_copies` (memory_visibility.py:402-471), shared by delete, conversation-delete, auto-save undo, one transaction: lexical terms; `MemoryWriteRequest` proposal rows (tombstoned, tokens/text dropped, unclaimed ones matched by exact text); `MemoryCaptureDecision` receipts; turn snapshots containing id or text (incl. JSON-escaped variants) then RE-HASHES `canonical_prompt_sha256`/manifest (275-289, 369-388); tool-call results; `ContextOperation` journal payloads (queries, previous_content, spoken lines), `applied`->`deleted` (423-471).
- Deleting a conversation: tombstones its temporary memories + lineage, scrubs copies, blanks turn text/snapshots, deletes `ContextSnapshot`, exclusions, proposals, decisions; keeps the auto-save journal of any surviving global fact (conversation_delete.py:114-149, 84-111).

**4. Off the critical path**
- Temporary-fact extraction: `turn/finalize` commits the exchange first, then queues title generation and `run_temporary_memory_producer` via `BackgroundTasks` (routes/worker.py:889-902); one small budget-capped JSON call, every failure a silent no-op (memory_producer.py:1-11, 38-52).
- Jev UI classification starts inside `turn/start` concurrently with compilation, keyed (conversation, request_id), TTL 120 s; `/command` awaits the same task (services/command_classification.py:1-10, 82-102; worker.py:702-710).
- Embedding of a promoted permanent fact is best-effort after commit (temporary_memory.py:188-212). Budget reservations prepaid in background (services/voice-agent/main.py:694-726).
- ON the critical path: proposal detection (pure regex `propose_memory`), context read/compile, `validate_assembly`, the command lookup (`command_for`, awaited before reply, main.py:1108-1141).

**5. Voice commands**
- Grammar first: only an exact whole utterance is a command. `normalize_utterance` strips case, trailing punctuation and whole-utterance wrappers ("hey/ok/so", "can you please", trailing "please"), then dictionary/regex match; quoted, negated, compound or longer utterances do not match (domain/commands.py:380-397, 420-445). Compound deliberately unrepresentable (135-137). Destructive-sounding phrasings ("delete/remove ...", "what do you remember", "clear memory") return an explicit "not by voice" result (301-338).
- Precedence in `/command`: consent answer -> restore/undo memory -> exact grammar -> approved voice name -> Jev (services/commands.py:98-124, 217-234). Early classification skipped for texts a deterministic path handles (command_classification.py:43-57).
- Jev is an option classifier: small choice questions (route, family, theme, captions, speed, voice, memory_op); an action only when family and its detail answer each reach 0.85 and agree, and route is not a confident `conversation`; else None -> normal chat (domain/ui_routing.py:28-45, 60-68; services/commands.py:237-264). Scope prompt excludes negations, preferences, quotations, feature questions (ui_routing.py:51-58).
- A resolved command replaces the model for that turn: worker speaks the stored `spoken` line and publishes the result to the room; model not called (main.py:958-1005, 1130-1141). Failed publish asks UI to resync settings.
- Effect classes: theme browser-local; speed/captions/voice owner settings via `/v1/settings/actions`; per-chat memory mode via conversation dispatcher; end call / mute / new conversation local UI effects with fixed lines (services/commands.py:134-214; domain/commands.py:631-637).

**Three example utterances**
1. "Hey, dark mode please" -> normalises to `dark mode` -> `SetTheme(theme="dark")` (domain/commands.py:137); no server write, client applies locally; spoken "Dark mode on." (674-679).
2. "Turn memory off" -> `SetMemoryMode(mode="off", scope="chat")` (domain/commands.py:108-110) -> conversation-scoped dispatch; spoken "Memory is off for this chat." (or the variant noting temporary facts are still kept, 609-613, 627-629).
3. "Undo" -> `memory_undo_requested` -> `undo_last_hide` unhides most recent hide in this chat, journals an `unhide`; spoken "Brought back '<memory text>'." or "There is nothing to undo." (domain/commands.py:229-231, 509-511; voice_exclusions.py:740-814).
Contrast: "I love dark mode" is not a row and Jev classifies it `conversation` -> ordinary chat; "dark mode and hide captions" -> `multiple_commands`, "I can only make one change at a time. Which one should I do first?" (ui_routing.py:46, 87).

## Caveats
- `context_snapshots` has no live writer found; only `turns.snapshot`.
- Client handling of EndCall/MuteMicrophone not traced; say "published to the UI".
- `off` stops new capture only; it does not evict existing facts from the prompt.
- The tool metadata reported 4 changed files under presentation/deck/ (common.py, pyproject.toml, scenes_a.py, uv.lock); the task was read-only, so these are probably pre-existing work in that worktree, not edits by the researcher. Not verified.
