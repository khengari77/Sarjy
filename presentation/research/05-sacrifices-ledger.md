# Deliberate trade-offs (opencode researcher, 2026-11-29; file:line cites NOT independently checked)

What / why / bought / gave up (source)
- Arabic speech dormant, language switch hidden: Aura-2 has no Arabic (README:30,88) | never a wrong-language voice | gave up the Arabic demo (voice.py:169-171, provider_factory.py:91-92).
- No silent provider fallback; only one OpenAI attempt on transient pre-output failure, and only if a key is set (README:30, fallback.py:26-33) | predictable provider, no hidden second bill | availability when the primary is down.
- One LLM (DeepSeek Flash) | one cost/latency model | no A/B, no redundancy (config.py:24).
- Spend ceilings: OpenAI $1/day with $0.02 per request (README:113); DeepSeek repo default $0.25/day (config.py:25-27; hosted raised to 20,000,000 micro-USD, memory note); Deepgram 50,000 characters/day in the repo, 1,000,000 on hosted by owner decision (README:117).
- Reservation before spend, no refunds | restart-safe accounting | no exact invoice accuracy (README:113,119).
- !! CAUTION "fails closed" (README:119) is TRUE for TTS characters (charged before forwarding) but for MODEL calls the reservation is started in the background and not awaited since #357: an explicit 429 defers to the next call, a ledger outage is logged and the call proceeds (main.py:636-642,714-719). Say "TTS is charged before it is spoken; the model call starts before the ledger answers and is stopped on the next call if the budget is gone." Do not say "everything fails closed".
- Preemptive generation off: legacy setting split every utterance into two user turns in production on 2026-11-24 (tests/test_endpointing.py:23-25) | correct turn count | gave up the speculative win.
- End-of-turn max delay cap | p95 that cannot run away; 19% of turns hit the 1.2 s cap and were not slower for the client | waiting for slow speakers. (The 1.2 s live value is not committed in config; it is a worker secret.)
- Call limits: 10 minutes, 1 per identity, 2 global | predictable LiveKit spend (routes/voice.py:228,255; domain/sessions.py:11-13).
- Reviewer-only protected deployment, accounts now | bounded blast radius | not an open public URL (README:141).
- Free plan, one EU region (CranL Free: Netherlands only; worker in LiveKit eu-central) | zero hosting bill | edge proximity; about 600 ms client-probe penalty from outside Europe.
- Memory mode default auto: sensitive facts still ask; non-Latin facts go to the ask path | flow; act, show, undo as the control | per-fact consent for ordinary facts (memory_mode.py:29, worker.py:1169-1196).
- Fixed 20-turn window | per-turn load scales with turns, not history | recall of older turns (context_assembly.py:25-29).
- No raw audio recording (README:68; enforcement in code unverified).
README drift to fix before anyone quotes it: README says OpenAI GPT-6 Luna is the temporary default; code and .env.example default to deepseek_direct.
