"""Scene 10: fixed - getting in, and trusting commands (problems 1, 3, 4). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

CARD_W, CARD_H = 5.4, 2.7
CONFIDENCE = 0.85  # src: task brief / scene 6 command check (small model must be at least 0.85 sure)

PROBLEMS = [
    {
        "n": 1,
        "src": "#205",
        "title": "The demo link expired",
        "before": ["A shared invitation link", "that could break mid-demo"],
        "after": ["Real accounts: sign up or sign in", "with email confirmation"],
        "sowhat": "Real accounts mean the demo no longer depends on one link.",
        "notes": "Problem 1: a shared link could break mid-demo. Now there are real accounts with email confirmation.",
    },
    {
        "n": 3,
        "src": "#274, #275",
        "title": "Could a casual sentence change my settings?",
        "before": ["“Forget the weather, tell me a joke”", "was taken as a forget command"],
        "after": [
            "A command must be the whole sentence",
            f"and the small model at least {CONFIDENCE} sure",
            "otherwise it is just conversation",
        ],
        "sowhat": "Only a clear, whole-sentence command can change anything.",
        "notes": "Problem 3: a casual sentence was read as a command. Now it must be the whole sentence and the small model at least 0.85 sure.",
    },
    {
        "n": 4,
        "src": "#194",
        "title": "Forget did not fully forget",
        "before": ["A forgotten fact could still", "show up in that same chat"],
        "after": [
            "Forgetting hides the fact everywhere",
            "tells you how many matched",
            "asks you to confirm; can be undone",
        ],
        "sowhat": "Forget now means forgotten, with a count, a confirm and undo.",
        "notes": "Problem 4: forget did not fully forget. Now it hides the fact everywhere, counts matches, asks to confirm and can be undone.",
    },
]


class N10FixedAccess(Deck):
    NUM = 10
    ACT = "III · 23 Nov to today"
    TITLE = "Fixed: getting in, and trusting commands"
    LIT = ("Browser", "API")

    def _pair(self, p):
        head_badge = badge(p["n"])
        head_text = T(p["title"], 26, TEXT, SEMIBOLD)
        head_tag = tag(f"problem {p['n']} ({p['src']})", MUTED, size=14)
        head = VGroup(head_badge, head_text, head_tag).arrange(RIGHT, buff=0.3)
        head.move_to([0, 1.85, 0])

        cards = []
        for kind, color, lines in (("before", ERROR, p["before"]), ("after", GOOD, p["after"])):
            box = card(CARD_W, CARD_H, fill=PANEL, stroke=color)
            label = chip(kind, color, size=14, pady=0.08)
            label.move_to(box.get_top() + DOWN * 0.45)
            body = VGroup(*[fit_text_in(s, CARD_W - 0.8, 0.4, size=18, max_lines=1) for s in lines])
            body.arrange(DOWN, buff=0.14)
            body.move_to(box.get_center() + DOWN * 0.3)
            cards.append(VGroup(box, label, body))
        cards[0].move_to([-3.6, -0.1, 0])
        cards[1].move_to([3.6, -0.1, 0])
        arrow = Arrow(cards[0].get_right(), cards[1].get_left(), buff=0.15, color=ACCENT_T, stroke_width=3)
        return head, cards[0], cards[1], arrow

    def build(self):
        self.begin_beat()
        self.mm.shift(UP * 0.25)
        prev = None
        for p in PROBLEMS:
            head, before, after, arrow = self._pair(p)
            self.solid(head, before, after, arrow)
            if prev is not None:
                self.play(FadeOut(prev), FadeOut(self.sw), run_time=0.6)
                self._solids = []
                self.solid(head, before, after, arrow)
            self.play(FadeIn(head, shift=DOWN * 0.1), run_time=0.5)
            self.play(FadeIn(before, shift=RIGHT * 0.1), run_time=0.6)
            self.wait(2.5)
            self.play(GrowArrow(arrow), FadeIn(after, shift=LEFT * 0.1), run_time=0.8)
            self.wait(3.0)
            sw = self.sowhat(p["sowhat"])
            self.solid(sw)
            self.wait(2.0)
            self.hold(notes=p["notes"])
            prev = VGroup(head, before, after, arrow)
