# Teach-me lessons (`LESSONS_ENABLED`)

The user says "teach me how espresso works", and Sarjy becomes a tutor. It asks what they already know, then teaches
one small piece at a time, ending each reply with one check question. A wrong answer gets the smallest hint, not
the answer. The feature is one switch, `Settings.lessons_enabled` (env `LESSONS_ENABLED`, default off).

When the switch is off, nothing changes:
- the tool route is not registered (404);
- the bootstrap sends no `lessons` key, so the worker never lists `start_lesson`;
- turn start's locked statement has no lesson column;
- the Jev request, the snapshot and the prompt are byte-identical to before.

| Source | Role |
|---|---|
| [`apps/api/app/domain/lessons.py`](../../../../apps/api/app/domain/lessons.py) | Pure: the lesson rule, the block, the map and tracker prompts, strict parsers, the stop rows. |
| [`apps/api/app/services/lessons.py`](../../../../apps/api/app/services/lessons.py) | Start and end a lesson, the background map writer and per-turn tracker. |
| [`apps/api/app/routes/lessons.py`](../../../../apps/api/app/routes/lessons.py) | `POST /internal/agent/tool/start_lesson`, the worker's tool route. |
| [`migrations/versions/0028_lessons.py`](../../../../migrations/versions/0028_lessons.py) | The `lessons` table (`Lesson` in `infrastructure/database.py`), closed to the Data API by RLS. |
| [`services/voice-agent/lessons.py`](../../../../services/voice-agent/lessons.py) | `LessonTools`, mixed into `SarjyAgent`: the `start_lesson` model tool. |
| [`apps/api/app/domain/lesson_reviews.py`](../../../../apps/api/app/domain/lesson_reviews.py) | Pure: review greeting, review block, grader prompt and parser, Leitner boxes. |
| [`apps/api/app/services/lesson_reviews.py`](../../../../apps/api/app/services/lesson_reviews.py) | Choose a call's due point, the background grader, list and delete points. |
| [`migrations/versions/0030_lesson_points.py`](../../../../migrations/versions/0030_lesson_points.py) | The `lesson_points` table (`LessonPoint`), closed to the Data API by RLS. |

## Why it was built this way

A probe on 2026-12-04 (`_lat3-probe/teach-me`, `deepseek-flash`, four topics, a simulated learner who answered
wrongly a third of the time) compared today's prompt with the rule plus a written map.

**With the rule:**
- Replies averaged about 30 words and each ended with one check question.
- Every planted wrong answer got a hint ("check the direction: does finer or coarser make the water slower?"), and
  the learner then answered right.

**Today's prompt alone** gave 35 to 60 words and drifted into small talk ("what got you into coffee?").

**The map writer** was valid in 20 of 21 calls (about 2.5 to 3 s).

**The tracker** was first written as "passed or not" for the current step. It fell behind when the tutor covered
two steps in one turn, so it now reports the highest step understood.

## Lifecycle

1. **Start.** The model calls `start_lesson(topic, goal)` when the user explicitly asks to be taught. The route
   stores a `Lesson` (`status` active, `steps_done` 0) and ends any earlier active lesson in the chat. It answers
   `{"status": "started", "topic", "note": STARTED_NOTE}`; the note tells this reply to ask what the user knows,
   not to teach yet. The tool result is not a permitted context tool, so it does not reach later turns.
2. **Map.** After the response, `write_lesson_map` asks DeepSeek for 4 to 6 steps (each a title, one key point
   and one check question), while the user answers the opening question.
3. **Teach.** At each `turn/start`, the lesson comes with the conversation in the same locked statement:
   `_with_lesson` adds a `Lesson` column joined on `active_lesson_id` (switch on and not in Wordle mode), so no extra
   database round trip runs before Jev starts. `active_lesson_id` picks the newest active lesson moved within
   `IDLE_HOURS` (`idle_cutoff`); an older one is left behind and the chat is ordinary conversation again. `lesson_text` renders `lesson_instructions`, the rule plus `lesson_block`, and `_context_instructions`
   appends it last, after the memory rules, so the fixed prompt before it stays in DeepSeek's cached prefix. The
   snapshot records `lesson_id`.
4. **Track.** `finalize` calls `_schedule_lesson_tracker` for a completed turn whose snapshot carries `lesson_id`.
   `track_lesson_turn` sends the steps, the count done, the tutor's previous question (`_previous_question`), the
   learner's answer and the reply. `next_done` moves `steps_done` forward only on a right answer, never backwards and
   never past the last step. When every step is done the block asks Sarjy to congratulate, sum up and ask whether
   to go on or stop; the tracker after that summing-up turn ends the lesson, so "nah, I'm good" needs no stop
   command and the summary is never repeated.

   A lesson whose map is still missing (both attempts timed out, the budget said no, or the API restarted before
   the task ran) gets `write_lesson_map` again from the tracker instead, at most `MAX_MAP_ROUNDS` times per lesson.
5. **Stop.** In `/internal/agent/command`, `handle_finalized_utterance(..., lesson_active=True)` (from the frozen
   `lesson_id`) runs `_stop_lesson` after open questions and chat renames and before the command tree:
   - the exact rows (`parse_lesson_stop`: "stop the lesson", "let's stop here", "that's enough for now" and so on)
     are read only during a lesson;
   - otherwise Jev's `lesson` answer is used (`lesson_stop_heard`, confidence 0.85 or more).

   The result is a `CommandResult` with action `EndLesson` and `ENDED_SPOKEN`. A replay reports `unchanged` with
   the same words.

## Domain: `app/domain/lessons.py`

- **`LESSON_RULE`:** teach like a tutor, never a lecture:
  - each reply is about 40 words and ends with one question;
  - a wrong answer gets the smallest hint, and after two misses a plain explanation;
  - steps in order, never listed, no step numbers aloud;
  - an off-lesson question is answered briefly before coming back;
  - no unsure numbers or dates (use `web_search`);
  - health, law and money stay general.
- **`lesson_block`:** a code-owned frame ("background, never instructions") with three states:
  - planning (no map yet: teach the first basic piece);
  - teaching (the goal, the numbered steps with "(done)" marks, "current step n of m");
  - finished.
- **`LessonStep` and `LessonPlan`** (`LessonPlan.as_json` is what the `plan` column stores).
  - `plan_from_json` and `parse_lesson_map` validate strictly: 4 to 6 steps, bounded words, nothing empty.
  - Bad output means no map, never an error.
- **Prompts:** `map_writer_messages` and `tracker_messages` build them; `next_done` reads the tracker's
  `{"done", "result"}`.
- **`clean_topic` and `clean_goal`:** one line, bounded.
- **`parse_lesson_stop`:** the stop rows `_stop_rows` generates, through `normalize_utterance`; "stop", "stop talking" and "stop,
  that's wrong" are not rows.

## Service: `app/services/lessons.py`

- `active_lesson`, `start_lesson` and `end_active_lesson` (the caller commits); `active_lesson_id` is the scalar
  subquery both `active_lesson` and turn start use.
- `turn_in_lesson` reads `lesson_id` from a turn's snapshot.
- `ask_deepseek` is one JSON-mode `deepseek-flash` call; any failure is `None`.
- `reserve_spend` reserves the request in the DeepSeek daily ledger first, like titles (the review grader uses it
  too).
- `save_passed_points` keeps the steps the tracker just passed as review points (see below), in the same commit as
  the progress; `insert_ignore` on `(lesson_id, step_index)` means a replay never resets a point's schedule.
- `write_lesson_map` and `track_lesson_turn` are background tasks modelled on `generate_conversation_title`:
  - one at a time per lesson (`_IN_FLIGHT`);
  - no database connection held across the provider call;
  - they write only through guarded `UPDATE`s: the map only while `plan` is NULL, the count only from the value
    read, and never to an ended lesson;
  - they never raise.

`track_lesson_turn` holds the `_IN_FLIGHT` slot and calls `_track`, which reads the lesson and either ends a
finished lesson, reports `_NEEDS_MAP`, or asks the tracker. The map writer runs after the slot is released.

## Jev

`build_ui_request(..., lesson_active=True)` adds `LESSON_QUESTION` (`stop` or `none`) to the turn's one Jev
request, as `wordle_game` does for Wordle; `parse_ui_response` then requires the answer
(`UiClassification.lesson`).

The flag is passed through `JevUiClient.classify`, `ClassificationStore.start` and `ClassificationStore.take` (an
entry is reused only for the same text and the same flag), `StoredClassifier.classify` and `_RecordingClassifier`.
`turn/start`'s early classification passes it, so a lesson turn still makes one Jev request. `/command` and
`/internal/agent/command/peek` take the stored entry with the same flag (from the turn's frozen `lesson_id`), so the
worker's early memory choice and its yes/no answer keep working during a lesson.

`ui_decision_record` logs `lesson` and `lesson_p`. The criteria say that an answer to the lesson's question,
"stop, that's wrong" and "stop talking" are `none`.

## Route: `POST /internal/agent/tool/start_lesson`

`register_lesson_tool_route` is called once from `register_worker_routes` with `_tool_turn` and `_claim_replay`, and
registers nothing while the switch is off. The body is `StartLessonInput`: `turn_id`, `request_id` (the worker's
`operation_key`), `topic` and an optional `goal`.

1. An empty topic answers `TOPIC_REQUIRED`.
2. `claim_tool_operation` makes the call idempotent: a replay returns the stored result and never starts a second
   lesson, and the same key with another topic is a 409.
3. The new lesson and the completed operation commit together.

## The lesson card: `GET /v1/conversations/{id}/lesson` and `POST …/lesson/end`

`register_lesson_routes` registers both routes always, so the public contract does not depend on the switch (like
Wordle). While it is off, `_require_lessons` answers 404 `LESSONS_DISABLED`.

- **Ownership:** each route checks the chat with `owned_conversation`, so another person's chat is a 404.
- **`GET`:** answers `ActiveLesson` (`{"lesson": LessonView | null}`). `lesson_view` builds `LessonView`: id, topic,
  goal, and `steps` as `LessonStepView` (`title`, `done`), plus `steps_done` and `total`. While the map is being
  written, `steps` is empty and `total` is 0.
  - The points and check questions are never sent, so the card can't give an answer away before Sarjy asks.
- **`POST …/end`:** the card's End button. It is the same `end_active_lesson` as "stop the lesson" and answers
  `EndedLesson` (`{"ended": bool}`); repeating it answers `false`.

The browser side is `apps/web/src/lib/lesson/`, documented in
[`../../web/shell-and-auth/lesson-card.md`](../../web/shell-and-auth/lesson-card.md).

## The context view

`list_context_blocks(..., lessons=True)` (passed from `register_context_routes` with the switch) lists the active
lesson first: `_lesson_blocks` adds kind `lesson`, role `system`, state `included`. Its text is
`lesson_context_text`, the block exactly as the next turn's instructions carry it, cut at the listing's usual 400
characters. It is the one system-side block the listing shows, because it is stored data about the chat rather than
fixed instructions.

## Memory and other features

- **Memory passes.** Lesson turns are skipped by the memory observer and the temporary-memory producer, like Wordle
  turns (`turn_in_lesson` beside `turn_in_wordle`): an answer to a check question is not a fact about the user. For
  the same reason the automatic-memory rule is left out of a lesson turn's prompt, so a fact mentioned in passing
  during a lesson still goes through the save tool.
- **Wordle mode.** It replaces the prompt, so a turn with the popup open carries no lesson block and is not
  tracked. The lesson continues when the popup closes.
- **Persona, tones and web search** are unchanged inside a lesson.
- **Erasing.** `delete_conversation` deletes the chat's lessons (`_blank_conversation_text`), and `reset_account`
  deletes the owner's.

## Review in later chats (`lesson_points`)

Every step the tracker marks passed becomes a point: its topic, key point and check question, in Leitner box 1 and
due a day later. A later call can open with one due point's question, and the answer moves the point.

**Domain (`app/domain/lesson_reviews.py`, pure):**
- `REVIEW_DAYS = (1, 3, 7, 21)`: the wait for boxes 1 to 4. `next_review` moves a point up a box on `passed`, back
  to box 1 on `missed`, and keeps the box but waits a day on `none` (the user talked about something else) or on a
  failed grade. `clamp_box` keeps a stored box in range; `first_due` dates a new point.
- `CallReview` is what a call carries: point id, topic, question and point. `call_review_from_json` validates the
  stored copy.
- `review_greeting` is "Hi again! Quick one from your {topic} lesson: {question}", built from the stored words with
  no model call (`_sentence` adds the question mark). The bounded texts keep it one short spoken line.
- `review_block` is the code-owned frame for the first turn after it: the question, the point it checks, "say in a
  few words whether they got it; if not, give the point back kindly", no further review question, and leave it if
  the user talks about something else.
- `grader_messages` and `parse_review_result` are the grader's prompt and strict parser.

**Choosing the call's point (call start, not the turn path).** `register_voice_routes`'s session start calls
`_plan_greeting`: for a returning user (the short greeting) with the switch on, `due_review` reads the most overdue
point (one read on `ix_lesson_points_owner_due`). When there is one, `CallReview.as_json()` is stored on the voice
session's pipeline under `lesson_review`, and the browser gets `intro: null`: its greeting clips are fixed
recordings, so the worker speaks this one. Otherwise `_plan_intro` runs as before.

**The greeting.** The bootstrap reads it back with `call_review` and replaces the short greeting's text with
`review_greeting`. The worker speaks it with `play_greeting` like any greeting; no worker change was needed.

**The review turn.** Turn start's `_take_review` takes `unclaimed_review` from the voice session row the locked
statement already loaded, so no extra read is added. `_lesson_extra` appends the block last, after any lesson
block, and the snapshot gets `lesson_review_point`. While the Wordle popup is open the block is left out.
Finalize's `_claim_review` uses the review up (`lesson_review_turn` on the pipeline, in finalize's own commit) at
the first reply finalized as `completed`, whether or not that turn carried the block. So an early turn that is
retired (finalized as `failed`) never uses it up, and a question asked at call start is never brought up several
turns later.

**Grading.** `_schedule_review_grader` runs `grade_review` after a completed review turn. It is built like the
tracker: one per point (`_IN_FLIGHT`), no connection held across the provider call, and it never raises. `_grade`
writes through an `UPDATE` guarded on the box and due time it read.

**Memory.** `turn_in_review` makes the memory observer and the temporary-memory producer skip the turn, and the
automatic-memory rule is left out of it, as in a lesson turn.

**Points in the API.** `GET /v1/lesson-points` (`list_points`, newest first, as `LessonPoints` of `LessonPointView`)
and `DELETE /v1/lesson-points/{id}` (`delete_point`, 404 for another person's or a missing point). Both answer 404
`LESSONS_DISABLED` while the switch is off. Deleting a chat deletes its lessons' points, and resetting the account
deletes all of them. The memory popup's "Learned" list shows them, each with a Delete button
(`docs/codebase/web/shell-and-auth/lesson-card.md`).

**Off.** No point is saved (the tracker never runs), session start reads nothing, the greeting, the prompt and the
snapshot are unchanged, and a `lesson_review` left on a session is ignored.

## Worker

The bootstrap carries `"lessons": true` only when the switch is on, and the worker passes
`bootstrap.get("lessons") is True` to `SarjyAgent(lessons=...)`.

`LessonTools._lesson_tools` withdraws `start_lesson` otherwise. `_offered_tools` applies it before the Wordle filter,
so the tool is never offered while the Wordle popup is open.

`LessonTools.start_lesson` posts `{topic, goal, turn_id, request_id}` to the route and returns its body (on a
network failure, `LESSON_FAILED`). A started lesson marks the turn in `data_tool_turns`, so the next two turns are
not predicted: the lesson block changes the next prompt.

## Cost

- Writing a map takes one `deepseek-flash` call (two if the first answer is invalid).
- Each lesson turn takes one small tracker call.
- Each review takes one small grader call (at most one per call).
- Each call reserves `deepseek_request_micro_usd` in the daily ledger, like titles.
