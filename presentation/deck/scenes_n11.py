"""Scene 11b: fixed, it asks less and you can undo (problem 2, #277). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403


def _flow(labels, color, y, x0, gap=0.55, size=16):
    chips = VGroup(*[chip(s, color, size=size) for s in labels]).arrange(RIGHT, buff=gap)
    chips.move_to([x0, y, 0], aligned_edge=LEFT)
    arrows = VGroup(
        *[
            Arrow(
                a.get_right(),
                b.get_left(),
                buff=0.06,
                color=MUTED,
                stroke_width=2.5,
                max_tip_length_to_length_ratio=0.5,
            )
            for a, b in zip(chips[:-1], chips[1:], strict=False)
        ]
    )
    return chips, arrows


class N11FixedAsking(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "III · 23 Nov to today"
    TITLE = "Fixed: it asks less, and you can undo"
    LIT = ("API", "Database")

    def build(self):
        self.begin_beat()

        # step 1: before
        before = tag("Before", MUTED)
        before.move_to([-5.6, 2.1, 0])
        chips, arrows = _flow(
            ["You say a fact", "Sarjy asks: remember that?", "You answer yes", "Saved"],
            HEAR,
            0.8,
            -6.3,
            gap=0.5,
        )
        notes_all = T("interrupts the conversation", 14, MUTED)
        brace = Line(
            chips[1].get_left() + DOWN * 0.45, chips[2].get_right() + DOWN * 0.45, stroke_color=BAD, stroke_width=2.5
        )
        notes_all.next_to(brace, DOWN, buff=0.15)
        notes_all.set_x(brace.get_center()[0])
        self.solid(before, chips, notes_all, brace)
        self.layer(arrows)
        self.play(
            FadeIn(before), LaggedStart(*[FadeIn(c, shift=RIGHT * 0.2) for c in chips], lag_ratio=0.25), run_time=1.6
        )
        self.play(FadeIn(arrows), Create(brace), FadeIn(notes_all), run_time=0.8)
        self.sowhat("It stopped you to ask, every time.")
        self.hold(notes="Problem 2: every fact triggered a question, which broke the flow of talking.")

        # step 2: after
        self.play(FadeOut(VGroup(before, chips, arrows, brace, notes_all, self.sw)), run_time=0.6)
        after = tag("After", GOOD)
        flow, arr2 = _flow(["You say a fact", "Saved at once", "Remembered + Undo"], GOOD, 1.7, -6.3, gap=0.5)
        after.next_to(flow, UP, buff=0.3, aligned_edge=LEFT)
        rows = VGroup(
            fit_text_in("Still asks first, once, for: someone else's details, health, money", 6.6, 0.7, 16, MUTED),
            fit_text_in("Never saves: passwords", 6.6, 0.5, 16, MUTED),
        ).arrange(DOWN, buff=0.25, aligned_edge=LEFT)
        rows.move_to([-6.3, 0.0, 0], aligned_edge=LEFT)
        rows_card = card(7.0, rows.height + 0.4, fill=PANEL)
        rows_card.move_to([-6.3 + 3.5 - 0.0, rows.get_center()[1], 0])
        rows.move_to(rows_card)
        rowcard = VGroup(rows_card, rows)
        default = chip("Automatic is now the default", ACCENT_T)
        default.move_to([-6.3 + 3.5, -1.15, 0])
        img = ImageMobject("assets/app/small_toast.jpg")
        img.scale_to_fit_width(4.3)
        frame = card(img.width + 0.2, img.height + 0.2, fill=PANEL, stroke=LINE, r=R_PANEL)
        frame.move_to([4.2, 0.3, 0])
        img.move_to(frame)
        pic = Group(frame, img)
        self.solid(after, flow, rowcard, default, pic)
        self.layer(arr2)
        self.play(
            FadeIn(after), LaggedStart(*[FadeIn(c, shift=RIGHT * 0.2) for c in flow], lag_ratio=0.25), run_time=1.4
        )
        self.play(FadeIn(arr2), FadeIn(pic), run_time=0.8)
        self.play(FadeIn(rowcard), FadeIn(default), run_time=0.8)
        self.sowhat("Act, show, undo: asking is the exception now.")
        self.hold(
            notes="Facts are saved at once, a note with Undo shows for a few seconds; only sensitive cases ask first."
        )
