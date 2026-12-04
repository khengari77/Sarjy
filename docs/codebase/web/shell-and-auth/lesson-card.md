# The lesson card

`apps/web/src/lib/lesson/` shows the open chat's teach-me lesson beside the orb: the topic, "Step n of m", the step
titles with a tick on each one done, and an End button. The API owns the lesson; the card only reads it and can end
it. It shows the step titles and never a step's point or check question, so it can't give an answer away before Sarjy
asks.

## Where it sits

`routes/+page.svelte` mounts `LessonCard` in the stage, next to `WordleLauncher`. It passes the open chat's id and
`turnsKey(conversation.turns)`.

- **During a call** the page re-reads the turns every 2.5 s (`pageLifecycle`). The key changes when a turn is added
  or the last one changes status, for example when a reply completes, and the card then re-reads the lesson. The
  card needs no new worker event or data topic.
- **The tracker moves progress shortly after a reply is stored**, so a read that finds a lesson looks once more after
  `FOLLOW_UP_MS` (4 s).
- **Off-switch:** with `LESSONS_ENABLED` off the API answers 404 `LESSONS_DISABLED`. The card then stays hidden and
  stops asking for the rest of the page's life.

The card is not on the voice-turn path. It calls the API through `lib/api.ts`, so the proxy, the web-service secret
and the request gate apply as they do to every other call.

## Files

### `lessonApi.ts`

File: [`lessonApi.ts`](../../../../apps/web/src/lib/lesson/lessonApi.ts).

- **`LessonView`:** the contract type from `packages/contracts/api.d.ts`.
- **`Lesson` and `LessonStep`:** the card's own shape.
- **`normalizeActiveLesson(data)`:** reads `{lesson}` strictly.
  - `null` is no lesson.
  - It throws `API_RESPONSE_INVALID` on anything malformed: a missing field, an empty title, `total` not equal to the
    number of steps, or `steps_done` above `total`.
- **`progressLabel(lesson)`:** "Step 2 of 4", "Planning the steps…" while the map is written, or "All steps done".
- **`turnsKey(turns)`:** the refresh key, `length:lastId:lastStatus`.
- **`LESSONS_DISABLED`:** the error code that turns the card off.
- **`createLessonClient(send = request)`:** builds `LessonClient`.
  - `active(conversationId)` is `GET conversations/{id}/lesson`.
  - `end(conversationId)` is `POST conversations/{id}/lesson/end` and returns its `ended` flag.

### `lessonCard.svelte.ts`

File: [`lessonCard.svelte.ts`](../../../../apps/web/src/lib/lesson/lessonCard.svelte.ts).

`LessonCardState` holds `lesson`, `disabled`, `ending` and `error`.

- **`refresh(conversationId)`:**
  - clears the card when the chat changes;
  - numbers each read, so an answer for an earlier chat or an earlier read is dropped;
  - keeps what it showed when a read fails;
  - schedules one follow-up read when a lesson is shown.
- **`end()`:**
  - calls the end route and hides the card; a read still in flight can't bring the card back;
  - on failure, says to try again or to say "stop the lesson".
- **`dispose()`:** cancels the follow-up.
- **Scheduler:** the constructor takes the client and a scheduler, for tests. The default wraps `setTimeout`, because
  calling it as the object's own method throws "Illegal invocation" in browsers.

### `LessonCard.svelte` and `lesson.css`

Files: [`LessonCard.svelte`](../../../../apps/web/src/lib/lesson/LessonCard.svelte) and
[`lesson.css`](../../../../apps/web/src/lib/lesson/lesson.css).

- **Markup:** an `aside` labelled "Lesson", with the topic as a heading and a polite live progress line. The ordered
  step list marks done steps with ✓ and a hidden "(done)", and the current step in bold.
- **Desktop:** the card sits at the stage's top right and never covers the orb.
- **Phones (under 768 px):** it sits in the flow above the orb, without the step list. The End button is a full
  44 px target.

## Tests

- `lessonApi.test.ts`: the normalizer's accept and reject cases, the labels, `turnsKey`, and the client paths.
- `lessonCard.svelte.test.ts`:
  - the follow-up read;
  - a late answer for an earlier chat is dropped;
  - the switch-off stop;
  - a failed read keeps the card;
  - End hides the card even with a read in flight;
  - a failed End shows its message.
- `test/lesson-card.spec.ts` (Playwright):
  - the card for a chat with a lesson, clear of the orb;
  - the follow-up picks up the tracker's move;
  - End hides it;
  - no card for another chat;
  - with the switch off it is never shown and asked only once;
  - the compact phone layout.
