"""Scene 8 (v3): where one typical turn spends its time, 29 Nov in series vs 7 Dec with speculation.

Sources: data/phases.json (29 Nov benchmark #363) and data/stages_v3.json (7 Dec benchmark), both
medians from turn_metrics on the server clock. Stage medians do not add up exactly to the TTFA median.
"""

# ruff: noqa: F403, F405

import json
from pathlib import Path

from common import *

_D = Path(__file__).parent / "data"
OLD = {r["metric"]: r["p50"] for r in json.loads((_D / "phases.json").read_text())["rows"]}
_W = json.loads((_D / "stages_v3.json").read_text())["windows"]
NEW = {k: v["p50"] for k, v in _W["1207"].items() if isinstance(v, dict)}
BEST_MFC = _W["1202b"]["model_first_chunk"]["p50"]

X0, X1, TMAX = -3.6, 5.6, 1800
SC = (X1 - X0) / TMAX
H = 0.42
Y_OLD, Y_NEW, Y_SIDE = 1.15, -0.55, -1.15
COL = {"eot": HEAR, "turn": REMEMBER, "model": THINK, "tts": SPEAK}


def X(t):
    return X0 + t * SC


def r10(ms):
    return int(round(ms / 10.0) * 10)


def seg(t0, t1, y, key, h=H, fill=0.85):
    w = max((t1 - t0) * SC, 0.03)
    r = RoundedRectangle(width=w, height=h, corner_radius=0.06, fill_color=COL[key], fill_opacity=fill, stroke_width=0)
    r.move_to([X(t0) + w / 2, y, 0])
    lab = T(f"{r10(t1 - t0)}", 14, BG if fill > 0.6 else TEXT, SEMIBOLD).move_to(r)
    return VGroup(r, lab)


def end_mark(t, y, text):
    x = X(t)
    line = DashedLine([x, y + 0.36, 0], [x, y - 0.36, 0], stroke_color=TEXT, stroke_width=1.8, dash_length=0.07)
    lab = T(text, 16, TEXT, SEMIBOLD).next_to(line, RIGHT, buff=0.12)
    return VGroup(line, lab)


class S09Waterfall(Deck):
    NUM = 8
    ACT = "IV · Deep dive: latency"
    TITLE = "Most of today's wait is the model's first words"
    LIT = ("Worker", "API", "Providers")

    def build(self):
        self.begin_beat()
        # axis and legend
        axis = VGroup(Line([X0, 2.1, 0], [X1, 2.1, 0], stroke_color=MUTED, stroke_width=1.2))
        grid = VGroup()
        for t in range(0, TMAX + 1, 300):
            grid.add(Line([X(t), 2.0, 0], [X(t), -1.55, 0], stroke_color=LINE, stroke_width=1, stroke_opacity=0.5))
            axis.add(T(f"{t / 1000:.1f} s", 14, MUTED).move_to([X(t), 2.35, 0]))
        grid.set_z_index(-2)
        self.layer(grid)
        legend = VGroup()
        for key, name in (
            ("eot", "you stop talking"),
            ("turn", "turn/start: context"),
            ("model", "model's first words"),
            ("tts", "voice's first byte"),
        ):
            legend.add(
                VGroup(
                    Square(0.18, fill_color=COL[key], fill_opacity=0.85, stroke_width=0), T(name, 14, MUTED)
                ).arrange(RIGHT, buff=0.1)
            )
        legend.arrange(RIGHT, buff=0.45).move_to([0, -2.05, 0])
        self.solid(axis, legend)
        self.play(FadeIn(axis), FadeIn(grid), FadeIn(legend), run_time=0.6)

        # ---- 29 Nov: everything in series ---------------------------------------
        o_e, o_t, o_m, o_s = OLD["eot"], OLD["turn_start_worker"], OLD["model_first_chunk"], OLD["tts_ttfb"]
        lab_old = fit_text_in("29 Nov · one step after another", 2.9, 0.5, 16, TEXT, SEMIBOLD, 2)
        lab_old.move_to([X0 - 0.15 - lab_old.width / 2, Y_OLD, 0])
        old = VGroup(
            seg(0, o_e, Y_OLD, "eot"),
            seg(o_e, o_e + o_t, Y_OLD, "turn"),
            seg(o_e + o_t, o_e + o_t + o_m, Y_OLD, "model"),
            seg(o_e + o_t + o_m, o_e + o_t + o_m + o_s, Y_OLD, "tts"),
        )
        old_end = end_mark(OLD["ttfa"], Y_OLD, f"{OLD['ttfa'] / 1000:.1f} s")
        self.solid(lab_old, old, old_end)
        self.play(FadeIn(lab_old), run_time=0.3)
        for s in old:
            self.play(GrowFromEdge(s, LEFT), run_time=0.45)
        self.play(FadeIn(old_end), run_time=0.4)
        self.wait(2.0)
        self.hold(
            notes=f"29 Nov benchmark, medians on the server clock: end of turn {o_e} ms, then turn/start {o_t} ms "
            f"while the model waited for its context, then the model's first chunk {o_m} ms, then the voice's "
            f"first byte {o_s} ms. First audio {OLD['ttfa']:,} ms. Code: services/voice-agent/agent.py runs the turn; "
            f"apps/api/app/routes/worker.py builds the context."
        )

        # ---- 7 Dec: the model starts at once, turn/start checks alongside --------
        n_e, n_t, n_m, n_s = NEW["eot"], NEW["turn_start"], NEW["model_first_chunk"], NEW["tts_ttfb"]
        lab_new = fit_text_in("7 Dec · model starts on a guess", 2.9, 0.5, 16, TEXT, SEMIBOLD, 2)
        lab_new.move_to([X0 - 0.15 - lab_new.width / 2, Y_NEW, 0])
        new = VGroup(
            seg(0, n_e, Y_NEW, "eot"),
            seg(n_e, n_e + n_m, Y_NEW, "model"),
            seg(n_e + n_m, n_e + n_m + n_s, Y_NEW, "tts"),
        )
        side = seg(n_e, n_e + n_t, Y_SIDE, "turn", h=0.26, fill=0.45)
        side_lab = T("turn/start runs alongside and confirms the guess", 14, MUTED).next_to(side, RIGHT, buff=0.15)
        new_end = end_mark(NEW["ttfa"], Y_NEW, f"{NEW['ttfa'] / 1000:.1f} s")
        self.solid(lab_new, new, side, side_lab, new_end)
        self.play(FadeIn(lab_new), run_time=0.3)
        self.play(GrowFromEdge(new[0], LEFT), run_time=0.45)
        self.play(GrowFromEdge(new[1], LEFT), GrowFromEdge(side, LEFT), run_time=0.7)
        self.play(FadeIn(side_lab), run_time=0.3)
        self.play(GrowFromEdge(new[2], LEFT), run_time=0.45)
        self.play(FadeIn(new_end), run_time=0.4)
        self.wait(2.5)
        self.hold(
            notes=f"7 Dec benchmark: end of turn {n_e} ms, model first chunk {n_m} ms, voice first byte {n_s} ms, "
            f"first audio {NEW['ttfa']:,} ms. turn/start ({n_t} ms) no longer sits on the chain: the worker predicts "
            f"the context and starts the model, and uses the reply only if the API's hash matches "
            f"(services/voice-agent/speculation.py). Stage medians do not add up exactly to the first-audio median; "
            f"about 100 ms on both dates is speech-to-text finalising and hand-offs."
        )

        # ---- the biggest remaining part ------------------------------------------
        ring = SurroundingRectangle(new[1], color=ERROR, buff=0.08, corner_radius=0.08, stroke_width=2.5)
        why = fit_text_in(
            f"About {round(100 * n_m / NEW['ttfa'] / 5) * 5}% of today's wait. On 2 Dec this part took "
            f"{r10(BEST_MFC)} ms; it is the first thing to investigate.",
            5.2,
            0.6,
            14,
            ERROR,
            NORMAL,
            2,
        )
        why.move_to([X(n_e + n_m / 2), Y_NEW + 0.62, 0])
        self.layer(ring, why)
        self.play(Create(ring), FadeIn(why), run_time=0.6)
        self.solid(self.sowhat("The server work now runs alongside; the model is the biggest wait."))
        self.wait(3.5)
        self.hold(
            notes=f"The model's first chunk is {n_m} of {NEW['ttfa']:,} ms. On 2 Dec it was {BEST_MFC} ms; the other stages "
            f"have not moved since. The prompt grew with web search, tones and lessons, and DeepSeek varies by hour; "
            f"I have not separated the two yet."
        )
