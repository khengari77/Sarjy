# Latency PR audit, 2026-11-19 to 2026-11-29 (115 PRs, #193-#362)

Evidence levels: **A** measured before/after in production; **B** production baseline of the removed cost plus an expected saving (no after number); **C** counted reduction only (statements, bytes), ms are arithmetic; **D** measurement tooling; **E** no gain / reverted / rejected.
All per-PR numbers are as written in the PR bodies and linked issues; they were NOT re-measured unless marked "this session". Auditors were opencode researchers (deepseek flash): spot-checked, not fully re-verified.

## Program-level numbers (production)
| When | Metric | p50 / p95 ms | n | Source |
|---|---|---|---|---|
| 11-24 06:00 | worker TTFA (first record, before any latency PR) | 3164 / 5247 | >=8 | latency-history.json |
| 11-24 (later) | worker TTFA "baseline" | 2220 / 3110 | 56 | #264 body |
| 11-25 08:00 | worker TTFA | 1986 / 2935 | >=8 (554 summary) | latency-history.json, #272 |
| 11-29 14:40 | server TTFA, scripted 6 calls x 20 turns | 1769 / 3376 | 118 | #363 (this session) |
Caveats: the quoted "2.2 s / 4.3 s" baseline mixes #264 (3.11 s p95) with an hourly bucket (4376). The 11-29 scripted mix is heavier on tool turns than real traffic, so compare p50 only. Goal p95 moved from 2000 (#264/#272) to 2500 (#359/#363).

## Per-PR table (latency PRs only)
| PR | Merged | What it did | Documented effect | Level |
|---|---|---|---|---|
| #354 + secret | 11-29 | VAD min silence 0.55 -> 0.30 s (worker secret) | end-of-turn p50 577 (PR body, 292 turns) -> 392 (this session, n=60; 391 at n=118) | A |
| #357 | 11-29 | model call no longer waits for budget reservation | before p50 253 / p95 497 (PR body, 300 turns); stage now ~0 (metric meaning changed) | B |
| #222 | 11-24 | start model reservation at end of user turn | before p50 392 (live); "up to ~390 ms" expected | B |
| #358, #359 | 11-29 | web greeting hold + parallel setup; bootstrap parallel with room connect | none in PR; this session cold start click->agent ~4.0 s (n=2) -> 2.03 s p50 (n=20) | A (thin baseline) |
| #241 | 11-24 | /command 4 statements -> 2 | baseline /command 900-1400 ms (PR); now 394 p50 (n=118, this session), off critical path | B |
| #233/#239/#248/#260 | 11-24 | turn/start statements 12 -> 9 -> 8 -> 6 -> 3 | counts in tests; ~30 ms/statement assumed; turn_start worker-observed 803 (#222, live) -> 584 (this session) | C/B |
| #261 | 11-24 | budget reserve 5 round trips -> 1 | estimate ~30 ms each | C |
| #203 | 11-24 | text to TTS without waiting for a budget POST | 63/94 replies < 64 chars were held; provider onset ~250 ms after first words (n=3) | B |
| #212 | 11-24 | start model while /command pending | none documented | E/B |
| #215 | 11-24 | keep classifier client alive, drop embeddings read, VAD at startup | none documented | C |
| #231 | 11-24 | keep connections 50 s, retry stale socket | none documented | C |
| #256 | 11-24 | warm DB/Jev/DeepSeek on speech start | none documented | C |
| #262 | 11-24 | weather/tool turns | baseline 4-6 s weather turns; now weather p50 1959, p95 3687 (this session) | B |
| #246/#247 | 11-24 | stable, append-only prompt prefix | none; later cache probe says hit rate does not move latency | E |
| #294 | 11-26 | no Wordle tools/rules unless popup open | ~600 tokens/request less; TTFA never measured | C |
| #306/#307 | 11-26 | classify during turn start | designed 0-670 ms p50; production data in #227: p50 effect ~0-4 ms, tail only | E |
| #356 | 11-29 | one auth/request, narrower /command read, wider warm | estimates 30 ms/req, 10-40 ms /command; unmeasured | C |
| #361 | 11-29 | warm pool (LIFO + keepalive), reuse LiveKit client | context: fresh DB connection ~640-750 ms; gain unmeasured | C |
| #328/#329/#331 | 11-27/28 | pre-rendered greetings, browser plays greeting at call start | none; qualitative (silence during 10-20 s worker cold start) | C |
| #263 | 11-24 | one filler phrase when reply is slow | perceived only; ttfa_ms unchanged | C |

## Measurement/diagnostic PRs (enable evidence, no speed-up)
#202, #213, #234, #237, #238, #245, #249, #255, #265, #266, #271, #273, #330, #355, #362 (+ #362 result this session: DB round trip 28-67 ms via pooler; direct host unreachable).

## Tried and did not help, reverted or rejected
- #242 re-enabled preemptive generation by accident; #252 fixed it (37 of 76 turns split into pairs, 15 of 40 probe turns unanswered during the regression).
- #267 preemptive generation shipped off by default; #272 data shows no p50 gain and worse p95.
- #253 LIFO pool closed (strands connections) and later re-done in #361; #240 speech-budget prefill closed (later done in #359).
- #300 prompt-cache probe closed: hit rate does not move latency at current prompt sizes.
- #360 TTS prewarm closed: tts_reserve_ms p50/p95 = 0 over 250 turns.
- #359 "build the request once" tried and reverted (~10 ms).
- #332/#336/#341 web retries add up to ~1.3 s worst-case wait on failures: availability, not speed.

## Do not present
- Per-PR ms numbers as measured savings (they are estimates unless level A).
- #356 and #361 savings added together (overlapping path).
- The stacked stage chart total (it double counts command + model first chunk).
- The 3164 -> 1986 drop as the result of the 11-29 sprint (it happened 11-24/25).
