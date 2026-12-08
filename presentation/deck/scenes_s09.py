"""Scene 9 (v3): where one typical turn spends its time, 24 Nov in series vs 7 Dec with speculation.

Sources: data/stages_1124.json (24 Nov, real traffic, one hour) and data/stages_v3.json (7 Dec benchmark),
both medians from turn_metrics on the server clock. Stage medians do not add up exactly to the TTFA median;
the grey part is the gap between them (speech-to-text finalising and hand-offs).
"""

# ruff: noqa: F403, F405

import json
from pathlib import Path

from common import *

_D = Path(__file__).parent / "data"
OLD = {k: v["p50"] for k, v in json.loads((_D / "stages_1124.json").read_text()).items() if isinstance(v, dict)}
_W = json.loads((_D / "stages_v3.json").read_text())["windows"]
NEW = {k: v["p50"] for k, v in _W["1207"].items() if isinstance(v, dict)}

X0, X1, TMAX, STEP = -3.6, 5.6, 3500, 500
SC = (X1 - X0) / TMAX
H = 0.42
Y_OLD, Y_NEW, Y_SIDE = 1.15, -0.55, -1.15
COL = {"eot": HEAR, "turn": REMEMBER, "model": THINK, "tts": SPEAK, "rest": MUTED}


def X(t):
    return X0 + t * SC


def r10(ms):
    return int(round(ms / 10.0) * 10)


def seg(t0, t1, y, key, h=H, fill=0.85):
    w = max((t1 - t0) * SC, 0.03)
    r = RoundedRectangle(width=w, height=h, corner_radius=0.06, fill_color=COL[key], fill_opacity=fill, stroke_width=0)
    r.move_to([X(t0) + w / 2, y, 0])
    if key == "rest" or w < 0.4:
        return VGroup(r)
    lab = T(f"{r10(t1 - t0)}", 14, BG if fill > 0.6 else TEXT, SEMIBOLD).move_to(r)
    return VGroup(r, lab)


def end_mark(t, y, text):
    x = X(t)
    line = DashedLine([x, y + 0.36, 0], [x, y - 0.36, 0], stroke_color=TEXT, stroke_width=1.8, dash_length=0.07)
    lab = T(text, 16, TEXT, SEMIBOLD).next_to(line, RIGHT, buff=0.12)
    return VGroup(line, lab)


class S09Waterfall(Deck):
    NUM = 9
    ACT = "IV · Deep dive: latency"
    TITLE = "Most of the remaining wait is the model's first words"
    LIT = ("Worker", "API", "Providers")

    def build(self):
        self.begin_beat()
        # axis and legend
        axis = VGroup(Line([X0, 2.1, 0], [X1, 2.1, 0], stroke_color=MUTED, stroke_width=1.2))
        grid = VGroup()
        for t in range(0, TMAX + 1, STEP):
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
            ("rest", "the rest"),
        ):
            legend.add(
                VGroup(
                    Square(0.18, fill_color=COL[key], fill_opacity=0.85, stroke_width=0), T(name, 14, MUTED)
                ).arrange(RIGHT, buff=0.1)
            )
        legend.arrange(RIGHT, buff=0.4).move_to([0, -2.05, 0])
        self.solid(axis, legend)
        self.play(FadeIn(axis), FadeIn(grid), FadeIn(legend), run_time=0.6)

        # ---- 24 Nov: everything in series ---------------------------------------
        o_e, o_t, o_m, o_s = OLD["eot"], OLD["turn_start"], OLD["model"], OLD["tts_ttfb"]
        r_e, r_t, r_m, r_s = (round(v) for v in (o_e, o_t, o_m, o_s))
        lab_old = fit_text_in("24 Nov · one step after another", 2.9, 0.5, 16, TEXT, SEMIBOLD, 2)
        lab_old.move_to([X0 - 0.15 - lab_old.width / 2, Y_OLD, 0])
        old = VGroup(
            seg(0, o_e, Y_OLD, "eot"),
            seg(o_e, o_e + o_t, Y_OLD, "turn"),
            seg(o_e + o_t, o_e + o_t + o_m, Y_OLD, "model"),
            seg(o_e + o_t + o_m, o_e + o_t + o_m + o_s, Y_OLD, "tts"),
            seg(o_e + o_t + o_m + o_s, OLD["ttfa"], Y_OLD, "rest", fill=0.35),
        )
        old_end = end_mark(OLD["ttfa"], Y_OLD, f"{OLD['ttfa'] / 1000:.1f} s")
        self.solid(lab_old, old, old_end)
        self.play(FadeIn(lab_old), run_time=0.3)
        for s in old:
            self.play(GrowFromEdge(s, LEFT), run_time=0.45)
        self.play(FadeIn(old_end), run_time=0.4)
        self.wait(2.0)
        self.hold(
            notes=f"24 Nov, the starting point: real traffic in one hour, medians on the server clock. End of turn {r_e}, "
            f"then turn/start {r_t} while the model waited, then the model's first words {r_m} (a command check ran "
            f"alongside it), then the voice's first byte {r_s}; first audio {OLD['ttfa']:,} ms. The grey part is "
            f"speech-to-text finalising and hand-offs. services/voice-agent/main.py runs the turn; "
            f"apps/api/app/routes/worker.py builds the context."
        )

        # ---- 7 Dec: the model starts at once, turn/start checks alongside --------
        n_e, n_t, n_m, n_s = NEW["eot"], NEW["turn_start"], NEW["model_first_chunk"], NEW["tts_ttfb"]
        lab_new = fit_text_in("Now · model starts on a guess", 2.9, 0.5, 16, TEXT, SEMIBOLD, 2)
        lab_new.move_to([X0 - 0.15 - lab_new.width / 2, Y_NEW, 0])
        new = VGroup(
            seg(0, n_e, Y_NEW, "eot"),
            seg(n_e, n_e + n_m, Y_NEW, "model"),
            seg(n_e + n_m, n_e + n_m + n_s, Y_NEW, "tts"),
            seg(n_e + n_m + n_s, NEW["ttfa"], Y_NEW, "rest", fill=0.35),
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
        self.play(GrowFromEdge(new[3], LEFT), run_time=0.3)
        self.play(FadeIn(new_end), run_time=0.4)
        self.solid(self.sowhat("The server work now runs alongside; the model is the biggest wait."))
        self.wait(3.5)
        self.hold(
            notes=f"Now: end of turn {n_e}, model first chunk {n_m}, voice first byte {n_s}; first audio "
            f"{NEW['ttfa']:,} ms. turn/start ({n_t} ms) is off the chain: the worker predicts the context, starts the "
            f"model, and keeps the reply only if the API's hash matches (services/voice-agent/speculation.py). The "
            f"model itself is about as fast as before; the gain is everything around it. What is left is mostly the "
            f"model call, so the next gains are there: prompt size and how soon it starts."
        )
