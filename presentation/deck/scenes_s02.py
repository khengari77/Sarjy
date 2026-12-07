"""Scene 2: what came up last time. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json
import os

from common import *  # noqa: F403

IMPR = json.loads((HERE / "data" / "improvement.json").read_text())
FIRST = IMPR["vs"]["first_record"]
TYPICAL = f"{FIRST['baseline_p50'] / 1000:.1f} s"  # src: improvement.json baseline_p50
SLOW = f"{FIRST['baseline_p95'] / 1000:.1f} s"  # src: improvement.json baseline_p95

CARD_W, CARD_H, PAD = 5.9, 1.62, 0.12
XS = (-3.15, 3.15)
YS = (1.7, 0.0, -1.7)
TOTAL_W = CARD_W - 2 * PAD

# One row per card: title, plain line, group, "fixed in" tag, source tag, group colour.
CARDS = (
    (
        "The demo link expired",
        "Shared invitation links broke the demo. Now real accounts.",
        "raised in review",
        "fixed in scene 10",
        "#205",
        ACCENT_T,
    ),
    (
        "It kept asking before remembering",
        "A question for every fact felt intrusive. Now it saves, shows, and lets you undo.",
        "raised in review",
        "fixed in scene 11",
        "#277",
        ACCENT_T,
    ),
    (
        "Could a casual sentence change my settings?",
        'A reviewer asked how "You\'re pushing me to my dark mode" avoids a false command.',
        "raised in review",
        "fixed in scene 10",
        "#274",
        ACCENT_T,
    ),
    (
        "Forget did not fully forget",
        "A forgotten fact could still show up in that chat.",
        "raised in review",
        "fixed in scene 10",
        "#194",
        ACCENT_T,
    ),
    (
        "Replies felt slow",
        f"First sound took {TYPICAL} typically and {SLOW} on the slow side (our own measurement).",
        "we found",
        "fixed in scene 12",
        "#264",
        HEAR,
    ),
    (
        "Silence when a call starts",
        "10 to 20 seconds before Sarjy spoke (our own measurement).",
        "we found",
        "fixed in scene 12",
        "#328",
        HEAR,
    ),
)


def _s02_card(number, row):
    title, body, group, fixed, source, color = row
    box = card(CARD_W, CARD_H, fill=PANEL)
    left, top = box.get_left()[0], box.get_top()[1]

    marker = badge(number, color).move_to([left + PAD + 0.17, top - PAD - 0.17, 0])
    head = T(title, 17, TEXT, SEMIBOLD)
    fit(head, w=4.32)
    head.move_to([left + 0.77, marker.get_center()[1], 0], aligned_edge=LEFT)
    src = T(source, 14, MUTED)
    src.move_to([box.get_right()[0] - PAD, marker.get_center()[1], 0], aligned_edge=RIGHT)

    line = fit_text_in(body, TOTAL_W, 0.42, size=14, max_lines=2)
    for part in line:
        part.align_to(line, LEFT)
    line.move_to([left + PAD, top - 0.55 - line.height / 2, 0], aligned_edge=LEFT)

    raised = chip(group, color, size=14)
    raised.move_to([left + PAD, box.get_bottom()[1] + PAD + raised.height / 2, 0], aligned_edge=LEFT)
    done = tag(fixed, GOOD, size=14)
    done.move_to([box.get_right()[0] - PAD, box.get_bottom()[1] + PAD + done.height / 2, 0], aligned_edge=RIGHT)

    return VGroup(box, marker, head, src, line, raised, done)


class S02LastTime(Deck):
    NUM = 6
    ACT = "III · What you asked"
    TITLE = "What came up last time"
    LIT = ()

    def _lint(self):
        if os.environ.get("SARJY_LAYOUT_CHECK"):
            lint_layout(self, getattr(self, "_solids", ()))

    def build(self):
        self.begin_beat()
        # Notes belong to the slide that starts after a cut; seed the first slide here.
        self._base_slide_config.notes = (
            "Six problems came up last time. Four were raised in review; two we found ourselves."
        )

        cards = VGroup()
        for i, row in enumerate(CARDS):
            cards.add(_s02_card(i + 1, row).move_to([XS[i % 2], YS[i // 2], 0]))
        self.solid(*cards)

        # ---------------------------------------------------------------- step 1
        for c in cards[:4]:
            self.play(FadeIn(c, shift=UP * 0.12), run_time=0.5)
            self.wait(1.1)
        self.wait(1.8)
        self._lint()
        self.step(
            notes="Four raised in review: the expired demo link, a question for every fact, "
            "false commands, and forget that leaked."
        )

        # ---------------------------------------------------------------- step 2
        for c in cards[4:]:
            self.play(FadeIn(c, shift=UP * 0.12), run_time=0.5)
            self.wait(1.6)
        self.wait(2.2)
        self._lint()
        self.step(notes="Two we found ourselves: slow replies and a silent start, both our own measurements.")

        # ---------------------------------------------------------------- step 3
        self.play(FadeOut(cards), run_time=0.6)
        panels = VGroup()
        for x, heading, nums, colour, outcome in (
            (-3.15, "Raised in review", (1, 2, 3, 4), CARDS[0][5], "addressed in scenes 10 and 11"),
            (3.15, "We found ourselves", (5, 6), CARDS[4][5], "addressed in scene 12"),
        ):
            box = card(CARD_W, 2.3, fill=PANEL, stroke=colour)
            head = T(heading, 22, colour, SEMIBOLD)
            marks = VGroup(*[badge(n, colour) for n in nums]).arrange(RIGHT, buff=0.3)
            done = T(outcome, 18, TEXT)
            body = VGroup(head, marks, done).arrange(DOWN, aligned_edge=LEFT, buff=0.3)
            body.move_to(box).align_to(box, LEFT).shift(RIGHT * 0.4)
            panels.add(VGroup(box, body).move_to([x, 0.5, 0]))
        note = T("the reviewer also asked for more depth on the design", 18, MUTED)
        note.move_to([0, -1.3, 0])
        self.solid(*panels, note)
        self.play(FadeIn(panels, shift=UP * 0.12), run_time=0.6)
        self.play(FadeIn(note, shift=UP * 0.1), run_time=0.5)
        self.wait(1.6)
        self.sowhat("Six problems. Most are fixed; here is how.")
        self.wait(3.0)
        self._lint()
