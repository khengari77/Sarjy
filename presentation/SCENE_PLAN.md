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
7. **Clarity rules (the previous presentation lost points on clarity; the deep dives are backend, so the app working is not enough).**
   - Act II exists to explain the machine before anything is measured. No scene after it uses a word that scene 3 or 4 did not define.
   - Every scene opens with a **plain-language title card** (one line: "what you are looking at") for 2 seconds, and closes with a **so-what line** (one sentence) that stays on screen.
   - A **minimap** of the system sits in a corner of every scene after scene 4 with the part under discussion lit.
   - **One idea per scene**; one colour per hop (the five hop colours of scene 3 never change meaning).
   - The first mention of any abbreviation (TTFA, VAD, STT, TTS, p50, p95) is spelled out on screen; "p50" is always shown as "typical (median)" and "p95" as "slow 1 in 20".
   - A **recap strip** at scenes 5, 11 and 15 lists what was claimed so far in five icons.
   - The speaker notes carry the one-sentence takeaway of each step so a nervous presenter can read it.

8. **Rounding and counts (owner, 29 Nov).** Every number on screen is rounded: seconds to one decimal (1.8 s, 3.4 s), milliseconds to the nearest 10 (390 ms), percentages whole (44%). Never show two decimals, confidence-interval digits or raw sample sizes beyond "about 120 turns". **Do not show the number of pull requests** anywhere (no "110", no per-theme counts); themes are sized by share without a count. Issue or PR numbers may appear only as small source tags.
9. **The baseline is the first production bucket** (3.2 s typical / 5.2 s slow tail, before any latency work). The 56-turn baseline in #264 is kept for questions only (see `deck/data/improvement.json`, `if_asked`).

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

## 4. Run sheet (target 10:15, 15 scenes in four acts, 44 steps; click mode and `--auto` timed mode)

Story arc: **I. Where we were** (last presentation and its problems) -> **II. How Sarjy works** (plain-language backend primer, the purpose of this talk) -> **III. What changed since 19 Nov** (110 PRs, the latency deep dive with before/after) -> **IV. The design** (context, memory, sacrifices, growth).

| # | Act | Scene | What moves | Steps | Time |
|---|---|---|---|---|---|
| 1 | I. Where we were | The pause | orb listens, silence bar grows, odometer stops at 1.77 s | 2 | 0:30 |
| 2 | I | Last time | problem cards crack, stamped with numbers; "a week of work since" | 3 | 0:40 |
| 3 | II. How Sarjy works | One question, one minute | one sentence travels five hops with the orb; glossary chips | 2 | 0:50 |
| 4 | II | The system map | responsibility map, minimap, constraints drop in | 3 | 0:50 |
| 5 | II | Four laws | orb splits into four petals, a demo in each | 4 | 0:50 |
| 6 | III. What changed | A week of changes, by theme | treemap of PRs by theme, then a calendar strip | 2 | 0:45 |
| 7 | III (latency) | Anatomy of a turn: before | sequence diagram draws itself with a running clock | 3 | 0:50 |
| 8 | III | Surgery | diagram morphs: arrows struck, slid into parallel, evidence marks | 4 | 0:50 |
| 9 | III | The measured waterfall | DevTools-style bars with CI whiskers | 3 | 0:45 |
| 10 | III | 118 turns | dots fall into bins; aim lines; history slopegraph; percent faster since 24 Nov | 4 | 0:55 |
| 11 | III | Against the field | published stages vs Sarjy stages; number line | 2 | 0:40 |
| 12 | III | The tail, and the graveyard | ridgeline by category; tombstones | 3 | 0:50 |
| 13 | IV. The design | What is in Sarjy's mind | compiler, receipt, act-show-undo, memory graph | 4 | 0:60 |
| 14 | IV | The ledger | balance scales of sacrifices | 3 | 0:45 |
| 15 | IV | Growth, next, close | scale limits, next experiments, orb returns | 3 | 0:45 |

## 5. Scenes in detail

### 1. The pause (0:30)
- Dark stage, orb idle. A waveform (the user) speaks, then stops. At the last word a thin bar starts growing: *this* is what the user feels. The odometer counts and freezes at **1.77 s** (median first audio, server clock) while the orb goes listening -> thinking -> speaking (the first sound pulse).
- Step 2: title card "Sarjy: where the pause goes", small subtitle "a voice assistant you can see inside".
- Say: "People do not feel milliseconds. They feel this silence. This talk is about that gap, and about what Sarjy is willing to give up to shrink it."

### 2. Last time (0:40), where the story starts
- Split screen: "The previous presentation" (left, dim) and a list of things that went wrong, each as a card that cracks and is stamped with a number or a quote. Cards (each must be sourced before render; the owner confirms the list):
  - **Latency:** first production bucket **3.2 s typical / 5.2 s slow tail** (24 Nov, before any latency work): the baseline of the whole deck.
  - **Silence at call start:** 10-20 s worker cold start with no sound (#328-#331).
  - **Too many questions:** asking permission for every remembered fact felt intrusive (reviewer feedback that led to act, show, undo).
  - **Unclear trust:** "You're pushing me to my dark mode" asked how commands avoid false triggers; the forget phrase was loose (#274, #275, #194).
  - **Hard to get in:** tokens and invitation links; replaced by accounts (#205, #211, #220).
  - **UI that lied:** errors that never cleared, toast over the call controls, no Enter to send (UX audit, #321).
- Then a single line: "A week of work since. This is the story of it." Theme tiles fly into scene 6's map.
- Say: "Last time latency hurt us, and so did a presentation that showed the app instead of explaining the machine. This time: the machine first."
- Owner check needed: the exact list of problems raised last time. The cards above come from the repository record, not from the review itself.

### 3. One question, one minute (0:50), the plain-language intro
- A single user sentence travels through Sarjy in five labelled hops with the orb as the passenger: **hear** (microphone to words), **remember** (the server builds what Sarjy knows), **think** (the model writes a reply), **speak** (words to voice), **learn** (note what mattered, off the critical path). Each hop is one icon, one verb, one sentence, and the same five colours return in every later scene.
- Step 2: the glossary appears once, as chips that stay in the corner afterwards: *turn* (one question and its answer), *first audio* (silence ends), *worker* (the voice process), *API* (the brain's bookkeeper), *context* (what Sarjy knows this turn).
- Say: "Five hops. Everything after this is about how long each hop takes, and who is in charge of what it knows."


### 4. The system map (0:50): who does what, and where
- Added purpose: this is the **responsibility map**. Each box gets one sentence on what it owns and what it must never do (browser: show, never decide; LiveKit: carry audio; worker: stream, stateless; API: own state and the rules; database: durable truth; providers: rented skills). A small version of this map stays in the corner of every later scene with the part under discussion lit (the "you are here" minimap).
- Constraint chips drop in here, as the rules of the game: free hosting in one EU region, one LLM (DeepSeek), daily money caps that fail closed, 1,000 call minutes a month.
- Real coastline (Natural Earth 110 m). Dots: browser (user), LiveKit, worker (Frankfurt), API (Netherlands, behind an edge in Aachen), database (London, Supabase), Deepgram and DeepSeek. Arcs with kilometres; packets travel and leave a trail.
- Overlay: light in fibre (about 5 microseconds per km) gives a floor of a few milliseconds per hop. Measured: database round trip 28-67 ms through the pooler; every worker -> API call has about **247 ms** outside the handler. Label: "hypothesis: edge, not proven". The distance is not the cost; something between the dots is.
- Say: "Physics would allow single-digit milliseconds on these hops. We measure a quarter of a second per call. I will show where we looked, and what we do not know yet."
- Facts: pooler `select 1` p50 37.7 ms; edge resolves to Aachen; 247 (239-251) ms outside handler, p95 303.

### 5. Four laws (0:50), the philosophy scene
Orb splits into four petals; each petal plays a 5-second demo.
1. **Fail closed.** A request reaches a gate; an Arabic call arrives at an English-only voice and is stopped with `TTS_LANGUAGE_UNSUPPORTED` instead of being read in the wrong voice. A ledger bar fills before text is sent for speech (reserve before spend).
2. **The server owns the truth.** The worker is a thin pipe; the context is compiled on the server and stamped with a hash. Many workers fan in to one trunk.
3. **Act, show, undo.** A fact gets saved; the toast appears with Undo; undo reverses it.
4. **Measure honestly.** A claim stamps "A / B / C" and a goal line stays on screen when it is missed.
- Say: "Four rules explain most of what you will see: nothing fails quietly, the server holds the truth, every change is visible and reversible, and every claim says how it was measured."

### 6. A week of changes, by theme (0:45)
- Treemap of the pull requests merged 23-29 Nov, sized by share (classified by title; NO counts shown): latency (largest, of which about a third are measurement tools), memory and context, cleanup and tests, accounts and access, interface, voice commands, reliability, providers, Wordle. Each tile opens to show two or three headline PRs and what they replaced.
- Step 2: the tiles become a calendar strip (23 -> 29 Nov) so the order is visible: measure first, fix second, then memory, then interface, then latency again.
- Say: "We did not guess. On the first day we built tools to measure, then spent the week removing the biggest waits, and put the rest of the time into the part users can see: what Sarjy remembers."
- Data: `deck/data/prs_since_1119.json`.

### 7. Anatomy of a turn: before
- The owner's sequence diagram (Browser, LiveKit, Worker, API, Providers) draws top to bottom with a running clock on the left margin. Waiting segments (lifeline bars) glow in the colour of the stage; the cumulative clock reaches about 2.2 s (production baseline, #264: p50 2220, p95 3110).
- Annotated serial waits: VAD silence 0.55 s, turn/start with 12 statements, budget reservation awaited before the model, command classifier before the model.
- Say: "Each arrow waited for the one before it. Nothing was wrong; everything was polite."

### 8. Surgery (0:50)
- The same diagram morphs (3b1b-style): arrows struck through with the PR number and the evidence letter; arrows sliding sideways into parallel; lifeline bars shrink. Four edits with their numbers:
  - **A:** VAD min silence 0.55 -> 0.30 s: end-of-turn p50 577 -> 392 ms (292 turns before, n = 60 after, 391 at n = 118).
  - **B:** model call stops waiting for the budget reservation: before p50 253 / p95 497 ms, stage now about 0 (#357).
  - **C/B:** turn/start statements 12 -> 9 -> 8 -> 6 -> 3, worker-observed 803 -> 584 ms (definitions differ, flagged).
  - **A (thin):** call start, click to agent in the room 4.0 s (n = 2) -> 2.03 s (n = 20) (#358, #359).
- Each edit carries its measured reduction from `deck/data/improvement.json`: end-of-turn wait **-32%** (577 -> 392 ms, A), turn start seen by the worker **-27%** (803 -> 584 ms, B, definitions differ), call start **-49%** (4.0 -> 2.03 s, A but thin: 2 calls before), model waiting on the ledger **-100%** (253 ms -> about 0, B). Do not add the stage percentages together.
- Final frame is the owner's diagram exactly (current flow) with the clock stopped.
- Say: "We did not make anything faster. We stopped waiting for things that were not needed yet."

### 9. The measured waterfall (0:45)
- DevTools-style horizontal bars for one median turn: end-of-turn wait 391, STT 260, turn/start 584 (handler 328, of which DB 242; outside handler 247), model first chunk 481, TTS first byte 212, whole = 1769. CI whiskers on each. Overlaps drawn as overlaps, with the caption "stages overlap, so they do not add up to the total".
- Step 3: highlight the two biggest unknowns: the 247 ms and the 481 ms first chunk. Dashed ghost = the next experiments (trace marks on the worker transport, count BEGIN/COMMIT).
- Say: "This is the whole turn at the median. Three blocks are mostly ours to fix: the wait for the end of speech, the database work, and the gap around each call."

### 10. 118 turns (0:50)
- Quantile dot plot: each of the 118 turns is a dot that drops into 250 ms bins; the goal band (1.5 s median, 2.5 s p95) drops over it. Counters: <=2 s **75%**, <=2.5 s **88%**, <=3 s 91%, <=4 s 99%, <=1.5 s 14%.
- Dotted "aim" lines at 1.5 s (median) and 2.5 s (tail); no red, no "fail". Caption: "aim: p50 1.5 s, p95 2.5 s; measured p50 1.77 s, p95 3.38 s".
- Step 3: slopegraph of the history: 24 Nov first bucket 3.2 / 5.2 s -> 24 Nov 2.2 / 3.1 s -> 25 Nov 2.0 / 2.9 s -> 29 Nov scripted 1.8 / 3.4 s (typical / slow tail, rounded) (compare medians only: the scripted mix is heavier on tool turns and the early rows are hourly buckets).
- **Step 4, "how much faster" (owner request, 29 Nov).** One large percentage from `deck/data/improvement.json` (`display` fields, never typed): typical wait to first sound **-44%** (3.2 s to 1.8 s), slow tail (1 in 20) **-36%** (5.2 s to 3.4 s), baseline = the first production bucket (24 Nov). Chip: "first bucket about 8 turns; now a scripted run of about 120 turns". Evidence level B (different samples). If asked: against the 2.2 s / 3.1 s baseline of #264 the typical wait is 20% lower but the slow tail is not lower (more tool turns in the scripted run).
- Say: "The median came down by more than a second since the first record. The tail did not. We are not at our aim yet; the next scenes show where we stand against others, and why."

### 11. Against the field (0:40)
Claim: **close to, and stage by stage at or below, published numbers for cascaded voice pipelines** (speech-to-text -> LLM -> text-to-speech). Not a claim about any named product.
- Step 1, stage by stage: two stacked lanes, "published playbook" above, Sarjy below, same colours as the orb phases. End-of-turn wait **391 vs 554** ms, LLM first token / first chunk **481 vs 566**, speech first byte **212 vs 243**. Sarjy's stages are each at or below. The extra block is Sarjy's own: **turn/start 584 ms**, the server-compiled context. That is the price of the design, drawn as a hatched bar labelled "context compiled on the server".
- Step 2, whole turn on a number line: published reference marks (about 1.1 s mouth-to-ear budget for a tuned stack; about 1.4 s p50 / 3.4 s p95 in a published LiveKit-based playbook; "1.5-3 s typical in production" from vendors) with Sarjy's p50 1.77 s and p95 3.38 s as a dot with its confidence whisker. Separate shelf, labelled "different architecture": speech-to-speech models at about 0.3 s, which skip text entirely.
- Sources to re-check before rendering (collected 29 Nov by a research pass, NOT re-measured by us): the LiveKit/Hugging Face voice-agent playbook (EOU 554, LLM TTFT 566, TTS 243, ~1.4 s p50 / 3.4 s p95), the Twilio latency budget (350 STT / 375 LLM / 100 TTS), vendor statements (about 1 s well built, 1.5-3 s typical production), OpenAI Realtime / Gemini Live end-of-speech defaults (500 ms / ~800 ms) for the end-of-turn context.
- Clock caveat on slide: published numbers use each author's own clock; Sarjy's p50 1.77 s is the worker (server) clock, the client clock is 2.37 s from a probe outside Europe.
- Say: "Built the way everyone builds these, a pipeline lands between one and three seconds. Our stages match the published ones. Our extra time is the context we compile on the server, and that is the feature."

### 12. The tail, and the graveyard (0:55)
#### The tail
- Ridgeline: five categories (chat, ui_command, negative, memory, weather), p50 / p95: chat 1820 / 2460, ui_command 1643 / 1889, negative 1771 / 2119, memory 1822 / 3623, weather 1959 / 3687. The slowest 13 turns (at or above 2587 ms): 8 memory, 4 weather, 1 chat. Correlation of TTFA with model first chunk 0.67; with the edge gap 0.00.
- Step 2: slowest-10% vs rest bars: only model first chunk moves (737 vs 445).
- Say: "The slow turns are the ones where Sarjy has to think with a tool. That is the model, not the plumbing."

#### The graveyard
- Tombstones that rise and sink: preemptive generation (no p50 gain, worse p95; 37 of 76 turns split into pairs in the accidental run), TTS pre-warm (reserve p50/p95 = 0 over 250 turns), prompt-cache work (hit rate does not move latency at our prompt size), "build the request once" (about 10 ms, reverted), classify-during-turn-start (p50 effect 0-4 ms, tail only), speech-budget prefill (closed, redone later).
- Say: "A third of the ideas died. Each one died with a number, which is why the rest can be trusted."

### 13. What is in Sarjy's mind, and how it forgets (0:60)
#### The context compiler
- The context compiler as a machine: blocks (system rules, preferences, memories, last 20 turns) slide into a prompt; a hash stamps it; a strip of "in mind" chips lights up; a paper receipt prints "why this answer".
- Act -> show -> undo: "remember my sister is Amal" -> orb goes amber -> toast -> Undo reverses.
- Facts to verify before use: window 20 turns, snapshot about 4.2 KB average; mode off / ask / auto with auto default.
- Say: "The compiler is the strongest idea in the product because it can be shown. Whatever Sarjy answers from is on screen."

#### Memory is a graph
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
- Recap tile before the close: **-44%** typical wait since the first 24 Nov bucket, with the same caveat chip.
- Close: the orb returns to idle. One line: "Measured results, stated limits. Try it yourself." + clickable URL card. Before it, an honest three-column ledger (what worked / what did not or cost us / what we do not know yet). Audience note from the owner: a reviewer in a job-interview process, so professional tone, strengths highlighted, weaknesses and failures stated plainly.
- Say: "The design scales where it is cheap to scale and breaks where we already know. The next ten experiments are written down."

## 6. Build plan

- `deck/` is its own `uv` project (Manim 0.21, manim-slides). `common.py` (palette, Inter, orb, chips, cards, source badge), `orb.py` (procedural cloud), `facts.py` + `check_facts.py`, `scenes_*.py` (2-3 scenes per file), `make_html.py` (player with scene index, progress bar, notes toggle, auto mode), `render_all.sh`.
- Frame 1920x1080, 30 fps. HTML player keeps Bayan's keys (Right / Space next, Left back, F fullscreen) plus: N notes, A auto timed mode, G scene grid.
- The data come from the benchmark datasets in the job scratch (`bench-data/*.json`, 118 turns); copy into `deck/data/` so the deck is reproducible.

## 7. Open decisions for the owner

1. **Speaker language.** Narration lines in English only? (assumed yes)
2. **Arabic.** One Arabic moment in scene 3 (the fail-closed gate with `TTS_LANGUAGE_UNSUPPORTED`) uses the product's own message. OK?
3. **Framing of the aims.** Aspiration lines, not a miss (your call, 29 Nov). The comparison in scene 9 is against published numbers only; say if you want a measured head-to-head with another voice app instead (costs call minutes).
4. **Public URL in the close.** Resolved: the owner asked for a clickable site card in scene 15 (the old reviewer-token gating is gone; accounts replaced it).
5. **Hours.** About 14 scenes x (write + render + review stills). I propose rendering in three waves (1-5, 6-10, 11-14) and reviewing stills after each.
6. **Scene 2 content.** I know the problems from the repository record (latency numbers, silent cold start, per-fact memory questions, command false-trigger concern, token entry, UI that lied), not from the review itself. Please correct or add the ones the reviewers actually raised; each card must be true or it comes out.
7. **Scene 6 counts.** PRs are grouped by title and shown by share only (no counts, by your direction). Say if you want a different grouping.

## Owner addition: clickable link in scene 15
Scene 15 ends on a card "Try it" showing the hosted web address (https://sarjy-web-dev-otbaod.cranl.net, from the repo README). The video cannot be clicked, so `make_html.py` places a transparent `<a target="_blank" rel="noopener">` over the card's rectangle on the last slide only (position from a `LINK_BOX` constant exported by scenes_s15.py, in frame units, converted to percent of the video box). It gets a visible hover/focus ring and keyboard access (Enter when focused; key `L` opens it).
