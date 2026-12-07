# Sarjy: presenter script (generated from the step notes)

Timing: each step lasts its video or its note read at 140 words a minute, whichever is longer. Clock = time at the start of the scene.


## Scene 1: Sarjy is a voice assistant that remembers, and you stay in control  (0:00, about 47 s)

- Step 1: Sarjy is a voice assistant in the browser: tap the orb, talk, and interrupt it whenever you like. It remembers facts about you across conversations and shows you every one. These are screenshots of the hosted app from 7 December.
- Step 2: In automatic mode Sarjy saves a lasting fact on its own and says so, with Undo. A hidden fact is not used until you restore it. Only credentials are never saved.
- Step 3: The brief asked for an external API. Sarjy uses Open-Meteo for weather and DeepSeek web search for current facts: questions a model cannot answer from training. 'What Sarjy saw' shows the lookup, so the answer can be checked.

## Scene 2: One spoken turn passes through six parts, each with its own code  (0:46, about 48 s)

- Step 1: One turn: your voice goes through LiveKit to the worker. The worker decides you have finished, predicts the context and starts DeepSeek at once. Meanwhile the API builds the real context and returns its hash; the reply plays only if the hashes match. Memory is saved after the reply.
- Step 2: The web server used to call the API across the public network, an extra hop that could fail on its own. Now the API runs in the same container and listens only on 127.0.0.1; if either process exits, both restart, so they never disagree about being up.
- Step 3: If you want to explore the code with me, these six paths are the entry points.

## Scene 3: A small model decides meaning; code guards the limits  (1:34, about 63 s)

- Step 1: Order: the exact phrase table, then Jev, then the main model. An exact match never calls Jev. Jev answers up to nine choice questions in one call and acts only when the answers agree at 0.85 or more. Remember needs 0.85; forget and recall 0.75, because forget only previews and recall only reads.
- Step 2: R1: for each of the three closest saved facts, Jev answers 'does this replace it?'. On the live set regex got 11 of 22, Jev 22 of 22. R2: on 63 labelled replies, yes-detection went from 24 to 62 for ending the call and 61 for memory, with no wrong action. R3: in Wordle the hint uses an untried letter, never the answer.
- Step 3: Code still blocks a credential stated with its value, skips Jev for messages over 25 words, and if Jev fails three times or takes over 1.2 s, the turn simply continues.

## Scene 4: The app's controls can also be run by voice  (2:37, about 84 s)

- Step 1: This was the MVP I set myself: voice commands and memory control. The command families in ui_routing.py: theme, captions, speed and voice; help, memories, history and Wordle; end the call, mute and new chat; memory mode and undo; plus forget, restore and tones. Short exact phrases act without any model call; anything worded differently goes to Jev.
- Step 2: I graded commands by the cost of a mistake. Opening a panel changes nothing, so the family answer alone decides. A setting needs the family and the detail to agree. Ending the call, a new chat or mute would interrupt you, so when Jev rather than the exact table heard them, Sarjy asks first. And there is no voice unmute on purpose: a muted microphone is not sent, so Sarjy could never hear it.
- Step 3: The path: the phrase table or Jev picks one action from a closed, typed list in contracts.py, so a model cannot invent a command. The API saves the change first; only then does the worker publish one result to the browser, and the browser's command store updates the screen. The settings panel uses the same store (VoiceSettings.svelte), so a tap and a voice command cannot disagree.

## Scene 5: Memory works in the background: act, show, undo  (4:02, about 39 s)

- Step 1: After the reply, the worker asks the API to observe the turn in the background (services/voice-agent/main.py). Jev decides whether it is a lasting fact and whether it replaces a saved one. A save is published to the app as 'Remembered' with Undo. The next turn waits briefly for a save in flight; a slower save still lands, just later.
- Step 2: Automatic saves permanently, health and money included; Undo is the consent step. Ask first asks; Off keeps nothing. Temporary memory holds this chat's key facts and refuses credentials and ID numbers.

## Scene 6: Five decisions, and what each one cost  (4:40, about 72 s)

- Step 1: The web server reaches the API inside the container, so the network hop that failed is gone, and the API is no longer exposed. The cost: one container and one database can take everything down. For a one-person demo on free hosting, I chose simplicity over redundancy.
- Step 2: The budget allows one provider, so I tuned DeepSeek instead of benchmarking others. Its first-chunk time swings about 150 ms between hours, with no fallback.
- Step 3: The app is English only, so turn detection and the voice are tuned for one language; the Aura-2 voice has no Arabic.
- Step 4: The worker predicts the context and starts the model at once (services/voice-agent/speculation.py); the reply is used only if the API's request hash matches. On 7 Dec the guess was exact on 55 of 55 turns.
- Step 5: An inline save took 3.7 to 10.5 s. Now Sarjy answers first and saves after, so a fact may not be saved before the very next turn.
- Step 6: None of these were free; I chose each one on purpose.

## Scene 7: After 19 November you asked for three things  (5:52, about 30 s)

- Step 1: You asked for three things: fix the live deployment, show at least the two biggest latency improvements, and go deeper in the deep dive, with real knowledge of the code. Last time sign-in failed live. The rest of the talk answers these three in order.
- Step 2: Four smaller points are fixed too: real accounts, memory that saves and shows instead of asking, commands that ignore casual sentences, and forget that really forgets.

## Scene 8: Each live-site failure had a root cause, and each fix removes it  (6:22, about 70 s)

- Step 1: Root cause on 19 Nov: everyone shared one invitation link, and a stale connection made the session check fail outright. Now each person has an account, email or Google, and the browser retries the session check once before it shows an error.
- Step 2: The 502s were the web server reaching the API through the host's public proxy. Rather than retry around it, I removed the hop: the API runs beside the web server and listens only on 127.0.0.1, and if either process exits both restart, so they are never half up.
- Step 3: Every statement paid a cross-border round trip, so the fix was two-sided: move the database next to the app, and make fewer trips; a turn start went from 12 statements to 3. Mean web API time went from 841 to 244 ms.
- Step 4: It can still fail: one app and one database server. For a one-person demo I chose fewer moving parts over redundancy; a standby database would be the next step if it grew.

## Scene 9: Most of the remaining wait is the model's first words  (7:33, about 52 s)

- Step 1: Before, medians on the server clock: end of turn 391, turn/start 584 while the model waited, model first chunk 481, voice first byte 212; first audio 1,769.0 ms. services/voice-agent/main.py runs the turn; apps/api/app/routes/worker.py builds the context.
- Step 2: Now: end of turn 323, model first chunk 887, voice first byte 163; first audio 1,469 ms. turn/start (229 ms) is off the chain: the worker predicts the context, starts the model, and keeps the reply only if the API's hash matches (services/voice-agent/speculation.py). About 100 ms is speech-to-text finalising and hand-offs.
- Step 3: The model's first chunk is 887 of 1,469 ms. Everything the server does now runs alongside the model, so the remaining gains are in the model call itself: prompt size and how soon it starts.

## Scene 10: Typical wait went from 3.2 s to 1.5 s  (8:25, about 38 s)

- Step 1: Time from the end of your speech to Sarjy's first audio, on the server clock (turn_metrics.ttfa_ms). The first dots are real traffic; from 29 Nov it is the same scripted benchmark. The dashed lines are my own aims.
- Step 2: Typical 3,164 ms to 1,469 ms; slow tail 5,247 ms to 2,080 ms (112 turns).
- Step 3: Each number marks where one of the five biggest fixes first shows up.
- Step 4: Exact: typical down 54%, slow tail down 60%; different traffic, so I say 'about'. I never mix the server and client clocks.

## Scene 11: The five fixes that mattered most  (9:03, about 93 s)

- Step 1: Save memories after the reply. An inline memory save took 3.7 to 10.5 s. Now Sarjy answers first and saves after. Slow tail: 3,536 to 3,265 ms.
- Step 2: Fewer database trips when a turn starts. Turn start went from 12 database statements to 3, with no wait for the budget check. Evidence B: several changes overlap. Turn start: 803 to 584 ms.
- Step 3: Put every hop in the same region. Deepgram's EU host, then the database next to the app. It mostly helps the slow tail. Slow tail: 3,265 to 2,869 ms; then 2,361 to 2,051 ms.
- Step 4: Decide sooner that you stopped talking. Silence before end of turn went from 0.55 to 0.30 s, paid on every turn. 1.0 s of turn detection cut people off, so it stays at 1.2 s. End of turn: 577 to 391 ms.
- Step 5: Start the model before the context arrives. The model used to wait 400 to 750 ms for the API's context. Now the worker guesses it, starts the model at once, and checks the guess when the real context lands. The guess was exact on 220 of 220 shadow turns. Typical wait: 1,638 to 1,346 ms; then 1,319 to 1,190 ms.
- Step 6: Ranked by measured effect. I never add these up: they overlap, and the timeline is the only total I claim.

## Scene 12: Five ideas did not make it, and each has a reason  (10:36, about 32 s)

- Step 1: Preemptive generation gave incomplete replies, so it stays off. A 1.0 s end-of-turn limit helped the slow tail once, then cut off my hesitant speech three times, so it is back at 1.2 s. DeepSeek never caches the last 128 to 255 tokens, and cache hits showed no link to first-chunk time, so I skipped it. Early first-clause speech gave no gain. Speculation replaced a worker data copy, so the API stays the only authority.

## Scene 13: After latency, memory took the largest share of the work  (11:08, about 33 s)

- Step 1: Roughly how the two weeks split by theme; the shares are approximate. Latency was a third and has its own scenes. Memory was next: saving in the background, permanent versus this-chat facts, and a popup that shows and undoes every change. Cleanup removed code paths that no longer had a caller, so each feature has one route through the code.
- Step 2: These boxed themes are under a fifth of the work, but they are what you will try first.

## Scene 14: Where it stands, what is still open, and next week  (11:41, about 53 s)

- Step 1: Typical 3,164 to 1,469 ms (−54%), slow tail 5,247 to 2,080 ms (−60%), server clock, 112 turns. Both are inside the aims I set myself, 1.5 s typical and 2.5 s for the slow tail.
- Step 2: The model's first chunk, about 890 ms, is now the largest stage, so that is where the next work goes. One app and one database keep things simple, at the cost of redundancy, and the benchmark is one scripted account. Next week, cheapest first: a shorter prompt, a Flux trial, starting early on more than 55 of 112 turns, a worker region nearer the users.
- Step 3: That is where it stands. The link opens the live site in this tab; questions welcome, and I can open any file I mentioned.

Total: about 12:34.
