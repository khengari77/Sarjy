# The lesson card

`apps/web/src/lib/lesson/` shows the open chat's teach-me lesson on the stage: the topic, "Step n of m", the step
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
- **`besideOrb(stageWidth)` and `BESIDE_ORB_MIN_STAGE_PX`:** the layout rule (below).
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
- **Layout:** it is chosen from the stage's width, never the viewport's, because docked side panels narrow the
  stage. A `ResizeObserver` on `.stage` feeds `besideOrb(width)`, and the result shows in `data-layout`.
  - **`beside`:** a stage of at least `BESIDE_ORB_MIN_STAGE_PX` (1200 px). That is the 556 px caption column plus a
    24 + 280 + 16 px gutter on each side. The full card with its step list sits in the top-left gutter, clear of the
    orb and captions; the onboarding checklist keeps the top-right corner.
  - **`strip`:** every narrower stage, including phones and a 1280 px desktop with a docked panel. It is a compact
    row in the stage's flow, after the voice stage (`order: 1`), with the topic, progress and End, and no step list.
    The orb's size follows the stage's height, so the orb shrinks to make room rather than being covered.
  - **No flip-flopping:** the stage's width never depends on the card, so changing layout cannot feed back into the
    measurement.

## The "Learned" list (teach-me review)

The memory popup lists the points kept from lessons for a later review (API: `GET /v1/lesson-points` and
`DELETE /v1/lesson-points/{id}`, see `docs/codebase/api/platform/lessons.md`). `MemoryPanel.svelte` mounts it after
the saved facts.

### `learnedApi.ts`

- `LearnedPoint` is the read shape: id, topic, point, question, `box` (1 to 4) and `dueAt`.
- `normalizeLearnedPoints` reads `{points: […]}` strictly. A box outside 1 to 4, a due time that is not a date or a
  missing field throws `API_RESPONSE_INVALID`.
- `reviewLabel` turns the due time into "Review due", "Review tomorrow" or "Review in N days" (whole days, rounded
  up).
- `createLearnedClient` gives `list()` and `remove(id)`. The default `LearnedRequest` passes `emptyBody: null`, so
  the delete's 204 is a success. `LearnedClient` is its type.

### `learnedPoints.svelte.ts`

`LearnedPointsState` holds `points`, `loaded`, `disabled`, `error` and `removing` (the ids being deleted).
- `refresh` reads the list. An older answer never replaces a newer one, and `LESSONS_DISABLED` stops every later
  read.
- `remove` deletes one point. It drops the point from the list (also on `LESSON_POINT_NOT_FOUND`, when another tab
  deleted it first) and bumps the read sequence, so a read already in flight cannot bring it back.

### `LearnedPoints.svelte`

It re-reads when the popup opens or a turn finalises (`active`, `revision`). It renders nothing while the switch is
off or there are no points. Otherwise it shows a "Learned" heading, a one-line hint, and per point the topic, the
point, `reviewLabel` and a Delete button. Its styles are the `.learned*` rules in `lesson.css`.

## Tests

- `lessonApi.test.ts`: the normalizer's accept and reject cases, the labels, `turnsKey`, `besideOrb`, and the client
  paths.
- `lessonCard.svelte.test.ts`:
  - the follow-up read;
  - a late answer for an earlier chat is dropped;
  - the switch-off stop;
  - a failed read keeps the card;
  - End hides the card even with a read in flight;
  - a failed End shows its message.
- `learnedApi.test.ts`: the normalizer's accept and reject cases, `reviewLabel`'s day counts, and the client
  paths.
- `learnedPoints.svelte.test.ts`: list and delete, the switch-off stop, a failed delete keeps the list, a point
  already deleted elsewhere is dropped, and an older read never brings back a deleted point.
- `test/learned-points.spec.ts` (Playwright): the popup lists the points and deletes one; with the switch off the
  list never shows and is asked only once.
- `test/lesson-card.spec.ts` (Playwright):
  - the full card on a wide stage;
  - the follow-up picks up the tracker's move;
  - End hides it;
  - no card for another chat;
  - with the switch off it is never shown and asked only once;
  - at eight sizes, with and without the right panel docked and with the onboarding checklist shown, the card covers
    neither the orb, the call controls nor the checklist, and the orb's own area still answers a tap.
