"""Scene 1: Meet Sarjy (what the app is, in one minute). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *

CARDS = (
    ("Talk to it", "Speak naturally, and interrupt it any time.", HEAR),
    ("It remembers", "Facts about you, kept across conversations.", REMEMBER),
    ("You stay in control", "See every memory; hide, undo or delete it.", LEARN),
)


class N01Meet(Deck):
    NUM = 1
    ACT = "I · The app"
    TITLE = "Meet Sarjy"
    LIT = ()

    def build(self):
        self.begin_beat()

        # --- step 1: the orb, the name, the promise -------------------------------
        orb = self.make_orb(3.2, "idle").move_to([-3.9, 0.2, 0])
        name = T("Sarjy", 72, TEXT, SEMIBOLD).move_to([-1.3, 0.75, 0], aligned_edge=LEFT)
        promise = fit_text_in(
            "A voice assistant that remembers you, and shows you exactly what it remembers.",
            6.4,
            1.3,
            size=24,
            color=MUTED,
            max_lines=3,
        )
        promise.next_to(name, DOWN, buff=0.3, aligned_edge=LEFT)
        self.play(FadeIn(orb, scale=0.9), run_time=0.9)
        self.play(FadeIn(name, shift=RIGHT * 0.2), run_time=0.6)
        self.play(FadeIn(promise, shift=UP * 0.1), run_time=0.8)
        self.hold(notes="Sarjy is a voice assistant that remembers you and shows you what it remembers.")

        # --- step 2: three things it does ------------------------------------------
        small_name = T("Sarjy", 40, TEXT, SEMIBOLD).move_to([-4.0, 1.85, 0], aligned_edge=LEFT)
        small_promise = fit_text_in(
            "A voice assistant that remembers you, and shows you exactly what it remembers.",
            8.0,
            0.9,
            size=18,
            color=MUTED,
            max_lines=2,
        )
        small_promise.next_to(small_name, DOWN, buff=0.12, aligned_edge=LEFT)
        cw, ch, gap = 3.9, 1.9, 0.3
        xs = (-(cw + gap), 0.0, cw + gap)
        cards = VGroup()
        for i, ((title, body, col), x) in enumerate(zip(CARDS, xs, strict=True), start=1):
            box = card(cw, ch, fill=PANEL, stroke=col, r=R_PANEL)
            box.set_stroke(col, STROKE_THIN, opacity=0.7)
            box.move_to([x, -0.55, 0])
            b = badge(i, col).move_to([x - cw / 2 + 0.45, -0.55 + ch / 2 - 0.45, 0])
            head = T(title, 22, TEXT, SEMIBOLD)
            head.move_to([b.get_right()[0] + 0.2, b.get_center()[1], 0], aligned_edge=LEFT)
            txt = fit_text_in(body, cw - 0.7, 0.9, size=17, color=MUTED, max_lines=3)
            txt.move_to([x - cw / 2 + 0.35, -0.55 - 0.3, 0], aligned_edge=LEFT)
            cards.add(VGroup(box, b, head, txt))
        self.solid(orb, name, promise, small_name, small_promise, *cards)
        self.play(
            orb.animate.scale(0.42).move_to([-5.3, 1.6, 0]),
            FadeOut(name),
            FadeOut(promise),
            FadeIn(small_name),
            FadeIn(small_promise),
            run_time=0.9,
        )
        self.play(LaggedStart(*[FadeIn(c, shift=UP * 0.12) for c in cards], lag_ratio=0.25), run_time=1.8)
        self.hold(notes="Three things: talk to it, it remembers, and you stay in control of what it keeps.")

        # --- step 3: so-what -------------------------------------------------------
        self.sowhat("Built, measured and fixed in public: this is what changed since the last review.")
        self.hold(notes="The rest of the talk is what changed since the last review.")
