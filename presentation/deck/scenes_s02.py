"""Scene 6 (v3): the three things the reviewers asked for after 19 Nov. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json

from common import *  # noqa: F403

LAT = json.loads((HERE / "data" / "latency_v3.json").read_text())
FIRST = LAT["points"][0]  # src: latency_v3.json points[0] (worker_runs 11-24 06:00)

CARD_W, CARD_H, Y = 4.0, 3.35, 0.7
XS = (-4.3, 0.0, 4.3)

ASKS = (
    (
        "Fix the live deployment",
        "On 19 Nov sign-in failed during the demo, and fixing it took about ten minutes.",
        "answered in scene 7",
        ACCENT_T,
    ),
    (
        "Cut voice latency: pick the biggest wins",
        f"First audio took {FIRST['p50'] / 1000:.1f} s typically and {FIRST['p95'] / 1000:.1f} s "
        "on slow turns (first production record, 24 Nov).",
        "answered in scenes 8 to 10",
        HEAR,
    ),
    (
        "Go deeper, and know the code",
        "Show where the time goes, what was tried, and which code does it.",
        "code paths in scenes 2 to 4 and 10",
        LEARN,
    ),
)

ALSO = (
    "Also raised on 19 Nov, and fixed: invitation links that expired (#205) · a question before every fact (#277) · "
    "whether a casual sentence could trigger a command (#274) · a forgotten fact still showing in its chat (#194)"
)


def _ask(n, title, body, where, colour):
    box = card(CARD_W, CARD_H, fill=PANEL, stroke=colour, r=R_PANEL)
    box.set_stroke(colour, STROKE_THIN, opacity=0.8)
    left, top = box.get_left()[0], box.get_top()[1]
    b = badge(n, colour).move_to([left + 0.45, top - 0.45, 0])
    head = fit_text_in(title, CARD_W - 0.6, 0.75, 22, TEXT, SEMIBOLD, 2)
    head.move_to([left + 0.3, top - 0.85 - head.height / 2, 0], aligned_edge=LEFT)
    txt = fit_text_in(body, CARD_W - 0.6, 0.95, 16, MUTED, NORMAL, 3)
    txt.next_to(head, DOWN, buff=0.22, aligned_edge=LEFT)
    done = tag(where, GOOD, size=14)
    done.move_to([left + 0.3, box.get_bottom()[1] + 0.3, 0], aligned_edge=LEFT)
    return VGroup(box, b, head, txt, done)


class S02LastTime(Deck):
    NUM = 6
    ACT = "III · What you asked"
    TITLE = "After 19 November you asked for three things"
    LIT = ()

    def build(self):
        self.begin_beat()
        cards = [_ask(i + 1, *row).move_to([XS[i], Y, 0]) for i, row in enumerate(ASKS)]
        self.solid(*cards)
        for c in cards:
            self.play(FadeIn(c, shift=UP * 0.12), run_time=0.5)
            self.wait(1.2)
        self.wait(1.5)
        self.hold(
            notes="After the first presentation you asked for three things: fix the live deployment, cut latency "
            "with at least the two biggest improvements, and go deeper into the deep dive with real knowledge of "
            "the code. Last time sign-in failed live and you watched me fix it in a terminal; that does not "
            "happen any more. The rest of the talk answers these three in order."
        )

        also = fit_text_in(ALSO, W - 2.0, 0.6, 14, MUTED, NORMAL, 2, ORIGIN)
        also.move_to([0, -1.55, 0])
        self.solid(also)
        self.play(FadeIn(also, shift=UP * 0.1), run_time=0.5)
        self.solid(self.sowhat("Each ask gets a measured answer in the next scenes."))
        self.wait(3.0)
        self.hold(
            notes="Four smaller points from the review are fixed too: real accounts instead of invitation links, "
            "memory that saves and shows instead of asking every time, command scoring that ignores casual "
            "sentences, and forget that really forgets."
        )
