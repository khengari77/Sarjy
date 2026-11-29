# Previous presentation: problems with a source (opencode researcher, 2026-11-29; PR-to-issue mappings unchecked)

Date of the previous presentation is inferred (~2026-11-19, from #196 production logs); no issue states it.

Attributed in an issue body (defensible for "last time"):
1. Expiring token/invitation links locked reviewers out; owner: "proper login and sign-up instead of shared tokens and invitation links, whose expiry broke a presentation" (#205, 2026-11-23). Fixed: #211, #220. Also #196/#198: a rejected token returned HTTP 500 (log 2026-11-19 10:13 UTC).
2. Spoken per-fact memory questions felt intrusive (external reviewer, #277/#286, 2026-11-25). Fixed: #281, #282, #284, #311.
3. "forget" spoke the fact back and the next provider request still contained it (owner, #194, 2026-11-23). Fixed: #285.
4. Exact-phrase commands could fire on unrelated speech, e.g. "You're pushing me to my dark mode" (external reviewer, #274). Fixed: #275, #276, #279. Residual: 1 of 30 figurative negatives still trips (docs/jev-ui-eval.md:31-35; #278).
5. The deep dive was judged too thin ("more in the deep dive you chose", #277). Fixed: P0-P7 series.

Our own audit, not reviewer feedback (label as such):
6. Time to first audio unmeasured and slow: first record 3164/5247 ms; baseline 2220/3110 (#264, #272).
7. Call started in silence while the worker cold-started 10-20 s (#328-#331, #358, #359).
8. Call surface misled users in failure states (stuck errors, no Enter to send, toast over End/Mute/Stop, clipped stage, low contrast) (#321; fixed #323-#327, #344).
9. Permanent memory delete failed in hosted app: proxy rejected DELETE with 405 (#303; fixed #304).
10. Clarity: the previous talk showed the app rather than explaining the machine (owner, 2026-11-29; not in the repo).
