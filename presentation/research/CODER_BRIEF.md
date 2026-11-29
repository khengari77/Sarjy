# Brief for scene coders (read fully; DO NOT OVERTHINK AND DO NOT DRIFT)

You write ONE Manim scene file for the Sarjy presentation. Work only inside your worktree (your cwd). Touch ONLY the one file named in your task (`deck/scenes_sNN.py`). Do not edit common.py, orb.py, scenes_a.py, pyproject.toml or anything else. Do not run git commit/push.

## Read first (in this order)
1. `presentation/SCENE_PLAN.md`: section 1 (rules, esp. rule 7 clarity), section 2 (identity), your scene's section in 5, and the surrounding scenes so your scene fits.
2. `presentation/deck/common.py` (the kit: tokens, `T`, `chip`, `card`, `evidence_mark`, `source_badge`, `minimap`, `ticker`, `waveform`, `Deck`), `presentation/deck/orb.py` (the `Orb`), and `presentation/deck/scenes_a.py` (a finished example, scene 1).
3. The research notes named in your task under `presentation/research/` and data under `presentation/deck/data/`.

## Rules
- Class name `SNNName(Deck)` with `NUM`, `ACT`, `TITLE` (plain language: what you are looking at), `LIT` (minimap parts, tuple of names from NODES, or empty), and `build()`. Use `self.make_orb(size, state)`; the orb changes state with `orb.to("listening"|"thinking"|"speaking"|"memory"|"error"|"idle")`.
- Steps: call `self.begin_beat()` once near the start of `build()`; `self.step()` cuts a step that flows on by itself; `self.hold()` cuts a step where the presenter clicks. The scene ends with a natural end (no trailing hold). Total length should match the time in the run sheet of SCENE_PLAN.md (+/- 10%).
- Close with `self.sowhat("one sentence")` (stays on screen). Max about 12 words per caption. Text size >= 14. Use `T()` (Inter) only; never plain `Text`. No emoji. No Arabic text.
- Colours only from common.py tokens. The five hop colours HEAR, REMEMBER, THINK, SPEAK, LEARN keep their meaning in every scene.
- Numbers: every number on screen must exist in `deck/data/*.json` or `presentation/research/*.md`, with a comment `# src: file / field` beside it. Never invent a number, quote or date. If a needed number is missing, leave it out and say so in your final reply. Keep evidence levels (A/B/C) as in the PR audit; "published" figures are labelled "published, not re-measured".
- Performance: Manim CE 0.21 API only (Cairo). Do not rebuild `Text` every frame (use `ticker`). Keep each scene under about 2 minutes of render at preview quality. Avoid thousands of separate mobjects: use VGroups of at most a few hundred.
- Keep everything inside the frame: x within +-6.4, y within +-3.5 (the header uses the top 1.2 and the footer the bottom 0.8); the so-what line sits at y = -2.75.

## Check your work
```
cd presentation/deck
uvx ruff format -q scenes_sNN.py && uvx ruff check scenes_sNN.py     # must pass (add `# ruff: noqa: F403, F405` under the docstring like scenes_a.py)
DECK_PREVIEW=1 uv run manim render -ql --disable_caching scenes_sNN.py SNNName   # 960x540, 15 fps draft
```
Then extract 4-6 stills from the produced step videos: `slides/files/SNNName/*.mp4` (ignore `*_reversed*`), with `ffmpeg -y -ss <sec> -i <file> -frames:v 1 out/frames/sNN_<k>.png`. List the PNG paths in your final reply; the orchestrator will look at them. If an image tool is available to you, look at them yourself and fix overlaps, clipped text and anything outside the frame.
Your worktree has a symlink `deck/.venv` to a shared virtualenv; do not run `uv sync`.

## Final reply (max 12 lines)
File path, class name, number of steps and approximate duration, the stills' paths, any number you left out and why, and anything you are unsure about.

## Added rules (owner, 29 Nov) that override anything above
- **Round every number on screen:** seconds to one decimal (1.8 s, 3.4 s), milliseconds to the nearest 10, percentages whole. No two decimals, no confidence-interval digits (say "1.7-1.8 s" at most), no raw sample sizes beyond "about 120 turns".
- **Never show the number of pull requests** (no counts per theme either). PR/issue numbers only as small source tags.
- The improvement baseline is the first production bucket (`deck/data/improvement.json`, use the `display` fields).
