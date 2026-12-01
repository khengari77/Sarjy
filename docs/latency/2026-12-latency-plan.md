# Voice latency plan, December 2026

Tracks #264. Follows the 29 November benchmark in #363.

**Target:** server-clock time to first audio (TTFA) p50 ≤ 1,500 ms and p95 < 2,500 ms, at no cost (code and
environment variables only).

**Status:** not met. Fixes 1 to 3 (#383, #384, #385) and the filler threshold (`REASSURANCE_AFTER_SECONDS=2.0`)
are merged and deployed. The benchmark after them is **1,738 ms p50 / 3,536 ms p95** (section 7). Round 2 is in
section 8.

Every number below names its source. "Benchmark" means `scripts/voice_latency_probe.py --live --rounds 6`
(6 calls of 20 scripted turns on a throwaway production account). "Real turns" means production `turn_metrics`
rows from people using the app.

## 1. Baseline

Benchmark on production, **30 November 2026, 22:51–23:14 UTC**, 121 turns with stage timings, 114 with a TTFA.
Deployed code: API `deploy/api` a5328be (main through #372, so it includes the memory observer #366/#367 and the
per-user usage limit #369). **#375 (32,000-character context, 50-turn history) is merged but not deployed**, so
its effect cannot be measured live yet; section 3 (F6) covers it offline.

| Stage (ms) | n | p50 | p90 | p95 | 29 Nov p50 (#363) |
|---|---|---|---|---|---|
| **Time to first audio, server clock** | 114 | **2,171** | 4,263 | **4,819** | 1,769 |
| End-of-turn wait | 121 | 390 | 1,201 | 1,201 | 391 |
| Speech to text | 121 | 287 | 335 | 339 | 260 |
| `turn/start` as the worker sees it | 121 | 745 | 1,020 | 1,231 | 584 |
| ↳ API handler | 121 | 469 | 700 | 805 | 328 |
| ↳ of which database statements | 121 | 335 | 535 | 595 | 242 |
| ↳ outside the handler | 121 | 273 | 339 | 378 | 247 |
| Model first chunk | 85 | 621 | 946 | 991 | 481 |
| Model response headers | 121 | 275 | 298 | 333 | 276 |
| Reply held after it was ready (`release_wait_ms`) | 121 | 63 | 616 | 822 | – |
| TTS first byte | 114 | 222 | 406 | 481 | 212 |
| `/command` (parallel with the model) | 121 | 421 | 895 | 1,026 | 394 |

Share of turns: 1% at or under 1.5 s, 34% at or under 2 s, 75% at or under 2.5 s. 18% of turns hit the 1.2 s
end-of-turn cap.

| Kind of turn | n | p50 | p90 | p95 |
|---|---|---|---|---|
| ui_command | 24 | 1,910 | 2,364 | 2,403 |
| chat | 46 | 2,148 | 2,558 | 3,337 |
| negative | 11 | 2,259 | 3,756 | 4,000 |
| memory | 23 | 2,696 | 5,051 | 6,057 |
| weather | 10 | 3,685 | 5,526 | 7,253 |

Turn kinds are assigned from the transcribed text of the scripted phrases.

**The baseline is 400 ms slower at p50 than on 29 November.** Stage by stage:

- `turn/start` is 161 ms slower: 93 ms of it in database statements. Each statement costs about 84 ms here
  (335 ms over 4 statements; 242 ms over 3 on 29 November, 81 ms each), so this is the one statement the usage
  limit added (F2), not a slower database.
- Model first chunk is 140 ms slower with the same response-header time and the same request size. Real turns
  show the same swing with no code change (478 ms on 29 Nov 14h, 578 ms an hour later, 634–651 ms on 30 Nov,
  643 ms on 24–25 Nov). This is the provider's own variation: **a run-to-run p50 difference under about 150 ms
  proves nothing unless the stage it belongs to moved.** Compare stages, not headlines.
- The tail is worse because tool turns are (F4): weather p50 3,685 ms against 1,959 ms.

Real turns, for comparison (production, 25–30 November, 1,179 turns): TTFA p50 2,003 ms and p95 4,006 ms without
an active exclusion, 2,275 and 4,217 ms with one.

## 2. The critical path of one turn

From the user stopping to the first audio byte, in order.

| # | Stage | Waits for | Can it shrink? |
|---|---|---|---|
| 1 | End of turn | Voice activity silence (0.30 s) plus the SDK endpointing delay. When the turn detector judges the sentence unfinished it waits `ENDPOINTING_MAX_DELAY_SECONDS` (1.2 s) instead. | Little: the early reply works during the wait (F3). |
| 2 | `POST /internal/agent/turn/start` | The model call cannot start until it returns. One request; inside it BEGIN, the locked read, the usage read, the combined context read, the insert and COMMIT, each a round trip to the database pooler (a bare `select 1` is 28–67 ms, #362; ours average 84 ms). | Yes: one statement fewer on every turn (F2), four fewer and no megabyte read on accounts with a hidden or deleted memory (F1). |
| 3 | Model first chunk | Starts when `turn/start` returns. Runs in parallel with `/command`; the reply is held until `/command` answers. | `/command` holds the reply back on 23% of turns, by 98 ms at p95 (F5). |
| 4 | TTS first byte | Each word is sent to Deepgram as it arrives; the speech budget is prepaid (`tts_reserve_ms` is 0). | Not pursued: 222 ms p50 is close to the published figure for this provider (243 ms). |

Most turns (84%) start step 2 early, on the final speech segment, and are adopted by the turn hook
(`PREEMPTIVE_GENERATION`). Tool and memory turns add a second model call after the tool runs. Those turns are
the tail (F4).

## 3. Findings

### F1. One hidden or deleted memory makes every later turn slow (new)

- **Evidence, real turns:** 1,179 production turns from 25 to 30 November. With an exclusion active (123 turns,
  2 of 7 accounts) the database time of `turn/start` is **462 ms p50 / 1,300 ms p95**. Without (1,056 turns) it
  is **206 / 345 ms**. In one real call the database time went from about 250 ms to about 750 ms on the turn after
  a memory was deleted and stayed there for the rest of the call.
- **Cause:** when any memory is hidden, deleted or excluded, `read_context_inputs` reads the whole stored snapshot
  of every turn in the window to find which replies were generated from it. A snapshot holds the compiled prompt
  (15–25 KB per turn). It then looks up the instruction id and the memory ids as if they might be turns.
- **Offline reproduction** (real handler, 81-turn conversation, one deleted memory): 7 statements and 1,338 KB of
  snapshots read per turn. The two keys the code uses are 121 KB.
- **Why the benchmark missed it:** the scripted call forgets a memory and undoes it on the next turn.
- **Fix:** read only the two keys; skip lookups for ids already known to be memories. 7 statements → 4.
  Same output on SQLite and Postgres.
- **Saving:** about 250 ms p50 and 900 ms p95 on affected turns (10% of real turns). None in the benchmark.
- **Risk:** low. The exclusion suites pass unchanged; one test that pinned the old query text is rewritten.

### F2. The per-user usage limit added a database round trip to every turn (new)

- **Evidence:** #369 reads the owner's usage window with its own statement after the lock. Production has
  `USAGE_LIMIT_ENABLED` on. Statement count per `turn/start`: 4 with the limit on, 3 with it off.
- **Fix:** read the window row in the locked statement (one more outer join; only the conversation is locked).
- **Saving:** one statement on every turn: about 80–90 ms at p50 in this baseline (the 93 ms the stage grew by).
- **Risk:** low. The window is read at the lock statement instead of just after it. The limit already allows one
  reply of overshoot, and the charge still happens with the metrics upload.

### F3. The 1.2 s end-of-turn cap costs about 100 ms, not 800 (checked, not worth changing)

- **Evidence:** end-of-turn wait is 390 ms p50 and exactly 1,201 ms on 18% of benchmark turns. The SDK waits
  `ENDPOINTING_MAX_DELAY_SECONDS` when its turn detector scores the utterance as unfinished; short commands
  score that way most often (45% of real turns of one to three words, 17–19% of longer ones).
- **But the wait is not idle.** With early replies on, `turn/start` and the model run during it. Real turns,
  29–30 November: capped turns of one to three words have TTFA p50 1,874 ms against 1,762 ms uncapped (n=83);
  four to six words, 2,142 against 1,999 ms (n=95).
- **Conclusion:** lowering the cap to 0.8 s would save roughly 100 ms on one turn in five and would cut off
  speakers who pause mid-sentence for 0.8–1.2 s. Not proposed. This agrees with #363.
- Capped turns of seven or more words are 3,297 ms against 1,883 ms, but those are the silent tool turns of F4.

### F4. Tool turns are silent for four seconds because early replies never get the filler (cause found)

- **Evidence, this baseline:** 102 of 121 turns (84%) were answered by an early reply, started on the final
  speech segment before the turn hook (`PREEMPTIVE_GENERATION` is set on the production worker). Of the 20 tool
  turns among them, **1 spoke the "One moment" filler** and 19 were over 2.5 s: TTFA p50 4,257 ms, p90 5,254 ms.
  The 3 tool turns that took the ordinary path all spoke the filler: p50 2,696 ms.
- These 19 turns are two thirds of all baseline turns over 2.5 s (29), so they set the p95.
- **Cause:** `_serve` is called with `filler=False` for an early reply. That was right when an early reply
  could speak before the turn adopted it. Since the adoption gate was added, an early reply yields nothing
  until the turn adopts it, so the rule only removes the filler from 84% of turns.
- **Per phrase:** "What is the weather in Riyadh?" 4,368 ms p50 with a filler on 1 of 6; "Remember that I
  prefer tea" 4.3–5.2 s with no filler on any of 6.
- **Fix:** an adopted early reply gets the filler like any other reply, and the turn hook restarts the filler
  clock at adoption so the 1.6 s is counted from the same instant as on ordinary turns.
- **Saving:** about 1.5–2.5 s of silence on tool turns (first audio at roughly 2–3 s instead of 4–5 s). The
  first audio is the filler phrase; the answer itself arrives when it did before.
- **Risk:** low. Nothing is spoken before adoption (a test covers it). Command, consent and Wordle turns stay
  excluded by the unchanged `_reassurance_allowed`.
- **Side effect:** the filler is for any slow reply, not only tool turns. About 15% of ordinary chat turns on
  the early path (first audio later than 1.6 s after the hook; 21 of 144 real turns) would now start with it,
  as they already do on the ordinary path. `REASSURANCE_AFTER_SECONDS=2.0` would cut that to about 6% and keep
  it on tool turns (17 of 20). Left at 1.6 s for the owner to decide.
- **Also seen, not fixed here:** when the classifier names a memory tool, the early reply is discarded and the
  model is asked again with the tool forced, about 350–450 ms later than it could start. And the timeline marks
  (`t_*`) are missing on early-path turns, which is why `turn_timeline.py` shows so few of them.

### F5. `/command` rarely holds the reply back

- **Evidence:** over 142 chat turns, `/command` finished after the model's first chunk on 23% of turns. The
  extra wait was 0 ms at p50 and 98 ms at p95.
- **Consequence:** asking for the classification earlier is worth at most about 100 ms at p95. Low priority.

### F6. The window slide resends the whole history uncached (after #375)

- **Evidence, simulation with the real `compile_turn_context`:** up to turn 25 each prompt shares 96–99% of its
  text with the previous one (about 90 new tokens). From turn 26, when the 50-turn window starts to slide, the
  shared part falls to 22% with no memories, 63% with 60 and 75% with 120: about 2,300 tokens uncached per turn.
  With long replies the 32,000-character budget also truncates, and 5,000–8,400 tokens are uncached per turn.
- **Does it cost time?** Not shown. The November probe found no relation at 1,200–1,500 tokens. A sweep from
  this machine at 1,000–8,000 tokens was dominated by upload time (a rejected request of the same size took as
  long), so it proves nothing about the provider.
- **Status:** #375 is merged but not deployed, so production cannot show it yet. Recorded as a risk to check
  with `provider_headers_ms` against `request_bytes` after #375 is live. No fix proposed without that evidence.

### F7. The 250 ms outside the handler is not distance and not response size

- The worker runs in Frankfurt (LiveKit `eu-central`), the API in Amsterdam behind an edge proxy in Aachen.
- `/command` returns a small body and has the same gap as `turn/start` (about 220 against 250–270 ms), so the
  size of the response explains at most 50 ms. This agrees with #363's rejection of trimming the snapshot.
- HTTP/1.1 and HTTP/2 measure the same from outside. The connection is reused (`api_connect_ms` 0).
- **Not resolved.** The remaining suspect is the edge proxy's own hop to the origin. Nothing at no cost removes
  it except making fewer sequential requests, and the critical path already has one.

### Smaller checks

- **Round trips in `turn/start`:** six with the usage limit on (BEGIN, lock, usage, combined read, insert, COMMIT).
  `x-db-ms` counts the four statements, not BEGIN and COMMIT.
- **Connection reuse:** `api_connect_ms` is 0 at p50 and p95 in the benchmark; the worker reuses its connection.
- **Text to speech:** the Deepgram plugin sends each word as it arrives and flushes at the end of a segment, so a
  long first sentence does not delay the first audio. The speech budget never made the first words wait
  (`tts_reserve_ms` 0 at p95). The connection is pooled for an hour and reused; a speed change drops it
  (the speed is part of the connection URL), so the one utterance after a change reconnects. Why TTS p95 is
  481 ms otherwise was not found.
- **Worker CPU:** event-loop lag is 4–6 ms at p50 and 17–27 ms at p95. The request is still built twice per chat
  turn (about 4 ms, #359 tried removing it and reverted).
- **What `/command` waits for:** the classification already starts inside `turn/start`. On an early reply
  `/command` itself is only sent once the turn hook adopts the reply.

## 4. Ranked plan

Savings overlap, so they are given per group of turns, not summed.

| Order | Fix | Turns it helps | p50 | p95 | Risk | Guard |
|---|---|---|---|---|---|---|
| 1 | F1: provenance keys only (#383) | real accounts with a hidden or deleted memory (10% of turns) | −250 ms on those | −900 ms on those | low | exclusion and bounded-retrieval suites, statement test |
| 2 | F2: usage read in the lock statement (#384) | all | −80 to −90 ms | same | low | usage-limit suite, statement test |
| 3 | F4: filler on adopted early replies (#385) | tool turns on the early path (17% of turns, two thirds of those over 2.5 s) | 0 | first audio at 2–3 s instead of 4–5 s | low | reassurance, preemption and early-reply suites |
| 4 | F5: earlier classification | 23% of chat turns | 0 | up to −100 ms | medium | command-trust suite |

**What this adds up to.** Fix 2 moves the benchmark median by about 85 ms (2,171 → about 2,085 ms). Fix 1 does
not show in the benchmark; it removes about 250 ms at p50 and 900 ms at p95 for the real turns it affects. Fix
3 acts on the tail: with the filler back on tool turns the benchmark p95 should fall from 4.8 s to roughly
3.0–3.5 s.

**The targets are not reachable with these fixes.** The median chain today is the final transcript (about 290 ms
after speech ends), `turn/start` 745, model 621 and TTS 222 ms; the end-of-turn wait overlaps the first two. After fix 2, `turn/start` is still five database round trips (BEGIN, lock, read,
insert, COMMIT) at 45–85 ms each plus the 270 ms outside the handler, and the model's first chunk moves between
480 and 650 ms by the hour.

### Two larger changes, listed for the owner's decision (not built)

1. **A one-statement `turn/start` when nothing changed since the last turn.** The API keeps the inputs of the
   previous turn in memory, compiles the next context from them, and writes the turn with a single guarded
   `INSERT ... WHERE` that succeeds only if the conversation, session, settings, usage window, memories,
   exclusions and tool results are exactly as cached; anything else takes today's path. Five round trips become
   one: about −300 ms at p50. Risk is high: the guard has to cover everything the full read sees, or a hidden
   memory could survive one turn. It needs its own design and review.
2. **Starting the model before `turn/start` returns**, from the previous turn's snapshot, and using that reply
   only when the compiled prompt turns out identical. Up to about −600 ms at p50. It sends the previous context
   to the model provider before the API has confirmed it, which touches data erasure (a memory deleted in the
   app between turns) and the usage limit. A shadow mode that only compares prompts and sends nothing would
   measure how often they match, at no risk.

Either one is needed to reach a 1,500 ms median; together with the fixes above they would land near it.

## 5. Measurements still owed

- **A timeline for early replies.** The `t_*` marks are recorded only when the turn hook opens the turn, so 84%
  of turns have none, and about 290 ms of the median is not attributed to any stage. Recording them needs one
  new stage field for where the hook falls, which the API must accept before the worker sends it (the metrics
  route rejects unknown fields).
- `provider_headers_ms` against `request_bytes` once #375 is deployed, for F6.

## 6. Not redone

The dead ends listed in #363 (merging the lock and history reads, trimming the snapshot for transfer time,
prefilling the speech budget, `turn/start` on the provisional transcript, a direct database connection, moving
hosts) were not revisited. F7 adds evidence for the second.

## 7. Result of round 1 (benchmark, 1 December 2026, 06:00–06:22 UTC)

Deployed: API and worker from `main` b9a2c5b (#383, #384, #385), worker secret `REASSURANCE_AFTER_SECONDS=2.0`.
Same protocol as section 1. 119 turns with stage timings, 113 with a TTFA.

| | Before (30 Nov, 22:51 UTC) | After (1 Dec, 06:00 UTC) |
|---|---|---|
| **TTFA p50 / p95** | **2,171 / 4,819** | **1,738 / 3,536** |
| First audio within 1.5 s | 1% | 20% |
| First audio within 2.0 s | 34% | 72% |
| First audio within 2.5 s | 75% | 86% |
| `turn/start` p50 / p95 | 745 / 1,231 | 389 / 651 |
| ↳ database statements p50 / p95 | 335 / 595 | 154 / 308 |
| ↳ outside the handler p50 | 276 | 185 |
| Model first chunk p50 / p95 | 621 / 991 | 659 / 1,129 |
| `/command` p50 / p95 | 421 / 1,026 | 260 / 582 |
| TTS first byte p50 / p95 | 222 / 481 | 218 / 437 |

| Kind of turn | Before p50 / p95 | After p50 / p95 |
|---|---|---|
| ui_command | 1,910 / 2,403 | 1,582 / not computed |
| chat | 2,148 / 3,337 | 1,798 / 2,328 |
| negative | 2,259 / 4,000 | 1,707 / not computed |
| memory | 2,696 / 6,057 | 2,270 / 7,005 |
| weather | 3,685 / 7,253 | 1,896 / 2,572 |

**What can be credited to the fixes.** Three things changed between the runs: the fixes, a cleanup deploy two hours
earlier (#375, #377–#380, `DB_POOL_SIZE=5`, migration 0024) and the hour of day. `/command`, which no fix touched,
also got faster (database 165 → 92 ms), so most of the `turn/start` gain is the cleanup deploy or the hour, not
these fixes. Per fix:

- **#385 (filler on early replies): confirmed.** Weather turns over 2.5 s fell from 6 of 12 to 1 of 12; their first
  audio is the filler at about 1.4–2.0 s.
- **#384 (usage read in the lock):** one statement fewer, worth about 50–85 ms; this run cannot isolate it.
- **#383 (provenance keys only): not exercised.** The scripted calls never leave a hidden memory in place.

**What sets the tail now.** 12 of the 16 turns over 2.5 s are memory turns. Round 2 found why (F8).

## 8. Round 2 (started 1 December 2026)

### F8. An automatic memory save makes about 74 sequential database round trips

- **Evidence:** CranL request log for both probes: `POST /internal/agent/tool/memory-propose` takes 3.7–10.5 s
  when it saves (5 of 5), 0.4–1.0 s when the fact was already saved. Locally that request issues 52 statements in
  11 transactions, plus an OpenAI embedding on a new connection.
- **Effect:** "Remember that I prefer tea" turns: TTFA p50 4,148 ms, p95 8,696 ms, all 6 over 2.5 s.
- **Fix, part 1 (owner's choice):** run the save's checks synchronously, speak a fixed line, commit after the reply
  (`MEMORY_BACKGROUND_SAVE`). The tool call drops to about 21 round trips.
- **Fix, part 2:** cut the round trips of the save itself, behaviour unchanged.

### Measured and dropped

- **Flushing the TTS stream after the first sentence or clause:** Deepgram already starts audio at the first sentence
  boundary without a flush (offline, n=36: 408 ms with today's single flush, 402 and 416 ms with an early flush).
- **An instruction for a short first sentence:** 26 ms at p50 (n=18 each), inside the noise.

### Decided, not yet built

- **Speculative model start** from a context the API compiles ahead of time, used only when `turn/start` returns
  the same hash. Shadow mode first (match rate only, nothing sent). Chosen over a per-chat SQLite copy in the worker,
  which would make the worker a second authority over erasure, saves and the usage limit.
- **Using the end-of-turn wait** for the classification and the forced memory call.
- **Deepgram Flux** for speech to text, behind a switch. The owner accepted that it may cost slightly more than
  Nova-3 (list prices match; the current promotion is $0.0065 against $0.0048 per minute).

