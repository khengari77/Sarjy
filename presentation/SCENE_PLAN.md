# Sarjy presentation: scene plan v3 (2026-12-07)

Goal: a 11-13 minute, self-explaining deck for the sarj.ai review, given before the live demo and the code walk-through. It blends two stories: **how Sarjy works** (design decisions and what each cost) and **what changed since the first presentation on 19 Nov**, above all latency (the chosen deep dive). Manim scenes, one MP4 per click-step, exported to ONE self-contained HTML file, plus a PDF handout (last frame of each step) and a silent MP4. Visual identity = Sarjy Living Cloud.

The reviewers' three asks after 19 Nov drive the structure: (1) fix the live deployment, (2) pick at least two latency improvements with the biggest effect, (3) go deeper in the deep dive and show familiarity with the code.

v2 (30 Nov, commit 2243a388) is superseded. Scenes no longer in the flow keep their code with `NUM = None`.

## 1. Rules (what "rigor" means here)

1. **Every number on screen has a source**: a `src` field in `deck/data/*.json` or a `# src:` comment on the scene line (dataset file, PR or issue). `check_facts.py` fails if a number has none. Same policy as Bayan's `check_numbers.py`.
2. **Evidence levels stay visible.** A = measured before/after in production, B = measured baseline + expected saving, C = counted reduction only (statements, bytes). Colour and a letter on every before/after mark. No "we saved X ms" for a B or C item.
3. **Goals are aspirations, not requirements.** The owner set p50 1.5 s / p95 2.5 s as a personal target. The deck draws them as a dotted "aim" line, never as pass/fail. The latest numbers are stated plainly with their window and sample size (notes). We do NOT claim parity with a specific named app: we have not measured any competitor.
3b. **Third-party numbers are labelled.** Every published figure carries "published, not re-measured" and a source; they are re-checked against the source before the deck is rendered.
4. **Do not present** (from the PR audit): per-PR ms as measured savings unless level A; #356 + #361 savings added together; the stacked stage chart total (it double-counts /command and model first chunk); the 3164 -> 1986 drop as the result of the 29 Nov sprint (it happened 24-25 Nov).
5. **Two clocks, always labelled.** Every chart uses the server clock (`turn_metrics.ttfa_ms`). Client-probe numbers (they add the probe's own network path) appear only in notes, labelled.
6. **Text floor 14 pt at 1080p, max ~12 words per caption.** Meaning travels in motion and shape; words only name things.
7. **Clarity rules (the previous presentation lost points on clarity; the deep dives are backend, so the app working is not enough).**
   - Act II exists to explain the machine before anything is measured. No scene after it uses a word that scene 3 or 4 did not define.
   - Every scene opens with a **plain-language title card** (one line: "what you are looking at") for 2 seconds, and closes with a **so-what line** (one sentence) that stays on screen.
   - A **minimap** of the system sits in a corner of every scene after scene 4 with the part under discussion lit.
   - **One idea per scene**; one colour per hop (the five hop colours of scene 3 never change meaning).
   - The first mention of any abbreviation (TTFA, VAD, STT, TTS, p50, p95) is spelled out on screen; "p50" is always shown as "typical (median)" and "p95" as "slow 1 in 20".
   - A **recap strip** at scenes 6 and 13 lists what was claimed so far in five icons.
   - The speaker notes carry the one-sentence takeaway of each step so a nervous presenter can read it.

8. **Rounding and counts (owner, 29 Nov).** Every number on screen is rounded: seconds to one decimal (1.8 s, 3.4 s), milliseconds to the nearest 10 (390 ms), percentages whole (44%). Never show two decimals, confidence-interval digits or raw sample sizes beyond "about 120 turns". **Do not show the number of pull requests** anywhere (no "110", no per-theme counts); themes are sized by share without a count. Issue or PR numbers may appear only as small source tags.
9. **The baseline is the first production record** (24 Nov 06:00: 3.2 s typical / 5.2 s slow tail, before any latency work). The #264 baseline (2.2 s / 3.1 s, 56 turns) and the first probe (4.7 s / 6.6 s, client clock) are kept for questions only.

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


## 4. Presentation principles (v3)

- **Assertion-evidence** (Alley): the title is a full-sentence claim; the visual under it is the evidence. No bullet walls.
- **Mayer's multimedia principles**: coherence (no decoration), signalling (the accent colour marks the subject), segmenting (one idea per click), spatial contiguity (labels sit on the data, no legends), redundancy (the presenter speaks; the screen does not repeat the speech).
- **Round numbers on screen, exact numbers in the notes.** Round numbers are processed more fluently (Wadhwa and Zhang 2015); precise numbers read as more credible (Thomas, Simon and Kadiyali 2010). So the slide says "about 60% less" or "1.2 s", and the speaker notes and the source tag hold the exact value.
- **Peak-end**: the latency-over-time chart is the peak; the close ends calm, with the live link.
- **Recurring signposts**: act label, minimap, "N / 13" footer. One accent per scene, grey for context. Hero numbers used only twice (the % drop, the latest typical / slow tail).
- **Tufte**: direct labels on lines and bars, high data-ink ratio, annotations where a fix landed.

## 5. Run sheet (v3, 13 scenes, target 11-13 min)

| # | Act | Class (file) | Assertion title | Content |
|---|---|---|---|---|
| 1 | I · Sarjy | N01Meet (scenes_n01.py) | Sarjy is a voice assistant that remembers, and you stay in control | Three promises, then the current app in screenshots |
| 2 | II · How it works | S03OneMinute (scenes_s03.py) | One spoken turn crosses five services in about a second | Five hops + system map, each hop with the code path that owns it |
| 3 | II | N06JevCommands (scenes_n06.py) | A small model decides what you meant; code guards the limits | Jev decides commands, memory facts, Wordle moves and tone; exact phrases first; 0.85 floor |
| 4 | II | N05VoiceControls (scenes_n05.py) | The app's controls can also be run by voice | Command families with example phrases; confirmation graded by the cost of a mistake; phrase table/Jev -> typed Action -> API commits -> sarjy.command -> commandStore |
| 5 | II | N07Memory (scenes_n07.py) | Memory works in the background: act, show, undo | Off / ask / automatic, permanent vs temporary, the observer after the reply, Remembered toast with Undo |
| 6 | II | S14Ledger (scenes_s14.py) | Five design decisions, and what each one cost | Balance scale: phrase table first, DeepSeek only, English only, speculation not a worker copy, memory after the reply |
| 7 | III · What you asked | S02LastTime (scenes_s02.py) | After 19 November you asked for three things | The three asks become the agenda; each points to the scene that answers it |
| 8 | III | N10FixedAccess (scenes_n10.py) | Each live-site failure had a root cause, and each fix removes it | Root cause -> fix -> code path: accounts and session retry, the extra proxy hop removed, database in region with fewer statements |
| 9 | IV · Deep dive: latency | S09Waterfall (scenes_s09.py) | Most of the remaining wait is the model's first words | Median stages, 24 Nov real traffic in series (data/stages_1124.json) vs 7 Dec with turn/start alongside (speculation); grey = gap to the first-audio median |
| 10 | IV | V09Timeline (scenes_v09.py) | Typical wait went from 3.2 s to 1.5 s | Line chart 24 Nov -> 7 Dec on the server clock, aim lines, numbered fix markers, hero % |
| 11 | IV | V10TopFive (scenes_v10.py) | The five fixes that mattered most | Ranked cards: before -> after on the stage each targets, evidence letter, mechanism, code path |
| 12 | IV | N14TriedDropped (scenes_n14.py) | Five ideas did not make it, and each has a reason | Tombstones with the number that killed each idea |
| 13 | V · Since 23 Nov | S06Changes (scenes_s06.py) | Everything else that shipped, by theme | Themes sized by share (no PR counts), up to 7 Dec |
| 14 | Close | S15Close (scenes_s15.py) | Measured results, stated limits, and where I would go next | Latest numbers, honest limits, next experiments, clickable site card (same tab) |

## 6. Latency data rules (v3)

- **One clock on the chart:** `turn_metrics.ttfa_ms` (server). The 24-25 Nov points are production hourly buckets / summaries of the same metric; from 29 Nov they are the scripted 6 x 20 benchmark. The chart marks where the series switches from real traffic to the scripted benchmark.
- **Headline:** first production record (24 Nov 06:00, 3.2 s / 5.2 s, about 8 turns, before any latency work) -> latest benchmark. Chip on screen: "first production hour vs a scripted run of about 115 turns". With the 7 Dec run: typical -54%, slow tail -60% ("about 50% less waiting"). Notes carry the probe-clock 75% figure and the #264 baseline (2.2 s / 3.1 s) for questions.
- **The 30 Nov regression stays on the chart** (2.2 s / 4.8 s after #369 added a statement to every turn start), with its fix.
- **7 Dec is slower than 2 Dec and the deck says so** (1,469 / 2,080 ms vs 1,190 / 1,817 ms). Same stage query on both runs (`data/stages_v3.json`): only the model's first chunk moved (564 -> 887 ms p50). Cause not isolated (longer prompt since web search / tones / lessons, or DeepSeek's hour); no claim either way.
- **Top five** (ranked by measured effect on the stage each targets; never added together):
  1. Speculative start + exact context (#393-#398, #423-#427): typical 1.64 -> 1.35 s, then 1.32 -> 1.19 s; prediction exact on 220/220 turns (shadow run). A.
  2. Shorter end-of-turn wait (#354, silence 0.55 -> 0.30 s): stage 580 -> 390 ms on every turn. A.
  3. Network placement (#392 Deepgram EU host, database moved to the Netherlands): slow tail 3.3 -> 2.9 s, then 2.4 -> 2.1 s. A.
  4. Leaner turn start (#233-#261, #357): database statements per turn start 12 -> 3, the model no longer waits for the budget (250 ms -> about 0); turn/start stage 800 -> 580 ms. B/C, labelled.
  5. Memory saves after the reply (#387-#390): an inline save took 3.7-10.5 s; slow tail 3.5 -> 3.3 s. A (tail).
- Data: `deck/build_data.py` reads `docs/data/latency-history.json` (+ 29/30 Nov points from `docs/latency-progress.md`) and writes `deck/data/latency_v3.json` (timeline points, headline, top five). `check_facts.py` fails on an on-screen number without a source.

## 7. Outputs

- `out/Sarjy_Presenting.html` (player; the site link opens in the same tab), `out/Sarjy_Presenter_Script.md` (notes + per-scene timing), `out/Sarjy_Handout.pdf` (one page per step), `out/Sarjy_Presentation.mp4` (silent). Copies in `~/Documents`.


## Audience rule (owner, 7 Dec)
Reviewers care about engineering, design, architecture and reasoning. No PR or commit numbers, deploy history, outages or run-to-run noise on screen or in notes; limits are stated as design trade-offs and next steps.
