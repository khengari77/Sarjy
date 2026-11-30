"""Scene 12: the slow tail by category, and the ideas that did not survive. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json

from common import *  # noqa: F403

DATA = HERE / "data"
CATS = json.loads((DATA / "categories.json").read_text())["rows"]
SLOW = json.loads((DATA / "slow.json").read_text())
CORR = json.loads((DATA / "correlations.json").read_text())["rows"]
TURNS = json.loads((DATA / "turns.json").read_text())["rows"]

PLAIN = {
    "chat": "chat",
    "ui_command": "settings by voice",
    "negative": "off-topic",
    "memory": "memory",
    "weather": "weather",
}
RIDGE_COLORS = {
    "chat": THINK,
    "ui_command": SPEAK,
    "negative": LEARN,
    "memory": REMEMBER,
    "weather": HEAR,
}
X0, X1 = 1200.0, 4250.0  # plotting window for first audio, ms
AX, BX = -4.05, 1.85  # matching screen x
RIDGE_H, RIDGE_GAP = 0.75, 0.70


def _x(ms: float) -> float:
    return AX + (ms - X0) / (X1 - X0) * (BX - AX)


def _kde(vals, xs, bw=170.0):
    return np.exp(-0.5 * ((xs[:, None] - vals[None, :]) / bw) ** 2).sum(1)


def _ridge(vals, base, color):
    xs = np.linspace(X0, X1, 240)
    d = _kde(vals, xs)
    d = d / d.max()
    sx = _x(xs)
    top = np.column_stack([sx, base + RIDGE_H * d, np.zeros_like(sx)])
    fill = VMobject(fill_color=color, fill_opacity=0.42, stroke_width=0)
    fill.set_points_as_corners(np.vstack([top, [[BX, base, 0], [AX, base, 0]]]))
    curve = VMobject(stroke_color=color, stroke_width=2.2)
    curve.set_points_as_corners(top)
    return VGroup(fill, curve)


def _tombstone(w=2.05, h=2.7, fill=PANEL, stroke=LINE):
    """A rectangle with an arched top and a flat bottom."""
    r = w / 2
    pts = [[-r, -h / 2, 0], [-r, h / 2 - r, 0]]
    for ang in np.linspace(np.pi, 0, 25):
        pts.append([r * np.cos(ang), h / 2 - r + r * np.sin(ang), 0])
    pts.append([r, -h / 2, 0])
    m = VMobject(fill_color=fill, fill_opacity=1, stroke_color=stroke, stroke_width=1.5)
    m.set_points_as_corners(pts)
    return m


def _mark(x, base, color, dashed=False):
    if dashed:
        return DashedLine(
            [x, base, 0],
            [x, base + 0.55, 0],
            dash_length=0.06,
            dashed_ratio=0.45,
            stroke_color=color,
            stroke_width=2,
        )
    return Line([x, base, 0], [x, base + 0.55, 0], stroke_color=color, stroke_width=2)


class S12TailGraveyard(Deck):
    NUM = None  # retired in the v2 flow (see SCENE_PLAN.md)
    ACT = "III · What changed since 19 Nov"
    TITLE = "The slow turns, and the ideas that did not work"
    LIT = ("Worker", "Providers")

    def build(self):
        self.begin_beat()
        self._base_slide_config = BaseSlideConfig(
            auto_next=True, notes="Thirteen turns are slow, and twelve of them are memory or weather."
        )
        tails = self.tail()
        self.wait(12.5)
        self.step(notes="Only the model first chunk moves; first audio tracks the model, not the edge gap.")

        bars = self.bars(tails)
        self.wait(12.0)
        self.hold(notes="Every rejected idea has a number; that is why the rest can be trusted.")

        self.play(FadeOut(bars), run_time=0.5)
        self.graveyard()
        self.wait(6.5)
        self.sowhat("Every rejected idea has a number; the rest can be trusted.")
        self.wait(4.5)

    # --- step 1: the tail -------------------------------------------------
    def tail(self):
        rows = {r["category"]: r for r in CATS}
        vals = {c: [t["ttfa"] for t in TURNS if t["category"] == c] for c in PLAIN}
        g = VGroup()

        axis = Line([AX, -2.0, 0], [BX, -2.0, 0], stroke_color=LINE, stroke_width=1.5)
        ticks = VGroup(axis)
        for ms in (1500, 2000, 2500, 3000, 3500, 4000):
            x = _x(ms)
            ticks.add(Line([x, -2.0, 0], [x, -2.08, 0], stroke_color=LINE, stroke_width=1.5))
            ticks.add(T(f"{ms}", 14, MUTED).move_to([x, -2.22, 0]))
        ticks.add(T("first audio (ms)", 14, MUTED).move_to([-1.1, -2.5, 0]))

        threshold = DashedLine(
            [_x(2587), -2.0, 0],
            [_x(2587), 1.98, 0],
            dash_length=0.08,
            dashed_ratio=0.35,
            stroke_color=MUTED,
            stroke_width=1.2,
        ).set_opacity(0.6)  # src: data/slow.json / meta["Slowest 10%"]
        t_lab = T("about 2.6 s", 14, MUTED).move_to([_x(2587), 2.1, 0])  # src: data/slow.json / meta["Slowest 10%"]

        ridges = VGroup()
        labels = VGroup()
        marks = VGroup()
        order = list(PLAIN)
        for i in range(len(order) - 1, -1, -1):
            c = order[i]
            base = -1.75 + i * RIDGE_GAP
            r = _ridge(np.array(vals[c]), base, RIDGE_COLORS[c])
            ridges.add(r)
            row = rows[c]
            lab = T(PLAIN[c], 17, TEXT, MEDIUM).move_to([-5.95, base + 0.08, 0], aligned_edge=LEFT)
            num = T(f"{row['p50'] / 1000:.1f} s typical · {row['p95'] / 1000:.1f} s slow", 14, MUTED).move_to(
                [-5.95, base - 0.14, 0], aligned_edge=LEFT
            )  # src: data/categories.json / p50, p95
            labels.add(VGroup(lab, num))
            marks.add(_mark(_x(row["p50"]), base, TEXT))  # src: data/categories.json / p50
            marks.add(_mark(_x(row["p95"]), base, BAD, dashed=True))  # src: data/categories.json / p95

        legend = VGroup(
            VGroup(
                Line(ORIGIN, RIGHT * 0.16, stroke_color=TEXT, stroke_width=2),
                T("typical (median)", 15, MUTED),
            ).arrange(RIGHT, buff=0.2),
            VGroup(
                DashedLine(ORIGIN, RIGHT * 0.16, dash_length=0.05, stroke_color=BAD, stroke_width=2),
                T("slow 1 in 20", 15, MUTED),
            ).arrange(RIGHT, buff=0.2),
        ).arrange(DOWN, buff=0.3, aligned_edge=LEFT)
        legend.move_to([3.1, -0.15, 0], aligned_edge=LEFT)

        call = card(3.3, 1.55)
        kick = T("THE SLOWEST 10%", 14, ACCENT_T, SEMIBOLD)
        body = T(
            "The slowest 10% of turns:\nmostly memory, some weather", 17, TEXT, MEDIUM
        )  # src: data/slow.json / meta["Slowest 10%"]
        call_txt = VGroup(kick, body).arrange(DOWN, buff=0.18, aligned_edge=LEFT)
        call_txt.move_to(call)
        callout = VGroup(call, call_txt).move_to([4.45, 1.25, 0])

        foot = T("ridge height: turns per bin, each scaled to its peak", 14, MUTED)
        foot.move_to([3.0, -1.15, 0], aligned_edge=LEFT)

        g.add(ticks, threshold, t_lab, ridges, labels, marks, legend, callout, foot)
        self.play(FadeIn(ticks), FadeIn(threshold), FadeIn(t_lab), run_time=0.5)
        self.play(LaggedStart(*[FadeIn(r, shift=RIGHT * 0.12) for r in ridges], lag_ratio=0.22), run_time=2.0)
        self.play(FadeIn(labels), Create(marks), run_time=0.8)
        self.play(FadeIn(legend), FadeIn(foot), run_time=0.5)
        self.play(FadeIn(callout, shift=UP * 0.15), run_time=0.6)
        return g

    # --- step 2: slowest 10% vs the rest ----------------------------------
    def bars(self, prev):
        self.play(FadeOut(prev), run_time=0.5)
        phases = [r for r in SLOW["rows"] if r["phase"] != "ttfa"]
        total = next(r for r in SLOW["rows"] if r["phase"] == "ttfa")
        corr = {r["metric"]: r["r"] for r in CORR}
        g = VGroup()

        x_left = -4.15
        scale = 3.55 / 780.0

        hi = RoundedRectangle(
            width=7.3,
            height=0.46,
            corner_radius=0.12,
            fill_color=ELEV,
            fill_opacity=0.65,
            stroke_color=ACCENT,
            stroke_width=1.2,
        ).move_to([-2.85, -0.13, 0])
        g.add(hi)

        rows_g = VGroup()
        for i, r in enumerate(phases):
            y = 1.55 - i * 0.42
            lab = T(r["label"], 16, TEXT, MEDIUM).move_to([-6.2, y, 0], aligned_edge=LEFT)
            slow_w = max(0.02, r["slowest_10pct"] * scale)
            rest_w = max(0.02, r["rest"] * scale)
            slow = RoundedRectangle(
                width=slow_w,
                height=0.12,
                corner_radius=0.05,
                fill_color=BAD,
                fill_opacity=1,
                stroke_width=0,
            ).move_to([x_left + slow_w / 2, y + 0.075, 0])
            rest = RoundedRectangle(
                width=rest_w,
                height=0.12,
                corner_radius=0.05,
                fill_color=MUTED,
                fill_opacity=1,
                stroke_width=0,
            ).move_to([x_left + rest_w / 2, y - 0.075, 0])
            vs = T(f"{int(round(r['slowest_10pct'] / 10) * 10)}", 14, BAD).next_to(slow, RIGHT, buff=0.1)
            vr = T(f"{int(round(r['rest'] / 10) * 10)}", 14, MUTED).next_to(rest, RIGHT, buff=0.1)
            rows_g.add(VGroup(lab, slow, rest, vs, vr))

        caption = VGroup(
            T("Slow turns use a tool:", 21, TEXT, MEDIUM),
            T("the model, not the plumbing.", 21, TEXT, MEDIUM),
        ).arrange(DOWN, buff=0.08, aligned_edge=LEFT)
        caption.move_to([1.5, 1.45, 0], aligned_edge=LEFT)
        note = T("correlation with first audio", 14, MUTED).move_to([1.5, 0.95, 0], aligned_edge=LEFT)

        def stat(label, value, color, x):
            box = card(2.1, 1.0, fill=PANEL)
            lab = T(label, 14, MUTED)
            val = T(value, 30, color, SEMIBOLD)
            VGroup(lab, val).arrange(DOWN, buff=0.1).move_to(box)
            return VGroup(box, lab, val).move_to([x, 0.3, 0])

        c1 = stat("Model first chunk", f"r = {corr['model_first_chunk']:.2f}", ACCENT_T, 2.55)
        c2 = stat("Edge gap", f"r = {corr['turn_start_outside_handler']:.2f}", MUTED, 4.85)

        whole = T(
            f"whole turn: {total['slowest_10pct'] / 1000:.1f} s vs {total['rest'] / 1000:.1f} s", 16, TEXT
        )  # src: data/slow.json / ttfa
        whole.move_to([1.5, -1.15, 0], aligned_edge=LEFT)
        whole_note = T("time to first audio", 14, MUTED).move_to([1.5, -1.45, 0], aligned_edge=LEFT)

        legend = VGroup(
            VGroup(
                RoundedRectangle(
                    width=0.3, height=0.12, corner_radius=0.05, fill_color=BAD, fill_opacity=1, stroke_width=0
                ),
                T("slowest 10%", 15, MUTED),
            ).arrange(RIGHT, buff=0.15),
            VGroup(
                RoundedRectangle(
                    width=0.3, height=0.12, corner_radius=0.05, fill_color=MUTED, fill_opacity=1, stroke_width=0
                ),
                T("the rest", 15, MUTED),
            ).arrange(RIGHT, buff=0.15),
        ).arrange(RIGHT, buff=0.6)
        legend.move_to([-2.5, -1.3, 0])

        g.add(rows_g, caption, note, c1, c2, whole, whole_note, legend)
        self.play(FadeIn(hi), FadeIn(rows_g, lag_ratio=0.12), run_time=1.8)
        self.play(FadeIn(caption, shift=UP * 0.1), FadeIn(note), run_time=0.6)
        self.play(FadeIn(c1, shift=UP * 0.1), FadeIn(c2, shift=UP * 0.1), run_time=0.6)
        self.play(FadeIn(whole), FadeIn(whole_note), FadeIn(legend), run_time=0.5)
        return g

    # --- step 3: the graveyard --------------------------------------------
    def graveyard(self):
        caption = T("Each idea died with a number", 24, TEXT, MEDIUM).move_to([0, 1.55, 0])
        ground = Line([-6.2, -1.7, 0], [6.2, -1.7, 0], stroke_color=LINE, stroke_width=2)
        self.play(FadeIn(caption), Create(ground), run_time=0.6)

        # src: research/07-latency-pr-audit.md / "Tried and did not help, reverted or rejected"
        ideas = [
            {  # #242/#252/#267/#272
                "idea": "Preemptive\ngeneration",
                "pr": "",
                "kill": "no gain,\nworse slow tail",
                "detail": "about half the turns split in two",
            },
            {  # #360
                "idea": "TTS\npre-warm",
                "pr": "",
                "kill": "reserve 0/0 ms",
                "detail": "over 250 turns",
            },
            {  # #300
                "idea": "Prompt\ncache",
                "pr": "",
                "kill": "no latency change",
                "detail": "at our prompt size",
            },
            {  # #359
                "idea": "Build request\nonce",
                "pr": "",
                "kill": "~10 ms",
                "detail": "reverted",
            },
            {  # #306/#307
                "idea": "Classify during\nturn start",
                "pr": "",
                "kill": "0-4 ms typical",
                "detail": "tail only",
            },
        ]
        xs = [-4.64, -2.32, 0.0, 2.32, 4.64]
        for x, it in zip(xs, ideas, strict=True):
            stone = _tombstone()
            txt = VGroup(
                T(it["idea"], 15, TEXT, MEDIUM).move_to([0, 0.42, 0]),
                T(it["pr"], 14, MUTED).move_to([0, 0.0, 0]),
                T(it["kill"], 14, BAD, MEDIUM).move_to([0, -0.45, 0]),
                T(it["detail"], 14, MUTED).move_to([0, -0.8, 0]),
            )
            group = VGroup(stone, txt).move_to([x, -3.6, 0])
            self.add(group)
            self.play(group.animate.move_to([x, -0.35, 0]), run_time=0.9, rate_func=smooth)
            self.wait(0.15)
