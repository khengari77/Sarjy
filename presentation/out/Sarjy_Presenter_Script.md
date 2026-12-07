# Sarjy: presenter script (generated from the step notes)


## Scene 1: Meet Sarjy

- Step 2: Sarjy is a voice assistant that remembers you and shows you what it remembers.
- Step 3: Three things: talk to it, it remembers, and you stay in control of what it keeps.
- Step 4: The rest of the talk is what changed since the last review.

## Scene 2: What the app does

- Step 2: Step one: tap the orb, it listens, it answers. These are real screenshots.
- Step 3: Step two: a spoken command changes the screen at once.
- Step 4: Step three: a note appears with Undo; the memory window lists everything.
- Step 5: Step four: the daily word puzzle and the full transcript.

## Scene 3: What happens when you talk to Sarjy

- Step 1: One question passes through five hops. The bar under the first four is the wait the rest of the talk measures; learning is after the answer, off the clock.
- Step 2: Five hops explain the machine; the glossary gives the words the rest of the talk uses: turn, first audio, worker, API, context.

## Scene 4: Who does what

- Step 1: Six parts, six jobs. Each box also says what that part must never do, so the boundary is as visible as the role.
- Step 2: One turn runs left to right and down: your voice reaches the browser, LiveKit carries it, the worker streams audio and words, the server owns the turn and the record, and providers rent the speech and language skills.
- Step 3: The same hop colours as scene 3: blue for hearing, amber for the server building the turn, lilac for thinking, green for speaking. Nothing here holds state that belongs to another box.

## Scene 5: Four rules behind every decision

- Step 2: Fail closed: a call in the wrong language is stopped, and speech is paid for before it is spoken.
- Step 3: The worker is a thin pipe; the server compiles what Sarjy knows and stamps it with a hash.
- Step 4: Every memory change shows a toast with Undo; undo reverses it.
- Step 5: Every claim carries its evidence letter; the aim line stays up when we miss it.

## Scene 6: Voice commands, scored by a small model

- Step 2: Fixed rules answer exact phrases first; they cost nothing, and a phrase inside a sentence is not a command.
- Step 3: When no rule matches, a small model answers a few choice questions; anything below 0.85 leaves it as conversation.

## Scene 7: Memory: automatic, tiered, reversible

- Step 1: Memory has three modes, and the mode is chosen per chat.
- Step 2: Automatic is the default; Ask first asks once per fact; Off saves nothing.
- Step 3: Five tiers across three modes: save, ask, or never. A password is never saved.
- Step 4: The memory check runs after the reply, in the background, so it adds no wait.
- Step 5: Remember, forget and delete are all reversible, except delete, which lives in the memory window.

## Scene 8: What came up last time

- Step 1: Six problems came up last time. Four were raised in review; two we found ourselves.
- Step 2: Four raised in review: the expired demo link, a question for every fact, false commands, and forget that leaked.
- Step 3: Two we found ourselves: slow replies and a silent start, both our own measurements.

## Scene 9: What changed since 23 November

- Step 2: The week has an order: accounts first, then the waits, then memory, then reliability and speed again.

## Scene 10: Fixed: getting in, and trusting commands

- Step 2: Problem 1: a shared link could break mid-demo. Now there are real accounts with email confirmation.
- Step 3: Problem 3: a casual sentence was read as a command. Now it must be the whole sentence and the small model at least 0.85 sure.
- Step 4: Problem 4: forget did not fully forget. Now it hides the fact everywhere, counts matches, asks to confirm and can be undone.

## Scene 11: Fixed: it asks less, and you can undo

- Step 2: Problem 2: every fact triggered a question, which broke the flow of talking.
- Step 3: Facts are saved at once, a note with Undo shows for a few seconds; only sensitive cases ask first.

## Scene 12: Fixed: the waits

- Step 2: Before: one turn is a chain. Each step waited for the step before it.
- Step 3: After: the budget reservation and the command check no longer block the model. The turn is shorter.
- Step 4: Each change has its own mark with its evidence level. We never add them together.
- Step 5: Call start: about 4 seconds before, about 2 after. Only two calls before, so the evidence is thin.

## Scene 13: How much faster it is now

- Step 1: Each of about 120 turns is one dot. Most land between 1.5 and 2.5 seconds, and the median sits in the tallest bin.
- Step 2: Within 2 seconds we answer three quarters of turns. The typical turn is 1.8 seconds and the slow 1 in 20 is 3.4. The dotted lines are our aims, not pass marks.
- Step 3: Typical wait down 44 percent since the first production bucket; the slow tail is down 36 percent against that bucket, not against the 2.2 second baseline.
- Step 4: Typical wait to first sound is down 44 percent since the first production bucket; the slow tail is down 36 percent against that bucket. The samples differ: about 8 turns then, about 120 scripted turns now.

## Scene 14: Tried, dropped, and traded

- Step 1: Five latency ideas were tried and dropped; each has a measured result.
- Step 2: Each rejected idea has a number; that is why the rest can be trusted.
- Step 3: None of these were free; each was a trade on purpose.
- Step 4: The failed experiments are kept in the repository record, with their numbers.

## Scene 15: Results, limits, and how to try it

- Step 1: Five experiments, cheapest first. Every saving is an estimate subtracted from the measured turn; only today's number was measured.
- Step 2: An honest ledger: what worked, what did not, what we do not know yet.
- Step 3: Measured results, stated limits. The link opens the product.
