# Jev answer evaluation (live, 2026-12-02)

Can Jev's answer replace the exact yes/no word sets for the application's own questions ("End the call?",
"Hide that memory?", "Should I remember that?") without slowing the turn? Plan R2.

Run: `JEV_API_KEY=... PYTHONPATH=apps/api uv run python scripts/jev_answer_eval.py --latency 40 --out docs/data/jev-answer-eval.json`
Code: branch `agent/r2-command-answers`. Raw per-case results: [`docs/data/jev-answer-eval.json`](data/jev-answer-eval.json).
Fixture: `tests/fixtures/jev_answer_live_cases.json`, 63 labelled replies: 25 yes ("yeah sure", "uh yeah go ahead",
"correct"), 20 no ("nah", "no that's wrong", "hmm not now") and 18 other (unrelated questions, facts, requests).

"Before" is the exact words alone. "After" is what the command path does now: the exact words first, then Jev's
confident (0.85) answer from the one UI request, dropped when Jev also heard another request.

## Result

| | correct (of 63) | yes (of 25) | no (of 20) | other (of 18) | wrong action |
|---|---|---|---|---|---|
| Call question, before (`parse_call_confirmation`) | 24 | 3 | 3 | 18 | 0 |
| Call question, after | 62 | 25 | 19 | 18 | 0 |
| Memory question, before (`parse_exclusion_confirmation`) | 24 | 3 | 3 | 18 | 0 |
| Memory question, after | 61 | 24 | 19 | 18 | 0 |

- Errors: 0. No unrelated sentence was ever taken as an answer, and no yes was heard as no or the reverse.
- The misses fail safe (the question is dropped, nothing acts): "no, keep going" (Jev no at 0.83, under the
  threshold) and, for the memory question only, "yeah, end it" (Jev heard the end-call request, so it is not a plain
  answer to a memory question; it does confirm "End the call?").

## Latency

The answer is a ninth question on the request the turn already makes, so there is no extra round trip. Paired
requests over 40 replies, alternating which goes first:

| | p50 | p90 |
|---|---|---|
| With the answer question | 286 ms | 758 ms |
| Without it | 296 ms | 1,049 ms |

No growth (the difference is network noise). The UI-command set (`scripts/jev_ui_eval.py`, 114 cases) scored 108 with
and 108 without the question, so the extra question does not change the other answers.
