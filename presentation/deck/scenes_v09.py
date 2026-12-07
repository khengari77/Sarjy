"""Scene 9 (v3): latency over time, server clock, 24 Nov to today. See ../SCENE_PLAN.md section 6."""

# ruff: noqa: F403, F405

import json
from pathlib import Path

from common import *  # noqa: F403

DATA = json.loads((Path(__file__).parent / "data" / "latency_v3.json").read_text())
PTS = DATA["points"]
HEAD = DATA["headline"]
AIMS = DATA["aims"]
STAGES = json.loads((Path(__file__).parent / "data" / "stages_v3.json").read_text())

# Chart box (frame units). The hero card is laid over the dimmed chart in the last step.
X0, X1 = -5.4, 4.9
Y0, Y1 = -1.6, 2.05
YMAX = 5.5  # seconds at the top of the plot
TYPICAL, TAIL = ACCENT_T, "#7f93c9"


def secs(ms):
    return f"{ms / 1000:.1f} s"


def px(i):
    return X0 + (i + 0.5) * (X1 - X0) / len(PTS)


def py(ms):
    return Y0 + (ms / 1000) / YMAX * (Y1 - Y0)


def _polyline(key, colour, width):
    line = VMobject(stroke_color=colour, stroke_width=width)
    line.set_points_as_corners([[px(i), py(p[key]), 0] for i, p in enumerate(PTS)])
    dots = VGroup(*[Dot([px(i), py(p[key]), 0], radius=0.05, color=colour) for i, p in enumerate(PTS)])
    return line, dots


def _date_labels():
    """One label per date, centred under that date's runs."""
    groups = []
    for i, p in enumerate(PTS):
        date = " ".join(p["label"].split()[:2])
        if groups and groups[-1][0] == date:
            groups[-1][1].append(i)
        else:
            groups.append((date, [i]))
    labels = VGroup()
    for date, idx in groups:
        x = (px(idx[0]) + px(idx[-1])) / 2
        labels.add(T(date, 14, MUTED).move_to([x, Y0 - 0.3, 0]))
    return labels


def _axes():
    grid = VGroup()
    ticks = VGroup()
    for s in range(1, 6):
        y = py(s * 1000)
        grid.add(Line([X0, y, 0], [X1, y, 0], stroke_color=LINE, stroke_width=1, stroke_opacity=0.5))
        ticks.add(T(f"{s} s", 14, MUTED).move_to([X0 - 0.35, y, 0]))
    base = Line([X0, Y0, 0], [X1, Y0, 0], stroke_color=LINE, stroke_width=1.5)
    return VGroup(grid, base, ticks, _date_labels())


def _band():
    """Shade the production-traffic points; the rest are the scripted benchmark."""
    real = [i for i, p in enumerate(PTS) if p["kind"] == "real"]
    step = (X1 - X0) / len(PTS)
    left, right = X0, px(real[-1]) + step / 2
    shade = Rectangle(width=right - left, height=Y1 - Y0, fill_color=ELEV, fill_opacity=0.55, stroke_width=0)
    shade.move_to([(left + right) / 2, (Y0 + Y1) / 2, 0])
    lab_real = T("real traffic", 14, MUTED).move_to([(left + right) / 2, Y1 + 0.2, 0])
    lab_bench = T("scripted benchmark, 6 calls x 20 turns", 14, MUTED)
    lab_bench.move_to([(right + X1) / 2, Y1 + 0.2, 0])
    return VGroup(shade, lab_real, lab_bench)


def _aim(ms, text):
    y = py(ms)
    line = DashedLine([X0, y, 0], [X1, y, 0], dash_length=0.08, stroke_color=GOOD, stroke_width=1.5)
    lab = T(text, 14, GOOD)
    lab.move_to([X0 - 0.12 - lab.width / 2, y, 0])
    return VGroup(line, lab)


class V09Timeline(Deck):
    NUM = 9
    ACT = "IV · Deep dive: latency"
    TITLE = f"Typical wait went from {secs(HEAD['from']['p50'])} to {secs(HEAD['to']['p50'])}"
    LIT = ("Worker", "API", "Providers")

    def build(self):
        self.begin_beat()
        axes, band = _axes(), _band()
        aims = VGroup(
            _aim(AIMS["p95"], f"aim {secs(AIMS['p95'])}"),
            _aim(AIMS["p50"], f"aim {secs(AIMS['p50'])}"),
        )
        clock = T(
            "time to first audio, server clock · typical = median, slow tail = 95th percentile · one dot per measurement",
            14,
            MUTED,
        )
        clock.move_to([(X0 + X1) / 2, Y0 - 0.62, 0])

        chart = VGroup(band, axes, aims, clock)
        self.solid(chart)

        # ---- Step 1: frame, what is measured -----------------------------------
        self.play(FadeIn(band), FadeIn(axes), FadeIn(clock), run_time=0.8)
        self.play(*[Create(a[0]) for a in aims], *[FadeIn(a[1]) for a in aims], run_time=0.8)
        self.wait(1.0)
        self.step(
            notes="Server clock: time from the end of your speech to Sarjy's first audio, measured on the server "
            "(turn_metrics.ttfa_ms). The first three dots are real traffic; from 29 Nov it is the same scripted "
            "benchmark every time: 6 calls of 20 turns. The green dashed lines are my own aims, not requirements."
        )

        # ---- Step 2: the two lines ----------------------------------------------
        tl, td = _polyline("p50", TYPICAL, 4)
        sl, sd = _polyline("p95", TAIL, 2.5)
        first, last = PTS[0], PTS[-1]
        lab_t0 = T(secs(first["p50"]), 16, TYPICAL, SEMIBOLD).next_to(td[0], UP, buff=0.12)
        lab_s0 = T(secs(first["p95"]), 16, TAIL, SEMIBOLD).next_to(sd[0], UP, buff=0.12)
        lab_t1 = T(f"{secs(last['p50'])}  typical", 16, TYPICAL, SEMIBOLD).next_to(td[-1], RIGHT, buff=0.3)
        lab_s1 = T(f"{secs(last['p95'])}  slow tail", 16, TAIL, SEMIBOLD).next_to(sd[-1], RIGHT, buff=0.3)
        chart.add(sl, sd, tl, td, lab_t0, lab_s0, lab_t1, lab_s1)
        self.play(Create(sl), FadeIn(sd), Create(tl), FadeIn(td), run_time=2.4, rate_func=linear)
        self.play(*[FadeIn(m) for m in (lab_t0, lab_s0, lab_t1, lab_s1)], run_time=0.6)
        self.wait(2.0)
        self.hold(
            notes=f"Typical {first['p50']:,} ms to {last['p50']:,} ms; slow tail {first['p95']:,} ms to "
            f"{last['p95']:,} ms (latest run: {last['n']} turns). Both lines fall, and the slow tail falls faster."
        )

        # ---- Step 3: the regression, shown -------------------------------------
        reg = next(i for i, p in enumerate(PTS) if p["note"].startswith("regression:"))
        ring = Circle(radius=0.2, stroke_color=ERROR, stroke_width=2.5).move_to(sd[reg])
        why = fit_text_in(
            "30 Nov: a new usage check added a database trip to every turn. Fixed the next morning.",
            3.6,
            1.0,
            14,
            ERROR,
            NORMAL,
            3,
        )
        why.next_to(ring, RIGHT, buff=0.15).shift(UP * 0.25)
        self.layer(ring, why)
        self.play(Create(ring), FadeIn(why), run_time=0.6)
        self.wait(2.0)
        self.hold(
            notes="Not every change helped. On 30 Nov the slow tail went to 4.8 s because a usage limit (#369) "
            "added a statement to every turn start. The benchmark caught it; the fix shipped the next morning."
        )

        # ---- Step 3b: today is slower than the best run, shown -----------------
        best = min(range(len(PTS)), key=lambda i: PTS[i]["p50"])
        self.play(FadeOut(ring), FadeOut(why), run_time=0.4)
        if best != len(PTS) - 1:
            b = PTS[best]
            ring_b = Circle(radius=0.2, stroke_color=GOOD, stroke_width=2.5).move_to(td[best])
            ring_l = Circle(radius=0.2, stroke_color=ERROR, stroke_width=2.5).move_to(td[-1])
            st = STAGES["windows"]
            mfc_b, mfc_l = st["1202b"]["model_first_chunk"]["p50"], st["1207"]["model_first_chunk"]["p50"]
            today = fit_text_in(
                f"Best run {b['label']}: {secs(b['p50'])}. Today: {secs(last['p50'])}. Only the model's first words "
                f"got slower, by about {round((mfc_l - mfc_b) / 10) * 10} ms. Cause not yet isolated.",
                3.9,
                1.05,
                14,
                ERROR,
                NORMAL,
                3,
            )
            today.move_to([X1 - 0.1 - today.width / 2, 0.95, 0])
            self.layer(ring_b, ring_l, today)
            self.play(Create(ring_b), run_time=0.4)
            self.play(Create(ring_l), FadeIn(today), run_time=0.6)
            self.wait(2.5)
            self.hold(
                notes=f"The best run was {b['label']}: {b['p50']:,} / {b['p95']:,} ms. This morning's run, on the same "
                f"script, measured {last['p50']:,} / {last['p95']:,} ms. I compared every stage between the two runs: "
                f"end of turn, turn start, the command check and the first byte of speech did not move; the model's "
                f"first chunk went from {mfc_b} to {mfc_l} ms at the median. Since 2 Dec I shipped web search, tones and "
                f"lessons, which lengthen the prompt, and DeepSeek itself varies by about 150 ms between hours. I have "
                f"not yet separated the two, so I am not claiming either."
            )
            self.play(FadeOut(ring_b), FadeOut(ring_l), FadeOut(today), run_time=0.4)

        # ---- Step 4: where the five fixes landed --------------------------------
        marks = VGroup()
        for fix in DATA["top5"]:
            i = fix["marker"]
            if i is None:
                continue
            b = badge(fix["rank"], ACCENT_T).move_to([px(i), Y1 - 0.15, 0])
            tick = DashedLine(
                [px(i), Y1 - 0.35, 0],
                [px(i), py(PTS[i]["p95"]) + 0.12, 0],
                dash_length=0.05,
                stroke_color=ACCENT_T,
                stroke_width=1.2,
            )
            marks.add(VGroup(tick, b))
        chart.add(marks)
        self.play(LaggedStart(*[FadeIn(m, shift=DOWN * 0.1) for m in marks], lag_ratio=0.25), run_time=1.4)
        self.wait(2.0)
        self.hold(
            notes="Each number marks where one of the five biggest fixes first shows up. The next scene ranks them."
        )

        # ---- Step 5: the hero number --------------------------------------------
        drop = min(HEAD["drop_p50_pct"], HEAD["drop_p95_pct"]) // 5 * 5  # round down, never up
        hero_card = card(6.8, 3.0, fill=PANEL, stroke=ACCENT, r=R_PANEL).move_to([0, 0.2, 0])
        big = T(f"about {drop}% less waiting", 40, TEXT, SEMIBOLD)
        rows = VGroup(
            T(f"typical  {secs(HEAD['from']['p50'])} → {secs(HEAD['to']['p50'])}", 20, TYPICAL, MEDIUM),
            T(f"slow tail  {secs(HEAD['from']['p95'])} → {secs(HEAD['to']['p95'])}", 20, TAIL, MEDIUM),
        ).arrange(RIGHT, buff=0.6)
        caveat = fit_text_in(HEAD["caveat"], 6.3, 0.7, 14, MUTED, NORMAL, 2, ORIGIN)
        hero = VGroup(big, rows, caveat).arrange(DOWN, buff=0.35).move_to(hero_card)
        self.layer(chart)
        self.solid(VGroup(hero_card, hero))
        veil = Rectangle(width=W, height=Y1 - Y0 + 1.6, fill_color=BG, fill_opacity=0.82, stroke_width=0)
        veil.move_to([0, (Y0 + Y1) / 2 - 0.1, 0])
        self.layer(veil)
        self.play(FadeIn(veil), run_time=0.6)
        self.play(FadeIn(hero_card), FadeIn(big, scale=0.92), run_time=0.7)
        self.play(FadeIn(rows), FadeIn(caveat), run_time=0.6)
        self.solid(self.sowhat("Measured on one clock, every time, regressions included."))
        self.wait(4.0)
        self.hold(
            notes=f"Exact: typical down {HEAD['drop_p50_pct']}%, slow tail down {HEAD['drop_p95_pct']}%, from the "
            f"first production hour to the latest benchmark. Different traffic, so I say 'about'. If asked: from the "
            f"#264 baseline (2.2 s / 3.1 s, 56 turns) it is "
            f"{round(100 * (2220 - last['p50']) / 2220)}% less typical, {round(100 * (3110 - last['p95']) / 3110)}% less slow tail. The first probe measured 4.7 s on "
            f"its own client clock, which adds the network; I do not mix the two clocks."
        )
