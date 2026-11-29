"""Scene 2: what went wrong last time (Act I). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

CARD_W, CARD_H, CX = 6.3, 0.48, 2.9


def _s02_stamp(label):
    t = T(label, 15, BAD, SEMIBOLD)
    box = RoundedRectangle(
        width=max(0.9, t.width + 0.32),
        height=0.36,
        corner_radius=0.1,
        fill_color=BAD,
        fill_opacity=0.1,
        stroke_color=BAD,
        stroke_width=1.4,
    )
    t.move_to(box)
    return VGroup(box, t).rotate(-4 * DEGREES)


def _s02_group_label(text, y):
    bar = Rectangle(width=0.42, height=0.045, fill_color=ACCENT, fill_opacity=1, stroke_width=0)
    t = T(text, 15, ACCENT_T, SEMIBOLD)
    g = VGroup(bar, t).arrange(RIGHT, buff=0.18)
    g.move_to([CX - CARD_W / 2 + g.width / 2, y, 0])
    return g


def _s02_row(text, number, y, tail=None):
    bg = card(CARD_W, CARD_H, fill=ELEV).move_to([CX, y, 0])
    lab = T(text, 15, TEXT, MEDIUM).next_to(bg.get_left(), RIGHT, buff=0.34)
    row = VGroup(bg, lab)
    if tail:
        row.add(T(tail, 14, MUTED).next_to(lab, RIGHT, buff=0.16))
    stamp = _s02_stamp(number)
    stamp.move_to([bg.get_right()[0] - 0.16 - stamp.width / 2, y, 0])
    return row, stamp


class S02LastTime(Deck):
    NUM = 2
    ACT = "I · Where we were"
    TITLE = "What went wrong last time"
    LIT = ()

    def _s02_frame(self):
        outer = card(3.95, 3.9, fill=ELEV, opacity=0.55).move_to([-4.35, 0, 0])
        outer.set_stroke(opacity=0.45)
        screen = card(3.15, 1.55, fill=PANEL, opacity=0.75, r=0.14).move_to([-4.35, 0.62, 0])
        bars = VGroup()
        for w, y in ((1.5, 0.95), (1.15, 0.7), (0.8, 0.45)):
            bars.add(
                Rectangle(width=w, height=0.06, fill_color=MUTED, fill_opacity=0.3, stroke_width=0).move_to(
                    [-5.5 + w / 2, y, 0]
                )
            )
        play = Triangle(radius=0.2, fill_color=MUTED, fill_opacity=0.45, stroke_width=0)
        play.rotate(-90 * DEGREES).move_to([-3.45, 0.62, 0])
        label = T("the previous presentation", 15, MUTED).move_to([-4.5, -0.52, 0])
        return VGroup(outer, screen, bars, play, label)

    def _s02_card(self, text, number, y, tail=None):
        row, stamp = _s02_row(text, number, y, tail)
        row.shift(RIGHT * 7)
        self.play(row.animate.shift(LEFT * 7), run_time=0.55, rate_func=smooth)
        self.play(FadeIn(stamp, scale=2.0), run_time=0.35)
        self.wait(1.7)
        self.problems.add(row, stamp)

    def build(self):
        self.begin_beat()
        self._base_slide_config.notes = (
            "Last time the reviewers and the owner hit four problems: getting in, too many memory questions, "
            "forget leaking, commands firing on the wrong words."
        )
        self.problems = VGroup()

        # Step 1: the previous talk, dim on the left; four problems from review.
        self.frame_group = self._s02_frame()
        head_a = _s02_group_label("raised in review / by the owner", 2.42)
        self.problems.add(head_a)
        self.play(FadeIn(self.frame_group, shift=RIGHT * 0.2), run_time=0.7)
        self.play(FadeIn(head_a, shift=LEFT * 0.2), run_time=0.5)
        self.wait(1.0)
        # src: research/01-previous-problems.md lines 6-9
        self._s02_card("Tokens and invitation links expired", "#205", 1.98)
        self._s02_card("A memory question for every fact", "#277", 1.41)
        self._s02_card('"forget" spoke the fact back', "#194", 0.84)
        self._s02_card("Commands fired on unrelated speech", "#274", 0.27)
        self.wait(3.6)
        self.hold(
            notes="Our own audit added latency and the silent cold start. The bigger failure was clarity: we showed the app, not the machine."
        )

        # Step 2: our own audit, then the failure that mattered most.
        head_b = _s02_group_label("our own audit", -0.33)
        self.play(FadeIn(head_b, shift=LEFT * 0.2), run_time=0.5)
        # src: deck/data/improvement.json display (first production bucket, rounded); research/01 (10-20 s cold start)
        self._s02_card("First sound: 3.2 s typical, 5.2 s slow", "#264", -0.82, "the baseline")
        self._s02_card("Silent cold start, 10-20 s", "#328-#331", -1.39)

        clarity = card(3.95, 0.9, fill=PANEL, stroke=ACCENT).move_to([-4.35, -1.2, 0])
        line = T("We showed the app, not the machine", 17, TEXT, MEDIUM).move_to([-4.4, -1.25, 0])
        owner = chip("owner", MUTED, size=14).move_to([-2.78, -0.76, 0])
        self.play(FadeIn(clarity, shift=UP * 0.25), run_time=0.6)
        self.play(FadeIn(line), FadeIn(owner, scale=1.5), run_time=0.5)
        self.problems.add(head_b)
        self.wait(4.5)
        self.hold(notes="A week of work since. This is the story of it.")

        # Step 3: the week that followed (no pull-request count, by the owner's direction).
        l1 = T("A week of work since", 52, TEXT, SEMIBOLD).move_to([0, 0.35, 0])
        l2 = T("this is the story of it", 26, MUTED).move_to([0, -0.5, 0])
        self.play(
            FadeOut(self.frame_group),
            FadeOut(self.problems),
            FadeOut(clarity),
            FadeOut(line),
            FadeOut(owner),
            run_time=0.8,
        )
        self.play(FadeIn(l1, shift=UP * 0.2), run_time=0.7)
        self.play(FadeIn(l2, shift=UP * 0.1), run_time=0.5)
        self.wait(2.5)
        self.sowhat("Last time we showed the app. This time, the machine first.")
        self.wait(3.0)
