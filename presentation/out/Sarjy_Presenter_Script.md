# Sarjy: presenter script (generated from the step notes)

Timing: each step lasts its video or its note read at 140 words a minute, whichever is longer. Clock = time at the start of the scene.


## Scene 1: Sarjy is a voice assistant that remembers, and you stay in control  (0:00, about 47 s)

- Step 1: Sarjy is a voice assistant in the browser: tap the orb, talk, and interrupt it whenever you like. It remembers facts about you across conversations and shows you every one. These are screenshots of the hosted app from 7 December.
- Step 2: In automatic mode Sarjy saves a lasting fact on its own and says so, with Undo. A hidden fact is not used until you restore it. Only credentials are never saved.
- Step 3: The brief asked for an external API. Sarjy uses Open-Meteo for weather and DeepSeek web search for current facts: questions a model cannot answer from training. 'What Sarjy saw' shows the lookup, so the answer can be checked.

## Scene 2: One spoken turn passes through six parts, each with its own code  (0:46, about 46 s)

- Step 1: One turn: your voice goes through LiveKit to the worker. The worker decides you have finished, predicts the context and starts DeepSeek at once. Meanwhile the API builds the real context and returns its hash; the reply plays only if the hashes match. Memory is saved after the reply.
- Step 2: Before 2 Dec the web server reached the API through the public front door, and that hop caused the 502s on 28 Nov and 2 Dec. Now it calls a private API inside the same container; if either process exits, both restart.
- Step 3: If you want to explore the code with me, these six paths are the entry points.

## Scene 3: A small model decides meaning; code guards the limits  (1:32, about 63 s)

- Step 1: Order: the exact phrase table, then Jev, then the main model. An exact match never calls Jev. Jev answers up to nine choice questions in one call and acts only when the answers agree at 0.85 or more. Remember needs 0.85; forget and recall 0.75, because forget only previews and recall only reads.
- Step 2: R1: for each of the three closest saved facts, Jev answers 'does this replace it?'. On the live set regex got 11 of 22, Jev 22 of 22. R2: on 63 labelled replies, yes-detection went from 24 to 62 for ending the call and 61 for memory, with no wrong action. R3: in Wordle the hint uses an untried letter, never the answer.
- Step 3: Code still blocks a credential stated with its value, skips Jev for messages over 25 words, and if Jev fails three times or takes over 1.2 s, the turn simply continues.

## Scene 4: Memory works in the background: act, show, undo  (2:35, about 46 s)

- Step 1: After the reply, the worker asks the API to observe the turn in the background (services/voice-agent/main.py). Jev decides whether it is a lasting fact and whether it replaces a saved one. A save is published to the app as 'Remembered' with Undo. The next turn waits briefly for a save in flight; a slower save still lands, just later.
- Step 2: Automatic saves permanently, health and money included; Undo is the consent step. Ask first asks; Off keeps nothing. Temporary memory holds this chat's key facts and refuses credentials and ID numbers. One gap: the user guide still says health facts wait for a card; the code no longer does.

## Scene 5: Five decisions, and what each one cost  (3:21, about 70 s)

- Step 1: Since 2 Dec the web server reaches the API inside the container, so the hop behind the 502s is gone. The cost: one container and one database can take everything down. On 4 Dec the database disk filled; it was restored from backup in about 50 minutes, with no data lost.
- Step 2: The budget allows one provider, so I tuned DeepSeek instead of benchmarking others. Its first-chunk time swings about 150 ms between hours, with no fallback.
- Step 3: Since 1 Dec the app is English only; the Aura-2 voice has no Arabic.
- Step 4: The worker predicts the context and starts the model at once (services/voice-agent/speculation.py); the reply is used only if the API's request hash matches. On 7 Dec the guess was exact on 55 of 55 turns.
- Step 5: An inline save took 3.7 to 10.5 s. Now Sarjy answers first and saves after, so a fact may not be saved before the very next turn.
- Step 6: None of these were free; I chose each one on purpose.

## Scene 6: After 19 November you asked for three things  (4:31, about 30 s)

- Step 1: You asked for three things: fix the live deployment, show at least the two biggest latency improvements, and go deeper in the deep dive, with real knowledge of the code. Last time sign-in failed live. The rest of the talk answers these three in order.
- Step 2: Four smaller points are fixed too: real accounts, memory that saves and shows instead of asking, commands that ignore casual sentences, and forget that really forgets.

## Scene 7: The live site now has one app, real accounts and a nearby database  (5:02, about 52 s)

- Step 1: On 19 Nov the shared demo link failed in front of you. Now there are real accounts, email or Google, and the browser retries the session check once instead of showing 'not available'.
- Step 2: The 502s came from the web server reaching the API through the host's public front door. Since 2 Dec it is one app, with the API on 127.0.0.1 in the same container (infra/web-api-entrypoint.sh).
- Step 3: On 2 Dec the database moved to the app's region; a script first compared all 27 tables row by row. Mean web API time went from 841 to 244 ms.
- Step 4: It can still fail: one app and one database server. On 4 Dec the disk filled; the restore took about 50 minutes and lost nothing.

## Scene 8: Most of today's wait is the model's first words  (5:53, about 49 s)

- Step 1: 29 Nov medians, server clock: end of turn 391.0, turn/start 584.0 while the model waited, model first chunk 481.0, voice first byte 212.0; first audio 1,769.0 ms. services/voice-agent/main.py runs the turn; apps/api/app/routes/worker.py builds the context.
- Step 2: 7 Dec: end of turn 323, model first chunk 887, voice first byte 163; first audio 1,469 ms. turn/start (229 ms) is off the chain: the worker predicts the context, starts the model, and keeps the reply only if the API's hash matches (services/voice-agent/speculation.py). About 100 ms is speech-to-text finalising and hand-offs.
- Step 3: The model's first chunk is 887 of 1,469 ms; on 2 Dec it was 564 ms, and the other stages have not moved. Cause not yet isolated.

## Scene 9: Typical wait went from 3.2 s to 1.5 s  (6:42, about 75 s)

- Step 1: Time from the end of your speech to Sarjy's first audio, on the server clock (turn_metrics.ttfa_ms). The first dots are real traffic; from 29 Nov it is the same scripted benchmark. The dashed lines are my own aims.
- Step 2: Typical 3,164 ms to 1,469 ms; slow tail 5,247 ms to 2,080 ms (112 turns).
- Step 3: On 30 Nov a usage limit added a statement to every turn start and the slow tail went to 4.8 s. The benchmark caught it.
- Step 4: Best run 2 Dec: 1,190 / 1,817 ms; today 1,469 / 2,080 ms on the same script. Only the model's first chunk moved, 564 to 887 ms at the median. The prompt grew with web search, tones and lessons, and DeepSeek varies by hour; I have not separated the two.
- Step 5: Each number marks where one of the five biggest fixes first shows up.
- Step 6: Exact: typical down 54%, slow tail down 60%; different traffic, so I say 'about'. Against the #264 baseline (2.2 s / 3.1 s): 34% and 33% less. I never mix the server and client clocks.

## Scene 10: The five fixes that mattered most  (7:58, about 93 s)

- Step 1: Save memories after the reply. An inline memory save took 3.7 to 10.5 s. Now Sarjy answers first and saves after. Slow tail: 3,536 to 3,265 ms.
- Step 2: Fewer database trips when a turn starts. Turn start went from 12 database statements to 3, with no wait for the budget check. Evidence B: several changes overlap. Turn start: 803 to 584 ms.
- Step 3: Put every hop in the same region. Deepgram's EU host, then the database next to the app. It mostly helps the slow tail. Slow tail: 3,265 to 2,869 ms; then 2,361 to 2,051 ms.
- Step 4: Decide sooner that you stopped talking. Silence before end of turn went from 0.55 to 0.30 s, paid on every turn. 1.0 s of turn detection cut people off, so it stays at 1.2 s. End of turn: 577 to 391 ms.
- Step 5: Start the model before the context arrives. The model used to wait 400 to 750 ms for the API's context. Now the worker guesses it, starts the model at once, and checks the guess when the real context lands. The guess was exact on 220 of 220 shadow turns. Typical wait: 1,638 to 1,346 ms; then 1,319 to 1,190 ms.
- Step 6: Ranked by measured effect. I never add these up: they overlap, and the timeline is the only total I claim.

## Scene 11: Five ideas did not make it, and each has a reason  (9:31, about 32 s)

- Step 1: Preemptive generation gave incomplete replies, so it stays off. A 1.0 s end-of-turn limit helped the slow tail once, then cut off my hesitant speech three times, so it is back at 1.2 s. DeepSeek never caches the last 128 to 255 tokens, and cache hits showed no link to first-chunk time, so I skipped it. Early first-clause speech gave no gain. Speculation replaced a worker data copy, so the API stays the only authority.

## Scene 12: After latency, memory took the largest share of the work  (10:03, about 40 s)

- Step 1: Shares of the 209 pull requests merged from 23 Nov to 7 Dec, grouped by branch name, so the split is approximate: Faster replies 68; Memory 45; Cleanup and tests 24; Screens and phone 23; Live site and accounts 17; Voice commands 12; Wordle 8; Lessons and web search 7; Persona and tones 6. Latency was a third and has its own scenes. Memory was next: background saves, permanent or this-chat facts, and the memory popup.
- Step 2: These boxed themes are under a fifth of the work, but they are what you will try first.

## Scene 13: Where it stands, what is still wrong, and next week  (10:43, about 52 s)

- Step 1: Typical 3,164 to 1,469 ms (−54%), slow tail 5,247 to 2,080 ms (−60%), server clock. Best run 2 Dec: 1,190 / 1,812 ms. Today 112 turns, just inside my aims of 1.5 and 2.5 s.
- Step 2: The model's first chunk went from 564 to 887 ms; no other stage moved. On 4 Dec a full database disk took the site down about 50 minutes; no data was lost. Next week, cheapest first: the same prompt at different hours and against the 2 Dec prompt, a Flux trial, early start beyond 55 of 112 turns, a nearer worker region.
- Step 3: That is where it stands. The link opens the live site in this tab; questions welcome, and I can open any file I mentioned.

Total: about 11:35.
