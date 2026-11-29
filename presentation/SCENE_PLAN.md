# Sarjy presentation: scene plan v1 (2026-11-29)

Goal: a 10-minute, self-explaining deck about **how Sarjy was designed**: the decisions, the motives, the sacrifices, the philosophy. Deep dive = latency (first-audio time) plus "talk to Sarjy's context". Built like the Bayan deck: Manim scenes, one MP4 per click-step, exported to ONE self-contained HTML file that opens in any browser. Visual identity = Sarjy Living Cloud (tokens below), not Bayan's paper-and-sun look.

Status: nothing rendered yet. This file is the contract; the owner marks what to cut or change before the heavy rendering.

## 1. Rules (what "rigor" means here)

1. **Every number on screen has a source** in `deck/facts.py` (dataset file, PR or issue). `check_facts.py` fails if a number has none. Same policy as Bayan's `check_numbers.py`.
2. **Evidence levels stay visible.** A = measured before/after in production, B = measured baseline + expected saving, C = counted reduction only (statements, bytes). Colour and a letter on every before/after mark. No "we saved X ms" for a B or C item.
3. **Goals are aspirations, not requirements.** The owner set p50 1.5 s / p95 2.5 s as a personal target, not a deliverable. The deck shows them as a dotted "aim" line, never as a pass/fail test. What we do say plainly: measured (6 calls x 20 turns, server clock, n = 118) p50 **1769 ms** (95% CI 1721-1824), p95 **3376** (2645-3687), and we have not reached the aim. The claim we make is relative: **close to, and for several stages at or below, published numbers for voice pipelines built the same way** (scene 9). We do NOT claim parity with a specific named app: we have not measured any competitor.
3b. **Third-party numbers are labelled.** Every published figure carries "published, not re-measured" and a source; they are re-checked against the source before the deck is rendered.
4. **Do not present** (from the PR audit): per-PR ms as measured savings unless level A; #356 + #361 savings added together; the stacked stage chart total (it double-counts /command and model first chunk); the 3164 -> 1986 drop as the result of the 29 Nov sprint (it happened 24-25 Nov).
5. **Two clocks, always labelled.** Server clock (worker-measured TTFA) p50 1769. Client-probe clock p50 2367 (adds the probe's own network path from outside Europe).
6. **Text floor 14 pt at 1080p, max ~12 words per caption.** Meaning travels in motion and shape; words only name things.

## 2. Visual identity (from `apps/web/src/lib/ui/tokens.css` and the Living Cloud kit)

| Token | Value | Use |
|---|---|---|
| bg-app (Cosmic Cloud) | `#080f29` | stage background |
| bg-sidebar / surface-elevated | `#101b3b` / `#19284b` | cards, panels |
| text-primary / muted | `#f3f6ff` / `#a6b6dc` | text |
| accent / accent-text | `#6f5cf2` / `#a596ff` | primary highlight, "after" |
| orb palette 1-6 | `#548fff #3b6fff #9a74f7 #baa7ff #57d7d2 #f67c9f` | cloud body |
| phase colours | idle `#4cc9b6`, listening `#4da8ff`, thinking `#b09af9`, speaking `#4add91`, memory `#e9b454`, error `#ff7d8b` | each pipeline stage takes the orb colour of the phase it belongs to |
| radii | control 12, panel 18, pill 999 | rounded cards, pill chips |
| font | Inter (Noto Sans Arabic fallback) | all text |

Design cues kept: soft translucent cloud with a circular silhouette and a cloudy centre; state shown as light and motion inside the body; pill chips; 18 px rounded panels; amber reserved for memory; one accent family. The orb itself is rendered procedurally (domain-warped noise, state palettes) so it breathes through every scene as the narrator: listening when the user speaks, thinking while time is spent, speaking when audio starts, amber when memory is touched, coral at failures.

## 3. Visual vocabulary borrowed (researched styles)

| Style | From | Used for |
|---|---|---|
| Transform-narrative, colour-coded objects | 3Blue1Brown | the before -> after morph of the sequence diagram |
| Network waterfall | Chrome DevTools | measured stage bars per turn |
| Quantile dot plot | Kay et al., uncertainty visualisation | 118 turns as falling dots, so people count turns instead of reading a density |
| Slopegraph | Tufte | before -> after per stage |
| Ridgeline | Joy Division cover, "joyplot" | latency per turn category |
| Small multiples + sparklines | Tufte | per-call drift |
| Flame/Gantt overlap | Gregg | stages that overlap, so they are not summed |
| Sequence diagram | UML | the request path (the owner's diagram) |
| Packets on a map | network visualisers | where the milliseconds physically are |
| Tombstones | post-mortem culture | what we tried and killed |
| Balance scales | decision records | sacrifices: what we gave up vs what we got |
| Paper receipt | POS terminal | the per-turn "why this answer" context receipt |
| Keynote minimalism | Apple | brief and close: one thing on screen |

## 4. Run sheet (target 10:30, 15 scenes, 42 steps; click mode and `--auto` timed mode)

| # | Scene | What moves | Steps | Time |
|---|---|---|---|---|
| 1 | The pause | orb listens, user waveform stops, a silence bar grows, odometer stops at 1.77 s | 2 | 0:30 |
| 2 | The brief | six deep-dive cards, "Latency" lifts, constraint chips drop in (free host, one LLM, daily money caps, 1,000 call minutes) | 2 | 0:30 |
| 3 | Four laws | orb splits into four petals; each runs a 5 s demo: fail closed, server owns state, act-show-undo, measure honestly | 4 | 0:50 |
| 4 | The terrain | real coastline map, Browser / LiveKit / Worker / API / DB / providers with distances; light-in-fibre floor vs measured gap | 3 | 0:45 |
| 5 | Anatomy of a turn: before | the sequence diagram draws itself with a running clock; waiting segments glow | 3 | 0:50 |
| 6 | Surgery | same diagram morphs: arrows struck, arrows slid into parallel, evidence-level marks A/B/C | 4 | 0:50 |
| 7 | The measured waterfall | DevTools-style bars for p50 by stage with CI whiskers; overlap shown, no sum | 3 | 0:45 |
| 8 | 118 turns | dots fall into bins; goal band; history slopegraph; "goal not met" | 3 | 0:50 |
| 9 | Against the field | two lanes: published stages vs Sarjy stages; number line of reference marks with Sarjy's dot and whisker | 2 | 0:40 |
| 10 | The tail | ridgeline by category; the slowest 10% are all tool turns | 2 | 0:40 |
| 11 | The graveyard | tombstones with the number that killed each idea | 2 | 0:40 |
| 12 | What is in Sarjy's mind | context compiler: blocks stack into the prompt, chip strip, receipt prints; act -> show -> undo | 3 | 0:50 |
| 13 | Memory is a graph | permanent / temporary scope, cascade on hide, delete scrubs every copy | 2 | 0:40 |
| 14 | The ledger | balance scales: each sacrifice vs what it bought | 3 | 0:45 |
| 15 | Growth, next, close | server-side context vs scale (60 connections, 4 KB snapshots), next experiments, orb returns | 3 | 0:50 |

## 5. Scenes in detail

### 1. The pause (0:30)
- Dark stage, orb idle. A waveform (the user) speaks, then stops. At the last word a thin bar starts growing: *this* is what the user feels. The odometer counts and freezes at **1.77 s** (median first audio, server clock) while the orb goes listening -> thinking -> speaking (the first sound pulse).
- Step 2: title card "Sarjy: where the pause goes", small subtitle "a voice assistant you can see inside".
- Say: "People do not feel milliseconds. They feel this silence. This talk is about that gap, and about what Sarjy is willing to give up to shrink it."

### 2. The brief (0:30)
- Six cards (Latency, UI/UX, Guardrails, Multistep, Multiplayer, Something else) from the assignment. Latency lifts and glows; a second thread appears under it: "and talk to its context". 
- Constraint chips drop like weights: free hosting (one region), one LLM (DeepSeek), daily money caps, 1,000 call minutes a month, no silent fallbacks.
- Say: "We picked latency because it can be measured. Then we added the part users can see: what Sarjy knows, and a way to change it."

### 3. Four laws (0:50), the philosophy scene
Orb splits into four petals; each petal plays a 5-second demo.
1. **Fail closed.** A request reaches a gate; an Arabic call arrives at an English-only voice and is stopped with `TTS_LANGUAGE_UNSUPPORTED` instead of being read in the wrong voice. A ledger bar fills before text is sent for speech (reserve before spend).
2. **The server owns the truth.** The worker is a thin pipe; the context is compiled on the server and stamped with a hash. Many workers fan in to one trunk.
3. **Act, show, undo.** A fact gets saved; the toast appears with Undo; undo reverses it.
4. **Measure honestly.** A claim stamps "A / B / C" and a goal line stays on screen when it is missed.
- Say: "Four rules explain most of what you will see: nothing fails quietly, the server holds the truth, every change is visible and reversible, and every claim says how it was measured."

### 4. The terrain (0:45)
- Real coastline (Natural Earth 110 m). Dots: browser (user), LiveKit, worker (Frankfurt), API (Netherlands, behind an edge in Aachen), database (London, Supabase), Deepgram and DeepSeek. Arcs with kilometres; packets travel and leave a trail.
- Overlay: light in fibre (about 5 microseconds per km) gives a floor of a few milliseconds per hop. Measured: database round trip 28-67 ms through the pooler; every worker -> API call has about **247 ms** outside the handler. Label: "hypothesis: edge, not proven". The distance is not the cost; something between the dots is.
- Say: "Physics would allow single-digit milliseconds on these hops. We measure a quarter of a second per call. I will show where we looked, and what we do not know yet."
- Facts: pooler `select 1` p50 37.7 ms; edge resolves to Aachen; 247 (239-251) ms outside handler, p95 303.

### 5. Anatomy of a turn: before (0:50)
- The owner's sequence diagram (Browser, LiveKit, Worker, API, Providers) draws top to bottom with a running clock on the left margin. Waiting segments (lifeline bars) glow in the colour of the stage; the cumulative clock reaches about 2.2 s (production baseline, #264: p50 2220, p95 3110).
- Annotated serial waits: VAD silence 0.55 s, turn/start with 12 statements, budget reservation awaited before the model, command classifier before the model.
- Say: "Each arrow waited for the one before it. Nothing was wrong; everything was polite."

### 6. Surgery (0:50)
- The same diagram morphs (3b1b-style): arrows struck through with the PR number and the evidence letter; arrows sliding sideways into parallel; lifeline bars shrink. Four edits with their numbers:
  - **A:** VAD min silence 0.55 -> 0.30 s: end-of-turn p50 577 -> 392 ms (292 turns before, n = 60 after, 391 at n = 118).
  - **B:** model call stops waiting for the budget reservation: before p50 253 / p95 497 ms, stage now about 0 (#357).
  - **C/B:** turn/start statements 12 -> 9 -> 8 -> 6 -> 3, worker-observed 803 -> 584 ms (definitions differ, flagged).
  - **A (thin):** call start, click to agent in the room 4.0 s (n = 2) -> 2.03 s (n = 20) (#358, #359).
- Final frame is the owner's diagram exactly (current flow) with the clock stopped.
- Say: "We did not make anything faster. We stopped waiting for things that were not needed yet."

### 7. The measured waterfall (0:45)
- DevTools-style horizontal bars for one median turn: end-of-turn wait 391, STT 260, turn/start 584 (handler 328, of which DB 242; outside handler 247), model first chunk 481, TTS first byte 212, whole = 1769. CI whiskers on each. Overlaps drawn as overlaps, with the caption "stages overlap, so they do not add up to the total".
- Step 3: highlight the two biggest unknowns: the 247 ms and the 481 ms first chunk. Dashed ghost = the next experiments (trace marks on the worker transport, count BEGIN/COMMIT).
- Say: "This is the whole turn at the median. Three blocks are mostly ours to fix: the wait for the end of speech, the database work, and the gap around each call."

### 8. 118 turns (0:50)
- Quantile dot plot: each of the 118 turns is a dot that drops into 250 ms bins; the goal band (1.5 s median, 2.5 s p95) drops over it. Counters: <=2 s **75%**, <=2.5 s **88%**, <=3 s 91%, <=4 s 99%, <=1.5 s 14%.
- Dotted "aim" lines at 1.5 s (median) and 2.5 s (tail); no red, no "fail". Caption: "aim: p50 1.5 s, p95 2.5 s; measured p50 1.77 s, p95 3.38 s".
- Step 3: slopegraph of the history: 24 Nov first record 3164 / 5247 -> #264 baseline 2220 / 3110 -> 25 Nov 1986 / 2935 -> 29 Nov scripted 1769 / 3376 (compare medians only: the scripted mix is heavier on tool turns and the early rows are hourly buckets).
- Say: "The median came down by more than a second since the first record. The tail did not. We are not at our aim yet; the next scenes show where we stand against others, and why."

### 9. Against the field (0:40)
Claim: **close to, and stage by stage at or below, published numbers for cascaded voice pipelines** (speech-to-text -> LLM -> text-to-speech). Not a claim about any named product.
- Step 1, stage by stage: two stacked lanes, "published playbook" above, Sarjy below, same colours as the orb phases. End-of-turn wait **391 vs 554** ms, LLM first token / first chunk **481 vs 566**, speech first byte **212 vs 243**. Sarjy's stages are each at or below. The extra block is Sarjy's own: **turn/start 584 ms**, the server-compiled context. That is the price of the design, drawn as a hatched bar labelled "context compiled on the server".
- Step 2, whole turn on a number line: published reference marks (about 1.1 s mouth-to-ear budget for a tuned stack; about 1.4 s p50 / 3.4 s p95 in a published LiveKit-based playbook; "1.5-3 s typical in production" from vendors) with Sarjy's p50 1.77 s and p95 3.38 s as a dot with its confidence whisker. Separate shelf, labelled "different architecture": speech-to-speech models at about 0.3 s, which skip text entirely.
- Sources to re-check before rendering (collected 29 Nov by a research pass, NOT re-measured by us): the LiveKit/Hugging Face voice-agent playbook (EOU 554, LLM TTFT 566, TTS 243, ~1.4 s p50 / 3.4 s p95), the Twilio latency budget (350 STT / 375 LLM / 100 TTS), vendor statements (about 1 s well built, 1.5-3 s typical production), OpenAI Realtime / Gemini Live end-of-speech defaults (500 ms / ~800 ms) for the end-of-turn context.
- Clock caveat on slide: published numbers use each author's own clock; Sarjy's p50 1.77 s is the worker (server) clock, the client clock is 2.37 s from a probe outside Europe.
- Say: "Built the way everyone builds these, a pipeline lands between one and three seconds. Our stages match the published ones. Our extra time is the context we compile on the server, and that is the feature."

### 10. The tail (0:40)
- Ridgeline: five categories (chat, ui_command, negative, memory, weather), p50 / p95: chat 1820 / 2460, ui_command 1643 / 1889, negative 1771 / 2119, memory 1822 / 3623, weather 1959 / 3687. The slowest 13 turns (at or above 2587 ms): 8 memory, 4 weather, 1 chat. Correlation of TTFA with model first chunk 0.67; with the edge gap 0.00.
- Step 2: slowest-10% vs rest bars: only model first chunk moves (737 vs 445).
- Say: "The slow turns are the ones where Sarjy has to think with a tool. That is the model, not the plumbing."

### 11. The graveyard (0:40)
- Tombstones that rise and sink: preemptive generation (no p50 gain, worse p95; 37 of 76 turns split into pairs in the accidental run), TTS pre-warm (reserve p50/p95 = 0 over 250 turns), prompt-cache work (hit rate does not move latency at our prompt size), "build the request once" (about 10 ms, reverted), classify-during-turn-start (p50 effect 0-4 ms, tail only), speech-budget prefill (closed, redone later).
- Say: "A third of the ideas died. Each one died with a number, which is why the rest can be trusted."

### 12. What is in Sarjy's mind (0:50)
- The context compiler as a machine: blocks (system rules, preferences, memories, last 20 turns) slide into a prompt; a hash stamps it; a strip of "in mind" chips lights up; a paper receipt prints "why this answer".
- Act -> show -> undo: "remember my sister is Amal" -> orb goes amber -> toast -> Undo reverses.
- Facts to verify before use: window 20 turns, snapshot about 4.2 KB average; mode off / ask / auto with auto default.
- Say: "The compiler is the strongest idea in the product because it can be shown. Whatever Sarjy answers from is on screen."

### 13. Memory is a graph (0:40)
- Two scopes (permanent, this chat only); derived facts connected by edges; hiding a derived memory hides its source; hiding the source asks first (no silent leak); delete follows the information both ways and scrubs every copy, including snapshots.
- Say: "Forgetting is a graph problem. A fact can leak through the thing it was derived from."

### 14. The ledger (0:45)
- Balance scales. Left pan sacrifice, right pan gain:
  - Arabic dormant, English first (Aura-2 has no Arabic) vs a voice that is never wrong-language.
  - Preemptive generation off vs a p95 that does not get worse and no unfinished-sentence memory proposals.
  - End-of-turn cap 1.2 s vs bounded worst case; 19% of turns hit it, but they were not slower for the client.
  - Free plan, one EU region vs zero hosting cost; the edge gap is the price.
  - One LLM (DeepSeek) vs a spend ceiling we can reason about.
  - Daily ledgers that fail closed vs surprise bills.
- Say: "None of these were free. Each one is a trade we made on purpose."

### 15. Growth, next, close (0:50)
- Server-side context vs growth: per-turn load scales with turns, not history (fixed 20-turn window, reads exclude the snapshot column); locks are per conversation. Real ceilings in order: call minutes, database connections (60 on Supabase, 19 in use now), snapshot storage (4,480 turns = 22 MB).
- Next experiments (cheapest first): worker trace marks, VAD 0.22, offline turn-detector test, database next to the API, lock redesign (70-115 ms), speculative start (<= 170 ms).
- Close: the orb returns to idle. One line: "It works or it doesn't. Here is how to check." + URL.
- Say: "The design scales where it is cheap to scale and breaks where we already know. The next ten experiments are written down."

## 6. Build plan

- `deck/` is its own `uv` project (Manim 0.21, manim-slides). `common.py` (palette, Inter, orb, chips, cards, source badge), `orb.py` (procedural cloud), `facts.py` + `check_facts.py`, `scenes_*.py` (2-3 scenes per file), `make_html.py` (player with scene index, progress bar, notes toggle, auto mode), `render_all.sh`.
- Frame 1920x1080, 30 fps. HTML player keeps Bayan's keys (Right / Space next, Left back, F fullscreen) plus: N notes, A auto timed mode, G scene grid.
- The data come from the benchmark datasets in the job scratch (`bench-data/*.json`, 118 turns); copy into `deck/data/` so the deck is reproducible.

## 7. Open decisions for the owner

1. **Speaker language.** Narration lines in English only? (assumed yes)
2. **Arabic.** One Arabic moment in scene 3 (the fail-closed gate with `TTS_LANGUAGE_UNSUPPORTED`) uses the product's own message. OK?
3. **Framing of the aims.** Aspiration lines, not a miss (your call, 29 Nov). The comparison in scene 9 is against published numbers only; say if you want a measured head-to-head with another voice app instead (costs call minutes).
4. **Public URL / QR in the close.** Hosted dev URL is behind a reviewer token; I will not print it on a slide unless you say so.
5. **Hours.** About 14 scenes x (write + render + review stills). I propose rendering in three waves (1-5, 6-10, 11-14) and reviewing stills after each.
