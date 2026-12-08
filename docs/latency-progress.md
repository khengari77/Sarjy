# Voice latency progress, 19 November to 7 December 2026

How Sarjy's time to first audio (TTFA) came down, what moved it, and what did not work. Tracks #264. It replaces the December plan draft (#382), whose fixes have since shipped.

**Best run:** the 2 December benchmark measured **p50 1,190 ms and p95 1,817 ms**. **Latest:** 7 December measured p50 1,469 ms and p95 2,080 ms (see the timeline). The first probe, on 24 November, measured p50 4,678 ms and p95 6,634 ms.

**The aims** were the owner's own, not requirements. Issue #264 set p50 ≤ 1.5 s and p95 ≤ 2.0 s. On 29 November the owner said p50 1.5 s with p95 under 2.5 s "would be fabulous", and the December benchmarks (#363 onwards) measured against that.
- The first run inside p50 1.5 s / p95 2.5 s was 1 December 16:49 (1,346 / 2,272 ms), but with a 1.0 s end-of-turn wait that was reverted the same day. The first at the kept 1.2 s setting was 1 December 18:27 (1,331 / 2,361 ms).
- The first run inside #264's stricter p95 2.0 s was 2 December 13:58 (1,190 / 1,817 ms), in one network window only.

![TTFA over time](img/latency-history.svg)

## How it was measured

- **Benchmark:** `scripts/voice_latency_probe.py --live --rounds 6`. It makes 6 calls of 20 scripted turns on a throwaway production account. From 29 November TTFA is taken from the server's `turn_metrics` rows (server clock); from 1 December on the dedicated probe account. Earlier runs were taken by the probe itself or by the worker, so they are not exactly comparable with the December numbers.
- **Stages:** `scripts/turn_latency_report.py` gives p50/p95 per stage. `docs/latency-profile.md` has the before/after protocol.
- **The raw numbers** are in `docs/data/latency-history.json`, and `scripts/latency_charts.py` draws the charts.
- **Run-to-run noise is large.** A CranL redeploy can land the API on a faster or slower network path, worth about 250 ms of median TTFA. DeepSeek's first-chunk time also swings by about 150 ms between hours with no code change. A fix is credited below only when the stage it targets moved, not from the headline median alone.

## Timeline

| Date (UTC) | Run | TTFA p50 | TTFA p95 | Turns | What changed before it |
|---|---|---|---|---|---|
| 23 Nov | none | none | none | none | Per-turn latency stages recorded for the first time (#202). Nothing was measured before this. |
| 24 Nov 08:12 | first probe | 4,678 | 6,634 | 20 | Accounts and login deploy; streaming reply text to TTS (#203); the probe itself (#213); three latency costs removed (#215); the model's budget reservation starts with the turn |
| 24 Nov 09:32 | probe | 3,244 | 5,313 | 40 | Commits made directly to main that morning (not PRs): connections kept alive between turns and stale ones retried, turn start loads and reads less |
| 24 Nov 18:28 | probe | 2,802 | 5,196 | 40 | Connections warmed when the user starts speaking (#256); ElevenLabs removed, Deepgram Aura-2 only (#257); faster tool turns (#262); one reassurance line for slow replies (#263) |
| 25 Nov 02:17 | probe | 2,903 | 3,926 | 553 | Preemptive generation made opt-in and kept off (#252, #267) |
| 29 Nov 14:40 | benchmark (#363) | 1,769 | 3,376 | 118 | Faster call start: greeting clips played by the browser (#328, #329, #331, #358); worker bootstrap in parallel (#359); fewer API writes per session (#356); warm database pool (#361) |
| 30 Nov 22:51 | benchmark (#382 baseline) | 2,171 | 4,819 | 114 | Slower: the new per-user usage limit added a database statement to every turn start (#369). The model's own first chunk was also slower that night. |
| 1 Dec 06:00 | benchmark | 1,738 | 3,536 | 113 | Round 1 (#383, #384, #385): a hidden memory no longer slows every later turn (7 statements → 4); the usage check costs no round trip; tool turns get the "One moment" filler instead of 4 s of silence |
| 1 Dec 09:49 | benchmark | 1,737 | 3,265 | 113 | Automatic memory saves finish after the reply (#387, #388); one joined read for tool calls (#389); exact "remember that X" skips the model (#390) |
| 1 Dec 11:51 | benchmark | 1,638 | 2,869 | 113 | Deepgram's EU host for speech to text and text to speech (#392); the forced memory call starts during the end-of-turn wait (#394) |
| 1 Dec 15:45 | benchmark | 1,346 | 2,665 | 113 | **Speculative start** (#393, #395, #397, #398): the worker starts the model from the predicted request while `turn/start` runs, and uses the reply only if the API confirms the same request hash. Live calls are told when an app change alters the next prompt (#397). |
| 1 Dec 18:27 | benchmark | 1,331 | 2,361 | 109 | livekit-agents 1.8.13, so the hosted turn detector also sees the agent's last message (#401) |
| 2 Dec 08:57 | benchmark | 1,319 | 2,051 | 105 | App database moved to CranL Netherlands, next to the API; speculation used on 50 of 65 eligible turns |
| 2 Dec 13:58 | benchmark | **1,190** | **1,817** | 115 | Batch 2 (#423–#427): speculation kept exact when UI state is in the prompt, so it was used on 65 of 65 eligible turns with 0 timeouts |
| 7 Dec 08:19 | benchmark | 1,469 | 2,080 | 112 | Slower than 2 Dec. Since then web search (#452), tones (#416, #453), teach-me lessons and Wordle rounds shipped. The model's first chunk went from 564 to 887 ms at p50; end of turn, `turn/start`, the command check and TTS first byte did not move. The extra time was on DeepSeek's side, not the longer prompt: see [The 7 December slowdown](#the-7-december-slowdown). |

Every TTFA figure is in milliseconds.

## What made the difference

Ranked by measured effect on the stage each change targeted:

1. **Speculative model start (1 Dec).** It hides most of `turn/start` (about 400–750 ms of API and database time) behind the model call. It was proven in shadow mode before going live: the corrected prediction was exact on 220 of 220 eligible turns. The median dropped about 290 ms in the next run, and making the prediction exact on every eligible turn (batch 2) took another ~130 ms off the median and ~230 ms off p95.
2. **Call start in the browser (29 Nov).** Pre-rendered greeting clips per voice, the greeting played by the browser while the room connects, and setup in parallel. This changes how soon the first sound comes, not per-turn TTFA.
3. **Fewer database round trips (24 Nov to 2 Dec).** One authorization per request, a warm pool, no stored-prompt read after a hidden memory, no usage-limit statement on turn start, joined reads, and finally the database next to the API. Each statement cost about 80 ms through the old pooler.
4. **Memory turns off the critical path (1 Dec).** An automatic save used to take 3.7–10.5 s inline: about 74 sequential database round trips plus an embedding. Now it finishes after the reply with a fixed spoken line.
5. **Network placement.** Deepgram's EU host and the database move put each hop in the same region as the worker and the API.

## What did not work or was dropped

- **Preemptive generation** (LiveKit's own early-reply feature): it was turned on by accident through the endpointing settings (fixed in #252) and is kept off by default (#267); its early replies were often incomplete (#269).
- **Shorter end-of-turn wait:** a maximum of 1.0 s improved p95 in one run (1 Dec 16:49: 1,346 / 2,272 ms). The same afternoon, the owner's own call was cut off mid-sentence three times at exactly 1.0 s (natural, hesitant pauses), so it went back to 1.2 s.
- **Prompt-cache work:** DeepSeek never caches the last 128–255 tokens of a request, and at our prompt sizes the cache hit rate showed no relation to first-chunk time. The owner decided to skip this work (26 Nov).
- **Sending only the first clause to TTS early:** measured and dropped.
- **Deepgram Flux for speech to text:** approved for a trial on 1 December, but not built. Speculative start closed the gap first.
- **A per-chat SQLite copy in the worker:** the owner's idea, replaced by speculative start, because a copy would make the worker a second authority over erasure, saves and limits.

## Where the time goes now

Median stage costs on 29 November (#363), before speculative start: end of turn 391 ms, model first chunk 481 ms, TTS first byte 212 ms, and our own `turn/start` (server-compiled context) 584 ms. Speculative start now overlaps most of `turn/start` with the model call, so end of turn and the model's first chunk are what remain on the critical path.

## The 7 December slowdown

Every turn stores its stage timings in `turn_metrics`, so the slowdown could be explained from data already on hand. The figures below are medians (linear interpolation).

| Stage (ms unless noted) | 2 Dec 13:58–14:19 | 7 Dec 08:19–08:44 |
|---|---|---|
| Model first chunk | 568 | 890 |
| DeepSeek response headers | 287 | 307 |
| First chunk after the headers | 270 | 579 |
| DeepSeek connect | 7 | 14 |
| `turn/start` | 239 | 229 |
| Prompt tokens (cache hit + miss) | 2,349 | 2,931 |
| Cache-miss tokens | 204 | 237 |

The same medians by day:

| Day (UTC) | Turns with a first chunk | Model first chunk | After the headers | Prompt tokens |
|---|---|---|---|---|
| 30 Nov | 112 | 633 | 360 | 1,593 |
| 1 Dec | 711 | 632 | 352 | 1,787 |
| 2 Dec | 243 | 563 | 261 | 2,303 |
| 3 Dec | 29 | 561 | 282 | 2,336 |
| 4 Dec | 73 | 562 | 243 | 2,798 |
| 6 Dec | 32 | 570 | 243 | 3,031 |
| 7 Dec | 92 | 915 | 591 | 2,965 |

- **Not the prompt.** The prompt grew by about 580 tokens (web search, tones, teach-me). But within each window, first-chunk time shows no relation to prompt size: the correlation is 0.02 and 0.01, which works out to about 0.01–0.02 ms per token, so roughly 10 ms for the whole growth. On 6 Dec the prompt was already about 3,000 tokens and the first chunk still took 570 ms.
- **Not the hour.** On 2 Dec at 08–09 UTC, the same hour as the 7 Dec run, the first chunk took 558–561 ms. On 7 Dec, both 08 and 10 UTC were slow (890 and 926 ms).
- **Not the network or our code.** Connect and response-header times barely moved (+7 and +20 ms). The voice worker code did not change after 4 Dec. The only API change between the last fast hour (6 Dec, 12 UTC, 539 ms) and 7 Dec was greeting timing, which does not touch the model request.
- **Where the time went.** The whole increase falls between DeepSeek's response headers and its first token, which went from 270 to 579 ms. That wait is DeepSeek's own queueing and prefill, so on 7 December the slowdown was on the provider's side.

A shorter prompt would not have helped: at about 0.02 ms per token, cutting 1,000 tokens saves about 20 ms. Whether the slowdown lasts is still open (#471). The daily latency watch (`LATENCY_WATCH_ENABLED`) now catches this kind of change the next morning. On 8 Dec it would have logged `model_first_chunk_ms` at 915 ms, against a 7-day baseline of at most 633 ms (no day in that window had a higher median), so at least 44% slower.

## Still open

- **Is DeepSeek still slow?** The 7 December first-chunk slowdown was on the provider's side. The next probe (#471) shows whether it lasts.
- **One window only.** The 2 December result comes from one network window. A repeat in a few windows would show whether it holds.
- **Tool turns are the tail.** Weather and recall turns need a second model call after the tool result, and the filler covers only part of that wait.
- **CranL free hosting** has no cold-start prevention, so the first call after an idle period is slower than these numbers.
