"""Act I and II scenes (1-5). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403


class S01Pause(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "I · Where we were"
    TITLE = "The silence after you speak"

    def build(self):
        orb = self.make_orb(3.6).move_to([0, 0.55, 0])
        wave, set_level = waveform(width=7.0, height=1.3)
        wave.move_to([0, -2.0, 0])
        you = chip("You", HEAR).next_to(wave, LEFT, buff=0.5)
        self.play(FadeIn(orb, scale=0.9), FadeIn(wave), FadeIn(you), run_time=0.9)
        self.begin_beat()

        # you speak
        orb.to("listening")
        set_level(1.0)
        self.wait(2.4)
        set_level(0.0)
        orb.to("thinking")

        # the silence, in real time
        clock = ValueTracker(0.0)
        number = ticker(clock, lambda v: f"{v:.1f} s", 66, pos=[0, -2.0, 0])
        label = T("the silence you feel", 18, MUTED).move_to([0, -2.75, 0])
        bar_bg = RoundedRectangle(
            width=7.0, height=0.12, corner_radius=0.06, fill_color=ELEV, fill_opacity=1, stroke_width=0
        ).move_to([0, -3.15, 0])
        bar = always_redraw(
            lambda: (
                RoundedRectangle(
                    width=max(0.01, 7.0 * clock.get_value() / 2.4),
                    height=0.12,
                    corner_radius=0.06,
                    fill_color=ACCENT,
                    fill_opacity=1,
                    stroke_width=0,
                )
                .align_to(bar_bg, LEFT)
                .move_to([bar_bg.get_left()[0] + max(0.01, 7.0 * clock.get_value() / 2.4) / 2, -3.15, 0])
            )
        )
        self.play(FadeOut(wave, you), FadeIn(label, bar_bg), run_time=0.4)
        self.add(number, bar)
        self.play(clock.animate.set_value(1.769), run_time=1.769, rate_func=linear)
        # first sound
        orb.to("speaking")
        rings = VGroup(*[Circle(radius=1.9, stroke_color=SPEAK, stroke_width=3).move_to(orb) for _ in range(3)])
        self.play(
            *[
                r.animate(rate_func=linear, run_time=1.2, lag_ratio=0).scale(1.0 + 0.45 * (i + 1)).set_stroke(opacity=0)
                for i, r in enumerate(rings)
            ],
            run_time=1.2,
        )
        note = T("typical wait to first sound (median, server clock)", 18, MUTED).move_to([0, -2.75, 0])
        self.play(Transform(label, note), run_time=0.4)
        self.wait(0.8)
        self.hold()

        # title
        self.play(
            FadeOut(number, bar, bar_bg, label, self.header),
            orb.animate.scale(0.62).move_to([4.2, 0.2, 0]),
            run_time=0.8,
        )
        title = T("Where the pause goes", 60, TEXT, SEMIBOLD)
        sub = T("A voice assistant you can see inside", 26, MUTED)
        VGroup(title, sub).arrange(DOWN, buff=0.35, aligned_edge=LEFT).move_to([-1.2, 0.2, 0])
        self.play(FadeIn(title, shift=UP * 0.25), run_time=0.7)
        self.play(FadeIn(sub, shift=UP * 0.15), run_time=0.6)
        orb.to("idle")
        self.wait(1.0)
