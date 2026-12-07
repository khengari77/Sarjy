"""Scene 6 (new cut): voice commands, scored by a small model. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

MEM = REMEMBER  # amber, reserved for memory (SCENE_PLAN section 2)
ORB_POS = [-6.1, -2.3, 0]


def say(text, w, h, x, y, size=15, stroke=LINE):
    """A left-tailed speech bubble whose tail points at the speaker off-screen left."""
    b = bubble(w, h, text, tail="left", fill=ELEV, stroke=stroke, size=size)
    return b.move_to([x, y, 0])


def outcome(x, y, head, sub, color, w=3.3, h=1.0):
    """A card saying what Sarjy does, with its two lines grouped so they move as one."""
    box = card(w, h, fill=ELEV, stroke=color)
    top = fit(T(head, 18, TEXT, SEMIBOLD), w=w - 0.4)
    body = VGroup(top)
    if sub:
        body.add(fit(T(sub, 14, MUTED), w=w - 0.4))
        body.arrange(DOWN, buff=0.1)
    body.move_to(box)
    return VGroup(box, body).move_to([x, y, 0])


def score_panel(y, rows, w=4.2, h=1.8):
    """Confidence bars for one example: labels left, bars on a 0..1 track, a dotted 0.85 line."""
    box = card(w, h, fill=PANEL, stroke=LINE).move_to([0, y, 0])
    left, right = box.get_left()[0], box.get_right()[0]
    header_l = T("how sure (0 to 1)", 14, MUTED).move_to([left + 0.18, y + 0.7, 0], aligned_edge=LEFT)
    header_r = T("line = 0.85", 14, MUTED).move_to([right - 0.18, y + 0.7, 0], aligned_edge=RIGHT)

    x0, x1 = -0.45, 1.85
    span = x1 - x0
    line = DashedLine(
        [x0 + 0.85 * span, y - 0.82, 0],
        [x0 + 0.85 * span, y + 0.42, 0],
        dash_length=0.07,
        stroke_color=MUTED,
        stroke_width=1.4,
    )
    parts = VGroup(box, header_l, header_r, line)
    for (label, value), yy in zip(rows, (y + 0.22, y - 0.13, y - 0.48), strict=True):
        lab = T(label, 14, TEXT).move_to([left + 0.18, yy, 0], aligned_edge=LEFT)
        track = RoundedRectangle(
            width=span, height=0.16, corner_radius=0.08, fill_color=ELEV, fill_opacity=1, stroke_width=0
        ).move_to([(x0 + x1) / 2, yy, 0])
        bw = max(0.16, span * value)
        bar = RoundedRectangle(
            width=bw, height=0.16, corner_radius=0.08, fill_color=ACCENT_T, fill_opacity=1, stroke_width=0
        ).move_to([x0 + bw / 2, yy, 0])
        parts.add(lab, track, bar)
    return parts


class N06JevCommands(Deck):
    NUM = 3
    ACT = "II · How it works"
    TITLE = "Voice commands, scored by a small model"
    LIT = ("Worker", "API", "Providers")

    def build(self):
        self.begin_beat()
        orb = self.make_orb(0.55, "listening").move_to(ORB_POS)
        self.play(FadeIn(orb, scale=0.9), run_time=0.6)

        # ---------------------------------------------------------------- step 1
        kicker = T("1 · say the exact thing", 16, MUTED, MEDIUM).move_to([-6.4, 2.05, 0], aligned_edge=LEFT)
        self.play(FadeIn(kicker, shift=RIGHT * 0.2), run_time=0.4)

        rules = card(3.9, 2.5, fill=PANEL, stroke=LINE).move_to([-0.15, 0.45, 0])
        head = T("fixed rules", 18, TEXT, SEMIBOLD)
        line1 = T("the whole sentence", 15, TEXT)
        line2 = T("must match exactly", 15, TEXT)
        free = chip("free · instant", GOOD, size=15)
        body = VGroup(head, line1, line2, free).arrange(DOWN, buff=0.24).move_to(rules)
        rules = VGroup(rules, body)

        heading = T("changes", 14, MUTED).move_to([2.1, 1.95, 0], aligned_edge=LEFT)
        self.play(FadeIn(rules, shift=RIGHT * 0.2), FadeIn(heading), run_time=0.6)

        phrases = [
            ("dark mode", "dark mode on"),
            ("speak slower", "slower speech"),
            ("hide captions", "captions hidden"),
        ]
        step1 = VGroup(kicker, rules, heading)
        for i, (phrase, result) in enumerate(phrases):
            y = 1.35 - i * 0.9
            said = say(phrase, 2.9, 0.62, -4.95, y, size=16)
            link = Arrow([-3.3, y, 0], [-2.15, y, 0], buff=0, color=MUTED, stroke_width=1.5, tip_length=0.1)
            done = chip(result, ACCENT_T, size=16).move_to([2.1, y, 0], aligned_edge=LEFT)
            self.play(FadeIn(said, shift=RIGHT * 0.12), FadeIn(link), run_time=0.45)
            self.play(FadeIn(done, shift=LEFT * 0.12), run_time=0.35)
            self.wait(0.7)
            step1.add(said, link, done)
            self.solid(said, link, done)

        quote = say("You're pushing me to my dark mode", 4.4, 0.7, -3.7, -1.35, size=15)
        qlink = Arrow([-1.3, -1.35, 0], [0.55, -1.35, 0], buff=0, color=MUTED, stroke_width=1.5, tip_length=0.1)
        qcard = outcome(2.2, -1.35, "no change", "not a command", MUTED, w=3.2, h=0.8)
        qnote = T("the phrase inside does not count", 14, MUTED).move_to([-3.7, -2.05, 0])
        self.play(FadeIn(quote, shift=RIGHT * 0.12), FadeIn(qlink), FadeIn(qcard), run_time=0.6)
        self.play(FadeIn(qnote), run_time=0.35)
        self.wait(2.2)
        step1.add(quote, qlink, qcard, qnote)

        self.solid(kicker, rules, heading, quote, qlink, qcard, qnote)
        self.sowhat("Exact words work first: free, instant, and only the whole sentence counts.")
        self.wait(2.6)
        self.hold(
            notes="Fixed rules answer exact phrases first; they cost nothing, and a phrase inside a sentence is not a command."
        )

        # ---------------------------------------------------------------- step 2
        self.play(FadeOut(step1), FadeOut(self.sw), orb.animate.move_to(ORB_POS), run_time=0.6)
        orb.to("thinking")

        kicker2 = T("2 · say it your own way", 16, MUTED, MEDIUM).move_to([-6.4, 2.05, 0], aligned_edge=LEFT)
        note2 = tag("illustrative scores", MUTED).move_to([0, 1.93, 0])
        self.play(FadeIn(kicker2), FadeIn(note2), run_time=0.4)

        panel_a = score_panel(
            0.70,
            [("command", 0.96), ("which setting", 0.93), ("which value", 0.91)],
        )
        panel_b = score_panel(
            -1.25,
            [("conversation", 0.95), ("which setting", 0.20), ("which value", 0.15)],
        )
        self.play(FadeIn(panel_a, shift=RIGHT * 0.1), run_time=0.5)
        self.wait(0.5)

        said_a = say("could you make it darker?", 3.4, 0.8, -4.65, 0.70)
        link_a1 = Arrow([-2.75, 0.70, 0], [-2.15, 0.70, 0], buff=0, color=MUTED, stroke_width=1.4, tip_length=0.09)
        link_a2 = Arrow([2.15, 0.70, 0], [2.75, 0.70, 0], buff=0, color=GOOD, stroke_width=1.6, tip_length=0.1)
        done_a = outcome(4.45, 0.70, "dark mode on", "all above the line", GOOD)
        self.play(FadeIn(said_a, shift=RIGHT * 0.12), FadeIn(link_a1), FadeIn(link_a2), run_time=0.5)
        self.play(FadeIn(done_a, shift=LEFT * 0.12), run_time=0.4)
        self.wait(3.0)

        self.play(FadeIn(panel_b, shift=RIGHT * 0.1), run_time=0.5)
        said_b = say("is dark mode better\nfor your eyes?", 3.4, 0.9, -4.65, -1.25)
        link_b1 = Arrow([-2.75, -1.25, 0], [-2.15, -1.25, 0], buff=0, color=MUTED, stroke_width=1.4, tip_length=0.09)
        link_b2 = Arrow([2.15, -1.25, 0], [2.75, -1.25, 0], buff=0, color=MUTED, stroke_width=1.4, tip_length=0.09)
        done_b = outcome(4.45, -1.25, "no change", "Sarjy just answers", MUTED)
        self.play(FadeIn(said_b, shift=RIGHT * 0.12), FadeIn(link_b1), FadeIn(link_b2), run_time=0.5)
        self.play(FadeIn(done_b, shift=LEFT * 0.12), run_time=0.4)
        self.wait(3.6)

        for m in (kicker2, note2, panel_a, panel_b, said_a, link_a1, link_a2, done_a, said_b, link_b1, link_b2, done_b):
            self.solid(m)
        self.sowhat("A command needs every answer at 0.85 and agreement.")
        self.wait(2.6)
        self.hold(
            notes="When no rule matches, a small model answers a few choice questions; anything below 0.85 leaves it as conversation."
        )

        # ---------------------------------------------------------------- step 3
        self.play(
            FadeOut(
                VGroup(
                    kicker2, note2, panel_a, panel_b, said_a, link_a1, link_a2, done_a, said_b, link_b1, link_b2, done_b
                )
            ),
            FadeOut(self.sw),
            run_time=0.6,
        )
        orb.to("memory")

        kicker3 = T("3 · never in the way", 16, MUTED, MEDIUM).move_to([-6.4, 2.05, 0], aligned_edge=LEFT)
        said3 = say("remember my sister\nis Amal", 3.4, 0.9, -4.65, 1.30)
        memtag = tag("memory request", MEM).move_to([-4.65, 0.55, 0])
        memnote = T("same question set", 14, MUTED).move_to([-4.65, 0.05, 0])
        self.play(FadeIn(kicker3), FadeIn(said3, shift=RIGHT * 0.12), run_time=0.5)
        self.play(FadeIn(memtag, scale=0.95), FadeIn(memnote), run_time=0.4)
        self.wait(1.6)

        track_w = 2.9
        track_x = 0.8
        rows = VGroup()
        for label, y, colour in (
            ("server builds context", 1.35, ACCENT_T),
            ("the model scores", 0.80, THINK),
        ):
            lab = T(label, 14, TEXT).move_to([-2.35, y, 0], aligned_edge=LEFT)
            bar = RoundedRectangle(
                width=track_w,
                height=0.26,
                corner_radius=0.13,
                fill_color=colour,
                fill_opacity=0.85,
                stroke_width=0,
            ).move_to([track_x, y, 0])
            rows.add(VGroup(lab, bar))
        together = T("both start together, so no extra wait", 14, GOOD).move_to([-2.35, 0.30, 0], aligned_edge=LEFT)
        self.play(GrowFromEdge(rows[0][1], LEFT), GrowFromEdge(rows[1][1], LEFT), run_time=0.9)
        self.play(FadeIn(rows[0][0], shift=RIGHT * 0.1), FadeIn(rows[1][0], shift=RIGHT * 0.1), run_time=0.45)
        self.play(FadeIn(together), run_time=0.35)
        self.wait(2.0)

        mem_head = T("how sure it must be", 14, MUTED).move_to([-2.35, -0.40, 0], aligned_edge=LEFT)
        self.play(FadeIn(mem_head), run_time=0.3)
        needs = (("remember", 0.85), ("forget", 0.75), ("recall", 0.75))
        mem_rows = VGroup()
        for i, (name, value) in enumerate(needs):
            y = -0.90 - i * 0.45
            lab = T(name, 15, TEXT).move_to([-2.35, y, 0], aligned_edge=LEFT)
            track = RoundedRectangle(
                width=2.4, height=0.16, corner_radius=0.08, fill_color=ELEV, fill_opacity=1, stroke_width=0
            ).move_to([-0.05, y, 0])
            bw = 2.4 * value
            bar = RoundedRectangle(
                width=bw, height=0.16, corner_radius=0.08, fill_color=MEM, fill_opacity=1, stroke_width=0
            ).move_to([-1.25 + bw / 2, y, 0])
            val = T(f"{value:.2f}", 14, TEXT).move_to([1.3, y, 0], aligned_edge=LEFT)
            row = VGroup(lab, track, bar, val)
            mem_rows.add(row)
            self.play(FadeIn(row, shift=RIGHT * 0.1), run_time=0.4)
            self.wait(0.8)

        right_head = T("when the model cannot answer", 14, MUTED).move_to([4.45, 1.90, 0])
        fallback = VGroup(
            chip("slow", MUTED).move_to([4.45, 1.15, 0]),
            chip("unavailable", MUTED).move_to([4.45, 0.55, 0]),
            chip("out of budget", MUTED).move_to([4.45, -0.05, 0]),
        )
        carry = outcome(4.45, -0.85, "the conversation continues", "", GOOD, w=3.3, h=0.8)
        self.play(FadeIn(right_head), run_time=0.3)
        self.play(LaggedStart(*[FadeIn(c, shift=UP * 0.1) for c in fallback], lag_ratio=0.2), run_time=0.8)
        self.play(FadeIn(carry, shift=UP * 0.1), run_time=0.45)
        self.wait(2.4)

        for m in (kicker3, said3, memtag, memnote, rows, together, mem_head, mem_rows, right_head, fallback, carry):
            self.solid(m)
        self.sowhat("It scores during the context build, so it adds no wait.")
        self.wait(2.6)
