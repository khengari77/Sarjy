"""Scene 10 (v3): the five latency fixes that mattered most, ranked. See ../SCENE_PLAN.md section 6."""

# ruff: noqa: F403, F405

import json
from pathlib import Path

from common import *  # noqa: F403

DATA = json.loads((Path(__file__).parent / "data" / "latency_v3.json").read_text())
TOP5 = DATA["top5"]

ROW_H, Y_TOP = 0.82, 2.0
X_BADGE, X_LEFT, X_MID, X_EV, X_RIGHT = -6.25, -5.85, -1.05, 2.45, 2.8
LEFT_W, MID_W, RIGHT_W = 4.55, 3.2, 3.75


def r10(ms):
    return int(round(ms / 10.0) * 10)


def fmt_ms(ms):
    return f"{r10(ms):,} ms"


def deltas(fix):
    """On-screen change(s), rounded to 10 ms; steps are shown one after the other, never summed."""
    if "steps" in fix:
        parts = [f"−{r10(s['before'] - s['after'])} ms" for s in fix["steps"]]
        return ", then ".join(parts)
    return f"−{r10(fix['before'] - fix['after'])} ms"


def detail(fix):
    if "steps" in fix:
        n = len(fix["steps"])
        return f"{fix['metric']}, {'two measured steps' if n == 2 else 'one measured step'}"
    return f"{fix['metric']}: {fmt_ms(fix['before'])} → {fmt_ms(fix['after'])}"


def exact(fix):
    if "steps" in fix:
        return "; ".join(f"{s['before']:,} → {s['after']:,} ms ({s['src']})" for s in fix["steps"])
    return f"{fix['before']:,} → {fix['after']:,} ms ({fix['src']})"


def _row(fix, y):
    b = badge(fix["rank"], ACCENT_T).move_to([X_BADGE, y, 0])
    title = T(fix["title"], 18, TEXT, SEMIBOLD)
    fit(title, w=LEFT_W)
    mech = fit_text_in(fix["mechanism"], LEFT_W, 0.26, 14, MUTED, NORMAL, 1)
    left = VGroup(title, mech).arrange(DOWN, buff=0.08, aligned_edge=LEFT)
    left.move_to([X_LEFT + left.width / 2, y, 0])
    d = T(deltas(fix), 20, GOOD, SEMIBOLD)
    fit(d, w=MID_W)
    m = fit_text_in(detail(fix), MID_W, 0.26, 14, MUTED, NORMAL, 1)
    mid = VGroup(d, m).arrange(DOWN, buff=0.08, aligned_edge=LEFT)
    mid.move_to([X_MID + mid.width / 2, y, 0])
    ev = evidence_mark(fix["evidence"]).move_to([X_EV, y, 0])
    code = T(fix["code"], 14, ACCENT_T)
    fit(code, w=RIGHT_W)
    prs = T(fix["prs"], 14, MUTED)
    right = VGroup(code, prs).arrange(DOWN, buff=0.08, aligned_edge=LEFT)
    right.move_to([X_RIGHT + right.width / 2, y, 0])
    rule = Line(
        [X_BADGE - 0.25, y - ROW_H / 2, 0],
        [X_RIGHT + RIGHT_W, y - ROW_H / 2, 0],
        stroke_color=LINE,
        stroke_width=1,
        stroke_opacity=0.6,
    )
    return VGroup(b, left, mid, ev, right), rule


class V10TopFive(Deck):
    NUM = 10
    ACT = "IV · Deep dive: latency"
    TITLE = "The five fixes that mattered most"
    LIT = ("Worker", "API", "Database", "Providers")

    def build(self):
        self.begin_beat()
        heads = VGroup(
            T("fix", 14, MUTED).move_to([X_LEFT, Y_TOP + 0.55, 0], aligned_edge=LEFT),
            T("measured change", 14, MUTED).move_to([X_MID, Y_TOP + 0.55, 0], aligned_edge=LEFT),
            T("code", 14, MUTED).move_to([X_RIGHT, Y_TOP + 0.55, 0], aligned_edge=LEFT),
        )
        legend = VGroup(
            evidence_mark("A", 14).scale(0.8),
            T("measured before and after", 14, MUTED),
            evidence_mark("B", 14).scale(0.8),
            T("measured baseline, saving inferred", 14, MUTED),
            T("· changes are never added together", 14, MUTED),
        ).arrange(RIGHT, buff=0.14)
        legend.move_to([0, Y_TOP - 5 * ROW_H - 0.05, 0])
        self.solid(heads, legend)
        self.play(FadeIn(heads), FadeIn(legend), run_time=0.5)

        notes = {
            1: "The model used to wait for the API to compile the context (turn/start, 400-750 ms). Now the worker "
            "predicts the context, starts the model at once, and checks the guess when the real context lands. "
            "In shadow mode the prediction was exact on 220 of 220 eligible turns before it went live.",
            2: "VAD silence before end of turn went from 0.55 s to 0.30 s. That cut is paid on every single turn. "
            "Turn detection still waits up to 1.2 s for a hesitant speaker; 1.0 s cut people off, so it went back.",
            3: "Deepgram's EU host, then the database moved to the Netherlands next to the app. Each hop now sits in "
            "the same region, which mostly helps the slow tail.",
            4: "Turn start went from 12 database statements to 3, and the model stopped waiting for the budget "
            "reservation (about 250 ms before). Evidence B: the stage fell from 800 to 580 ms, but several "
            "changes overlap, so no single PR gets the credit.",
            5: "An automatic memory save used to run inside the turn: about 74 database round trips plus an "
            "embedding, 3.7 to 10.5 s. Now Sarjy answers first and saves after, with a fixed spoken line.",
        }
        rows = []
        for i, fix in enumerate(TOP5):
            row, rule = _row(fix, Y_TOP - i * ROW_H)
            self.solid(row)
            rows.append((row, rule))

        # Reveal from 5 to 1, so the biggest fix lands last.
        for row, rule in reversed(rows):
            fix = TOP5[rows.index((row, rule))]
            self.play(FadeIn(row, shift=RIGHT * 0.12), Create(rule), run_time=0.6)
            self.wait(1.5)
            self.hold(notes=f"#{fix['rank']} {fix['title']}. {notes[fix['rank']]} Exact: {exact(fix)}.")

        self.solid(self.sowhat("Two fixes hide the wait; three remove it."))
        self.wait(4.0)
        self.hold(
            notes="Ranked by measured effect on the stage each change targets. I never add these up: they overlap, "
            "and the timeline on the previous slide is the only total I claim."
        )
