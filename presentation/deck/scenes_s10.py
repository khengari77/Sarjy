"""Scene 10: 118 measured turns as dots, then the latency history. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json
from pathlib import Path

from common import *

DATA = Path(__file__).parent / "data"


def _rows(name):
    return json.loads((DATA / name).read_text())["rows"]


TURN_ROWS = _rows("turns.json")  # src: data/turns.json rows[].ttfa
HIST_ROWS = _rows("histogram.json")  # src: data/histogram.json rows (250 ms bins)
REACH_ROWS = _rows("reach.json")  # src: data/reach.json rows[].share
PHASE_ROWS = _rows("phases.json")  # src: data/phases.json ttfa row
TIMELINE_ROWS = _rows("timeline.json")  # src: data/timeline.json rows
TTFA = next(r for r in PHASE_ROWS if r["metric"] == "ttfa")

# The history keeps four points: first record, #264 baseline, 25 Nov 08:00, 29 Nov scripted.
# src: data/timeline.json rows order 1, 2, 3, 5; SCENE_PLAN.md scene 10
TURNS_HISTORY = [r for r in TIMELINE_ROWS if r["order"] in (1, 2, 3, 5)]

# --- dot plot geometry ----------------------------------------------------
PX0, PX1 = -5.9, 1.6  # 1.0 s .. 4.5 s  (src: task axis; data/histogram.json range)
PT0, PT1 = 1.0, 4.5
BASE = -1.22
DOT_R = 0.042
DOT_STEP = 0.088

# --- slopegraph geometry --------------------------------------------------
SY0, SY_SCALE = -1.45, 0.88


def px(t):
    return PX0 + (t - PT0) / (PT1 - PT0) * (PX1 - PX0)


def py(ms):
    return SY0 + (ms / 1000.0 - 1.5) * SY_SCALE


def short_kind(kind):
    if "hourly" in kind:
        return "hourly bucket"
    if "scripted" in kind:
        return "scripted benchmark"
    return "production"


class S10Turns118(Deck):
    NUM = 10
    ACT = "III · What changed since 19 Nov"
    TITLE = "About 120 real turns, one dot each"  # src: data/turns.json (118 rows)
    LIT = ("Worker", "API")

    def build(self):
        self.begin_beat()
        # Notes belong to the slide that starts after a cut; seed the first slide here.
        self._base_slide_config.notes = (
            "Each of about 120 turns is one dot. Most land between 1.5 and 2.5 seconds, "
            "and the median sits in the tallest bin."
        )

        # ---------------------------------------------------------------- step 1
        # 118 dots, one per turn, falling into 250 ms bins.
        axis = Line([PX0, BASE, 0], [PX1, BASE, 0], stroke_color=LINE, stroke_width=2)
        ticks = VGroup()
        tick_labels = VGroup()
        for v in np.arange(PT0, PT1 + 0.01, 0.5):
            x = px(v)
            ticks.add(Line([x, BASE, 0], [x, BASE - 0.08, 0], stroke_color=LINE, stroke_width=1.5))
            tick_labels.add(T(f"{v:.1f}", 14, MUTED).move_to([x, BASE - 0.2, 0]))
        # src: data/histogram.json bin width (250 ms)
        axis_label = T("first-audio time (s, server clock) · 250 ms bins", 14, MUTED)
        axis_label.move_to([PX1, BASE - 0.5, 0], aligned_edge=RIGHT)
        chart = VGroup(axis, ticks, tick_labels, axis_label)

        # median bin from phases p50: 1.769 s sits in 1.75-2.0 s
        median_bin = next(b for b in HIST_ROWS if b["bin_from"] / 1000 <= TTFA["p50"] / 1000 < b["bin_to"] / 1000)
        median_mid = (median_bin["bin_from"] + median_bin["bin_to"]) / 2000
        bin_w = (median_bin["bin_to"] - median_bin["bin_from"]) / 1000 / (PT1 - PT0) * (PX1 - PX0)
        band = RoundedRectangle(
            width=bin_w * 0.92,
            height=3.26,
            corner_radius=0.06,
            fill_color=ACCENT_T,
            fill_opacity=0.0,
            stroke_color=ACCENT_T,
            stroke_opacity=0.0,
            stroke_width=1.5,
        ).move_to([px(median_mid), BASE + 3.26 / 2, 0])
        band.set_z_index(-2)

        counts = [0] * len(HIST_ROWS)
        dots = VGroup()
        starts, targets = [], []
        for row in TURN_ROWS:
            j = next(i for i, b in enumerate(HIST_ROWS) if b["bin_from"] <= row["ttfa"] < b["bin_to"])
            mid = (HIST_ROWS[j]["bin_from"] + HIST_ROWS[j]["bin_to"]) / 2000
            k = counts[j]
            counts[j] += 1
            target = np.array([px(mid), BASE + (k + 0.5) * DOT_STEP, 0])
            start = np.array([target[0], 2.35, 0])
            d = Circle(radius=DOT_R, fill_color=ACCENT_T, fill_opacity=0, stroke_width=0)
            d.move_to(start)
            dots.add(d)
            starts.append(start)
            targets.append(target)

        fall = ValueTracker(0.0)
        n = len(TURN_ROWS)
        fall_dur = 0.18

        def drop(group):
            t = fall.get_value()
            for i, d in enumerate(group):
                local = min(1.0, max(0.0, (t - i * (1 - fall_dur) / max(1, n - 1)) / fall_dur))
                u = local * local
                d.move_to([starts[i][0], starts[i][1] + (targets[i][1] - starts[i][1]) * u, 0])
                d.set_fill(opacity=min(1.0, local * 12))

        dots.add_updater(drop)

        self.add(band, chart, fall, dots)
        self.play(Create(axis), FadeIn(ticks), FadeIn(tick_labels), FadeIn(axis_label), run_time=0.9)
        self.play(fall.animate.set_value(1.0), run_time=4.8, rate_func=linear)
        dots.clear_updaters()
        for d, p in zip(dots, targets, strict=False):
            d.move_to(p)
            d.set_fill(opacity=1)
        median_label = T(f"median {TTFA['p50'] / 1000:.1f} s", 14, ACCENT_T, MEDIUM)
        median_label.move_to([px(median_mid), BASE - 0.5, 0])
        # src: data/turns.json meta (6 calls x 20 scripted turns); SCENE_PLAN.md scene 10 caption
        caption = T("scripted 6 calls x 20 turns; heavier on tool turns than real use", 15, MUTED)
        caption.move_to([PX0, -2.17, 0], aligned_edge=LEFT)

        self.wait(1.0)
        self.play(
            band.animate.set_fill(ACCENT_T, opacity=0.12).set_stroke(ACCENT_T, opacity=0.9),
            FadeIn(median_label),
            run_time=0.8,
        )
        self.play(FadeIn(caption, shift=UP * 0.1), run_time=0.5)
        self.wait(5.0)
        self.step(
            notes="Within 2 seconds we answer three quarters of turns. The typical turn is "
            "1.77 seconds and the slow 1 in 20 is 3.38."
        )

        # ---------------------------------------------------------------- step 2
        # Cumulative reach: five thresholds, from reach.json.
        reach_head = T("share answered within", 15, MUTED)
        reach_head.move_to([2.45, 1.72, 0], aligned_edge=LEFT)
        reach_rows = VGroup()
        for i, row in enumerate(REACH_ROWS):
            y = 1.30 - i * 0.32
            lab = T(f"{row['limit_ms'] / 1000:g} s", 15, MUTED)
            lab.move_to([2.45, y, 0], aligned_edge=LEFT)
            track = Line([3.25, y, 0], [5.65, y, 0], stroke_color=LINE, stroke_width=2.5)
            end = 3.25 + 2.4 * row["share"]
            fill = Line([3.25, y, 0], [end, y, 0], stroke_color=ACCENT_T, stroke_width=5)
            tick = Line([end, y - 0.09, 0], [end, y + 0.09, 0], stroke_color=TEXT, stroke_width=2)
            pct = T(f"{row['share'] * 100:.0f}%", 15, TEXT, SEMIBOLD)
            pct.move_to([6.05, y, 0], aligned_edge=RIGHT)
            reach_rows.add(VGroup(lab, track, fill, tick, pct))
        sep = Line([2.45, -0.25, 0], [6.05, -0.25, 0], stroke_color=LINE, stroke_width=1.2)

        p50_main = T(f"typical (median) {TTFA['p50'] / 1000:.1f} s", 17, TEXT, SEMIBOLD)
        p50_main.move_to([2.45, -0.52, 0], aligned_edge=LEFT)
        p50_ci = T(f"confidence range {TTFA['p50_lo'] / 1000:.1f}–{TTFA['p50_hi'] / 1000:.1f} s", 14, MUTED)
        p50_ci.move_to([2.45, -0.78, 0], aligned_edge=LEFT)
        p95_main = T(f"slow 1 in 20 {TTFA['p95'] / 1000:.1f} s", 17, TEXT, SEMIBOLD)
        p95_main.move_to([2.45, -1.15, 0], aligned_edge=LEFT)
        p95_ci = T(f"confidence range {TTFA['p95_lo'] / 1000:.1f}–{TTFA['p95_hi'] / 1000:.1f} s", 14, MUTED)
        p95_ci.move_to([2.45, -1.41, 0], aligned_edge=LEFT)
        plain_1 = T("typical = median;", 14, MUTED)
        plain_1.move_to([2.45, -1.80, 0], aligned_edge=LEFT)
        plain_2 = T("slow 1 in 20 = 95th percentile", 14, MUTED)
        plain_2.move_to([2.45, -2.03, 0], aligned_edge=LEFT)
        plain = VGroup(plain_1, plain_2)
        readout = VGroup(reach_head, reach_rows, sep, p50_main, p50_ci, p95_main, p95_ci, plain)

        self.play(FadeIn(reach_head), Create(sep), run_time=0.5)
        for r in reach_rows:
            self.play(FadeIn(r, shift=RIGHT * 0.08), run_time=0.35)
            self.wait(0.45)
        self.wait(0.8)
        self.play(FadeIn(p50_main, shift=UP * 0.08), FadeIn(p50_ci), run_time=0.6)
        self.play(FadeIn(p95_main, shift=UP * 0.08), FadeIn(p95_ci), run_time=0.6)
        self.wait(1.2)
        self.play(FadeIn(plain, shift=UP * 0.08), run_time=0.6)
        self.wait(0.8)

        # Aim lines: the owner's personal aims, muted and dotted, never a pass/fail mark.
        # src: SCENE_PLAN.md rule 3 and scene 10 (aim p50 1.5 s, p95 2.5 s)
        aim_1 = DashedLine(
            [px(1.5), BASE, 0],
            [px(1.5), 2.0, 0],
            dash_length=0.08,
            dashed_ratio=0.5,
            stroke_color=MUTED,
            stroke_width=2,
        )
        aim_2 = DashedLine(
            [px(2.5), BASE, 0],
            [px(2.5), 2.0, 0],
            dash_length=0.08,
            dashed_ratio=0.5,
            stroke_color=MUTED,
            stroke_width=2,
        )
        aim_1_label = T("our aim 1.5 s", 14, MUTED)
        aim_1_label.move_to([px(1.5), 2.1, 0])
        aim_2_label = T("our aim 2.5 s", 14, MUTED)
        aim_2_label.move_to([px(2.5), 2.1, 0])
        aims = VGroup(aim_1, aim_2, aim_1_label, aim_2_label)
        self.play(Create(aim_1), Create(aim_2), FadeIn(aim_1_label), FadeIn(aim_2_label), run_time=1.2)
        self.wait(4.5)
        self.step(
            notes="The median has come down since the first record; the slow tail is still "
            "3.38 seconds. Only the typical time is comparable across these rows."
        )

        # ---------------------------------------------------------------- step 3
        # Slopegraph of the history: typical and slow 1 in 20.
        self.play(
            FadeOut(
                VGroup(
                    chart,
                    dots,
                    band,
                    median_label,
                    caption,
                    readout,
                    aims,
                )
            ),
            run_time=0.9,
        )

        cols = [-3.8, -1.1, 1.6, 4.3]
        s_axis = Line([-4.9, -1.45, 0], [6.1, -1.45, 0], stroke_color=LINE, stroke_width=1.8)
        grid = VGroup()
        grid_labels = VGroup()
        for v in (2, 3, 4, 5):
            y = py(v * 1000)
            grid.add(Line([-4.8, y, 0], [6.1, y, 0], stroke_color=LINE, stroke_width=1.1))
            grid_labels.add(T(f"{v} s", 14, MUTED).move_to([-5.0, y, 0], aligned_edge=RIGHT))
        x_labels = VGroup()
        chips = VGroup()
        for x, row in zip(cols, TURNS_HISTORY, strict=False):
            x_labels.add(T(row["label"], 14, MUTED).move_to([x, -1.63, 0]))
            chips.add(chip(short_kind(row["kind"]), MUTED, size=14, padx=0.2, pady=0.08))
            chips[-1].move_to([x, -2.04, 0])

        p50_pts = [np.array([x, py(r["p50"]), 0]) for x, r in zip(cols, TURNS_HISTORY, strict=False)]
        p95_pts = [np.array([x, py(r["p95"]), 0]) for x, r in zip(cols, TURNS_HISTORY, strict=False)]
        p50_segs = VGroup(
            *[Line(a, b, stroke_color=ACCENT_T, stroke_width=3) for a, b in zip(p50_pts, p50_pts[1:], strict=False)]
        )
        p95_segs = VGroup(
            *[Line(a, b, stroke_color=MUTED, stroke_width=3) for a, b in zip(p95_pts, p95_pts[1:], strict=False)]
        )
        p50_dots = VGroup(
            *[Circle(radius=0.08, fill_color=ACCENT_T, fill_opacity=1, stroke_width=0).move_to(p) for p in p50_pts]
        )
        p95_dots = VGroup(
            *[Circle(radius=0.08, fill_color=MUTED, fill_opacity=1, stroke_width=0).move_to(p) for p in p95_pts]
        )

        values = VGroup()
        for x, row in zip(cols, TURNS_HISTORY, strict=False):
            v50 = T(f"{row['p50'] / 1000:.1f} s", 14, ACCENT_T, MEDIUM)
            v50.move_to([x - 0.14, py(row["p50"]) + 0.24, 0], aligned_edge=RIGHT)
            v95 = T(f"{row['p95'] / 1000:.1f} s", 14, MUTED)
            v95.move_to([x - 0.14, py(row["p95"]) - 0.2, 0], aligned_edge=RIGHT)
            values.add(v50, v95)

        p50_label = T("typical (median)", 15, ACCENT_T, MEDIUM)
        p50_label.move_to([4.6, py(TURNS_HISTORY[-1]["p50"]), 0], aligned_edge=LEFT)
        p95_label = T("slow 1 in 20", 15, MUTED, MEDIUM)
        p95_label.move_to([4.6, py(TURNS_HISTORY[-1]["p95"]), 0], aligned_edge=LEFT)
        caveat = T("compare the typical time only", 14, MUTED)
        caveat.move_to([6.1, 2.18, 0], aligned_edge=RIGHT)

        self.play(
            Create(s_axis),
            LaggedStart(*[Create(g) for g in grid], lag_ratio=0.15),
            FadeIn(grid_labels),
            FadeIn(x_labels),
            run_time=1.0,
        )
        self.play(LaggedStart(*[Create(s) for s in p50_segs], lag_ratio=0.3), run_time=1.1)
        self.play(LaggedStart(*[Create(s) for s in p95_segs], lag_ratio=0.3), run_time=1.1)
        self.play(FadeIn(p50_dots), FadeIn(p95_dots), FadeIn(values), run_time=0.8)
        self.play(FadeIn(p50_label), FadeIn(p95_label), run_time=0.5)
        self.play(
            LaggedStart(*[FadeIn(c, shift=UP * 0.08) for c in chips], lag_ratio=0.2),
            run_time=1.2,
        )
        self.play(FadeIn(caveat), run_time=0.6)
        self.wait(7.4)

        self.hold(
            notes="Typical wait down 44 percent since the first production bucket; the slow tail is down 36 percent against that bucket."
        )

        # ---------------------------------------------------------------- step 4: how much faster
        # src: data/improvement.json display (first production bucket is the baseline; rounded)
        keep = {id(m) for m in (*self.header, *self.foot, *getattr(self, "mm", []))}
        gone = [m for m in self.mobjects if id(m) not in keep]
        self.play(*[FadeOut(m) for m in gone], run_time=0.6)
        imp = json.loads((HERE / "data" / "improvement.json").read_text())["display"]

        def tile(pct, label, before, after, color, x):
            big = T(f"-{pct}%", 96, color, SEMIBOLD)
            lab = T(label, 22, TEXT, MEDIUM)
            rng = T(f"{before}  →  {after}", 26, MUTED)
            g = VGroup(big, lab, rng).arrange(DOWN, buff=0.28)
            box = card(5.2, g.height + 0.8, fill=PANEL, stroke=color)
            return VGroup(box, g.move_to(box)).move_to([x, 0.35, 0])

        t1 = tile(
            imp["typical_faster_pct"],
            "typical wait to first sound",
            imp["typical_before"],
            imp["typical_now"],
            ACCENT_T,
            -3.1,
        )
        t2 = tile(imp["slow_lower_pct"], "the slow tail (1 in 20)", imp["slow_before"], imp["slow_now"], SPEAK, 3.1)
        chip_note = chip(
            "baseline: first production bucket on 24 Nov (about 8 turns) · now: a scripted run of about 120 turns",
            MUTED,
            size=14,
        )
        chip_note.move_to([0, -1.75, 0])
        self.play(FadeIn(t1, shift=UP * 0.3), run_time=0.8)
        self.play(FadeIn(t2, shift=UP * 0.3), run_time=0.8)
        self.play(FadeIn(chip_note), run_time=0.5)
        self.wait(3.0)
        self.sowhat("Typical wait down 44%; one turn in twenty still waits about 3.4 s.")
