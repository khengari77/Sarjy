# Jev-classified UI commands (#168)

Paraphrased UI requests ("could you brighten this up", "talk a bit quicker") that miss the exact-phrase grammar are classified by Jev in one request, so the main model never has to claim it cannot change settings.

Order inside `handle_finalized_utterance`: memory handling, exact grammar, voice-name/gender grammar, then Jev, then the unsupported fallback. An exact match never calls Jev. Text over 160 characters or 25 words, and yes/no confirmations, never call Jev.

One `POST /v1/systemone` carries seven choice questions (`route`, `family`, `theme`, `captions`, `speed`, `voice`, `memory_op`), defined in `app/domain/ui_routing.py`. The pure evaluator acts only when the `family` and that family's detail answer are each at least 0.85 probable and agree, and `route` is not a confident (>= 0.85) `conversation`. Live evaluation showed `route` is weak for polite phrasings, so it only vetoes; `multiple_commands` still needs route >= 0.85:

- theme / captions / speed produce `SetTheme` / `SetCaptionsVisible` / `AdjustSpeakingSpeed` (+-0.1) and reuse the exact-command effect path.
- voice male/female reuses the gendered-voice path; `named`/`other` fall through.
- `multiple_commands` answers "I can only make one change at a time".
- tones (only while `PERSONA_ENABLED` is on): the same request offers a `tone` family and asks a `tone` question (the 12 kept wheel-of-emotions tones, `default`, `unsupported`, `none`). A confident tone produces `SetTone` through the same settings path as the exact rows; `default` goes back to Sarjy's own character; `unsupported` (angry, mean, sarcastic …) is refused honestly ("I can't take on that tone, but I can be peaceful, joyful, interested or serious."). Common phrasings ("be more serious", "calm mode", "stop joking", "back to normal") are exact rows generated from the wheel's words and never reach Jev; Jev hears the rest ("could you cheer up a bit?"). With tones off the request is exactly as before.
- lessons (only while `LESSONS_ENABLED` is on and a lesson is running in the chat): the same request asks a `lesson` question (`stop`, `none`). A confident `stop` ends the lesson (`EndLesson`) before the command tree; answers to the lesson's question, "stop, that's wrong" and "stop talking" are `none`. Outside a lesson the request is unchanged.
- random Wordle rounds (only while `WORDLE_RANDOM_ENABLED` is on): the `family` question gains `wordle_daily` for a request that names today's puzzle ("can we do the daily Wordle?"), which always opens the daily; `wordle` is any other request to play, which may give a random round once the daily is done. While the board is open the game question gains `another` ("give me another word"), and `reset` means the same word again. With the switch off the request is exactly as before.
- Everything else (chat, negation, low confidence, mismatch) falls through to the main model.

Failures never block a turn: a missing key, open circuit (3 failures, 5 minute bypass), budget denial, 1200 ms timeout (`UI_DEADLINE_SECONDS`, separate from the 750 ms routing deadline because seven questions are slower), HTTP error or malformed body all return no classification.

Configuration (names only; see `.env.example`): `JEV_API_KEY` (empty disables), `JEV_COMMANDS_ENABLED`, `JEV_DAILY_REQUESTS` (default 2000). Each request reserves 1 unit of the durable `jev` ledger (`requests`, Tripoli day) in the API process before sending.

`memory_op` (remember | forget | recall | restore | none) is acted on: `remember`, `forget` and `recall` can force the main model's matching memory tool (below).

Wording: the shared scope text and the per-option criteria count polite requests and ability questions ("can you / could you / would you ...", "bring back / go back to X") as commands, while statements, opinions, questions about a feature, negations, other people's behaviour and edits to the user's own text are not. Live check: `scripts/jev_ui_eval.py` over `tests/fixtures/jev_ui_live_cases.json` (manual, reads `JEV_API_KEY` from the environment, never run in CI).

## Forced memory tools (#166)

`memory_op` from the same single classification call (shared with the worker through `/internal/agent/command`, never a second Jev call) decides memory requests. The threshold is per operation: `remember` uses 0.85 (it may save without asking in auto mode), while `forget` and `recall` use 0.75 (forget only previews and recall is read-only); UI commands and the observer stay at 0.85. When the operation passes its threshold, the worker forces `propose_memory`, `propose_forget` or `recall` as the `tool_choice` of the FIRST model inference of that turn only; the continuation after the tool result is never forced. The first inference is forced, the application speaks the deterministic preview, and any prose the provider adds alongside a forced call is a known limitation (follow-up). `restore`, `none`, low confidence, a missing classification or any Jev failure force nothing: the model may still call the tool itself using the prompt, and all deterministic validation, signed proposals, one-shot consent and decision-turn guards are unchanged. There is no regex forget path any more; a forget request reaches Jev or the model's own tool call.

When a classifier is configured, the regex capture at turn start interprets only the exact "remember that <clause>" (or "don't forget that <clause>") shape. "Remember to ...", "Remember when ...", "Remember me" and every other free-form request produce no regex proposal. With no classifier (key missing, flag off) the same remember regex floor is kept, and no forget wording is parsed by regex. Live check: `scripts/jev_memory_eval.py` over `tests/fixtures/jev_memory_live_cases.json`.
