# Published latency figures (opencode researcher, 2026-11-29; NOT re-verified by us; re-check before render)

VERIFIED
- Hugging Face community post "voice-agent latency playbook" (huggingface.co/blog/dvalle08/voice-agent-latency-playbook, 2026-03-15): n = 23 turns, p50 1,392 ms, p95 3,384 ms. It is a community post, not a LiveKit publication, and a small sample. (Stage figures EOU 554 / LLM TTFT 566 / TTS 243 come from the earlier research pass; confirm in the post.)
- Twilio voice-agent latency budget (2025-11-17): 350 STT + 375 LLM + 100 TTS = 1,115 ms. These are TARGETS, not measurements.
- OpenAI Realtime server VAD: silence_duration_ms default 500 ms.
PARTLY
- Gemini Live: ~800 ms stated in docs prose only.
- Vapi waitSeconds 0.4 is a post-LLM delay. Pipecat stop_secs 0.2 (was 0.8 before v1.0). Deepgram Flux: eot_threshold 0.7 with a 5 s backstop, not a silence time.
- DeepSeek p50 time-to-first-token about 0.5-0.7 s (Artificial Analysis, OpenRouter only). Aura-2 TTFB: vendor says "sub-200 ms"; Coval measured 252 ms p50.
NOT FOUND
- "about 1 s well built, 1.5-3 s typical in production": only secondary blogs. DROP from the deck; use Twilio's 1.1 s target as the anchor instead.
