"""Scene 3: one question, one minute (the plain-language intro). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

# Five hops, one colour each; the rail is the critical path, the dashed part is not.
XS = (-4.6, -2.3, 0.0, 2.3, 4.6)
RAIL_Y = 2.0
BADGE_Y = 1.25


# --- hop icons, built from primitives (no images) ---------------------------


def _icon_mic(c):
    body = RoundedRectangle(
        width=0.12, height=0.22, corner_radius=0.06, fill_color=c, fill_opacity=1, stroke_width=0
    ).shift(UP * 0.04)
    cradle = Arc(radius=0.15, start_angle=PI, angle=PI, stroke_color=c, stroke_width=2.0).shift(UP * 0.04)
    stem = Line([0, -0.11, 0], [0, -0.18, 0], stroke_color=c, stroke_width=2.0)
    foot = Line([-0.07, -0.18, 0], [0.07, -0.18, 0], stroke_color=c, stroke_width=2.0)
    return VGroup(body, cradle, stem, foot).center()


def _icon_server(c):
    rows = VGroup()
    for _ in range(3):
        bar = RoundedRectangle(
            width=0.30, height=0.072, corner_radius=0.02, fill_color=c, fill_opacity=1, stroke_width=0
        )
        pip = Dot(radius=0.015, color=BG).move_to(bar.get_left() + RIGHT * 0.045)
        rows.add(VGroup(bar, pip))
    return rows.arrange(DOWN, buff=0.045).center()


def _icon_spark(c):
    pts = [
        [0, 0.17, 0],
        [0.048, 0.048, 0],
        [0.17, 0, 0],
        [0.048, -0.048, 0],
        [0, -0.17, 0],
        [-0.048, -0.048, 0],
        [-0.17, 0, 0],
        [-0.048, 0.048, 0],
    ]
    star = Polygon(*pts, fill_color=c, fill_opacity=1, stroke_width=0)
    pip = Dot(radius=0.022, color=c).move_to([0.16, 0.14, 0])
    return VGroup(star, pip).center()


def _icon_speaker(c):
    cone = Polygon(
        [-0.19, -0.055, 0],
        [-0.08, -0.055, 0],
        [0.03, -0.14, 0],
        [0.03, 0.14, 0],
        [-0.08, 0.055, 0],
        fill_color=c,
        fill_opacity=1,
        stroke_width=0,
    )
    inner = Arc(radius=0.09, start_angle=-PI / 4, angle=PI / 2, stroke_color=c, stroke_width=2.0)
    outer = Arc(radius=0.16, start_angle=-PI / 4, angle=PI / 2, stroke_color=c, stroke_width=2.0)
    return VGroup(cone, inner.shift(RIGHT * 0.05), outer.shift(RIGHT * 0.05)).center()


def _icon_bookmark(c):
    pts = [[-0.11, 0.16, 0], [0.11, 0.16, 0], [0.11, -0.17, 0], [0, -0.06, 0], [-0.11, -0.17, 0]]
    return Polygon(*pts, fill_color=c, fill_opacity=1, stroke_width=0).center()


# --- glossary chip: term in accent, gloss in muted --------------------------


def _gloss(term, gloss):
    a = T(term, 14, ACCENT_T, SEMIBOLD)
    b = T(gloss, 14, MUTED)
    g = VGroup(a, b).arrange(RIGHT, buff=0.14)
    box = RoundedRectangle(
        width=g.width + 0.42,
        height=g.height + 0.17,
        corner_radius=(g.height + 0.17) / 2,
        fill_color=ELEV,
        fill_opacity=1,
        stroke_color=ACCENT_T,
        stroke_width=1.0,
    )
    box.set_stroke(opacity=0.45)
    g.move_to(box)
    return VGroup(box, g)


class S03OneMinute(Deck):
    NUM = 3
    ACT = "II · How Sarjy works"
    TITLE = "What happens when you talk to Sarjy"
    LIT = ()

    def build(self):
        self.begin_beat()
        self.wait(1.0)  # let the plain-language title read for a moment

        hops = [
            ("HEAR", HEAR, "microphone to words", _icon_mic, "listening"),
            ("REMEMBER", REMEMBER, "the server builds\nwhat Sarjy knows\nright now", _icon_server, "memory"),
            ("THINK", THINK, "the language model\nwrites the reply", _icon_spark, "thinking"),
            ("SPEAK", SPEAK, "words become a voice", _icon_speaker, "speaking"),
            ("LEARN", LEARN, "note what mattered,\nafter the answer", _icon_bookmark, "idle"),
        ]

        # the rail: solid through the timed hops, dashed to LEARN
        rail = Line([XS[0], RAIL_Y, 0], [XS[3], RAIL_Y, 0], stroke_color=LINE, stroke_width=2.4).set_z_index(-3)
        dashed = DashedLine(
            [XS[3], RAIL_Y, 0], [XS[4], RAIL_Y, 0], dash_length=0.12, stroke_color=LINE, stroke_width=2.2
        ).set_z_index(-3)

        glows, badges, stations = VGroup(), VGroup(), VGroup()
        for (name, col, line, icon_fn, _state), x in zip(hops, XS, strict=True):
            glow = (
                Circle(radius=0.52, fill_color=col, fill_opacity=0, stroke_width=0)
                .move_to([x, BADGE_Y, 0])
                .set_z_index(-1)
            )
            badge = card(0.62, 0.62, fill=ELEV, stroke=col, r=0.17).move_to([x, BADGE_Y, 0])
            badge.set_stroke(col, 1.6, opacity=0.6)
            icon = icon_fn(col)
            if icon.width > 0.40 or icon.height > 0.34:
                icon.scale_to_fit_height(0.34)
            icon.move_to(badge)
            stem = Line([x, RAIL_Y - 0.06, 0], [x, BADGE_Y + 0.31, 0], stroke_color=col, stroke_width=1.2)
            stem.set_stroke(opacity=0.35)
            dot = Circle(radius=0.055, fill_color=col, fill_opacity=1, stroke_width=0).move_to([x, RAIL_Y, 0])
            verb = T(name, 20, col, SEMIBOLD).move_to([x, 0.63, 0])
            sentence = T(line, 15, MUTED)
            sentence.move_to([x, 0.32 - sentence.height / 2, 0])
            stations.add(VGroup(stem, dot, badge, icon, verb, sentence))
            glows.add(glow)
            badges.add(badge)

        self.add(*glows)
        self.play(Create(rail), Create(dashed), run_time=0.8)
        self.play(LaggedStart(*[FadeIn(s, shift=UP * 0.08) for s in stations], lag_ratio=0.12), run_time=2.0)

        # the clock under hops 1-4 only: the wait the rest of the talk measures
        bar_mid = (XS[0] + XS[3]) / 2
        bar_w = XS[3] - XS[0]
        bar_y = -0.9
        track = RoundedRectangle(
            width=bar_w, height=0.09, corner_radius=0.045, fill_color=ELEV, fill_opacity=1, stroke_width=0
        ).move_to([bar_mid, bar_y, 0])
        waited = ValueTracker(0.0)

        def fill_bar():
            w = max(0.02, bar_w * waited.get_value())
            return RoundedRectangle(
                width=w, height=0.09, corner_radius=0.045, fill_color=ACCENT, fill_opacity=1, stroke_width=0
            ).move_to([track.get_left()[0] + w / 2, bar_y, 0])

        clock = VGroup(
            Circle(radius=0.11, stroke_color=ACCENT_T, stroke_width=1.8),
            Line(ORIGIN, [0, 0.065, 0], stroke_color=ACCENT_T, stroke_width=1.6),
            Line(ORIGIN, [0.048, 0, 0], stroke_color=ACCENT_T, stroke_width=1.6),
        ).move_to([XS[0] - 0.36, bar_y, 0])
        wait_label = T("this is the wait", 14, MUTED).move_to([bar_mid, bar_y - 0.28, 0])
        self.play(FadeIn(track), FadeIn(clock), FadeIn(wait_label), run_time=0.6)
        self.add(always_redraw(fill_bar))

        # the user's sentence, with the orb riding in it
        pill = RoundedRectangle(
            width=2.9,
            height=0.64,
            corner_radius=0.32,
            fill_color=ELEV,
            fill_opacity=1,
            stroke_color=MUTED,
            stroke_width=1.2,
        ).move_to([XS[0], RAIL_Y, 0])
        tail = Polygon(
            [pill.get_left()[0] + 0.30, pill.get_bottom()[1] + 0.03, 0],
            [pill.get_left()[0] + 0.62, pill.get_bottom()[1] + 0.03, 0],
            [pill.get_left()[0] + 0.22, pill.get_bottom()[1] - 0.12, 0],
            fill_color=ELEV,
            fill_opacity=1,
            stroke_color=MUTED,
            stroke_width=1.2,
        )
        orb = self.make_orb(0.46, "idle")
        question = T("What is the weather\nin Tripoli?", 16, TEXT)
        Group(orb, question).arrange(RIGHT, buff=0.10).move_to(pill)
        bubble = Group(tail, pill, orb, question)
        self.play(FadeIn(bubble, shift=RIGHT * 0.12), run_time=0.9)
        self.wait(1.0)

        def light(k):
            return [glows[k].animate.set_fill(opacity=0.16), badges[k].animate.set_stroke(width=3.0, opacity=1.0)]

        def dim(k):
            return [glows[k].animate.set_fill(opacity=0.05), badges[k].animate.set_stroke(width=1.6, opacity=0.6)]

        # hop 1: hear
        orb.to("listening")
        self.play(*light(0), waited.animate.set_value(0.25), run_time=0.5)
        self.wait(3.6)

        # hops 2-4: remember, think, speak
        def glide(x):
            return bubble.animate.shift([x - pill.get_center()[0], 0, 0])

        for k in range(1, 4):
            self.play(
                glide(XS[k]),
                waited.animate.set_value((k + 1) / 4),
                run_time=1.0,
                rate_func=smooth,
            )
            orb.to(hops[k][4])
            self.play(*dim(k - 1), *light(k), run_time=0.4)
            self.wait(3.6)

        # speech starts here: a short sound pulse, then the sentence is spent
        rings = VGroup(
            *[Circle(radius=0.42, stroke_color=SPEAK, stroke_width=2.0).move_to([XS[3], RAIL_Y, 0]) for _ in range(2)]
        )
        self.play(*[r.animate(rate_func=linear).scale(2.0).set_stroke(opacity=0) for r in rings], run_time=0.9)
        self.play(FadeOut(tail), FadeOut(pill), FadeOut(question), run_time=0.5)

        # hop 5: learn, after the answer, off the clock
        self.play(orb.animate.move_to([XS[4], RAIL_Y, 0]), run_time=1.1, rate_func=smooth)
        orb.to("idle")
        off_clock = T("off the clock", 14, MUTED).move_to([3.45, 1.7, 0])
        self.play(*dim(3), *light(4), FadeIn(off_clock), run_time=0.5)
        self.wait(3.6)
        self.hold(
            notes="Five hops explain the machine; the glossary gives the words the rest of the talk uses: "
            "turn, first audio, worker, API, context."
        )

        # step 2: the glossary, once, then it stays in the corner
        chips = VGroup(
            _gloss("turn", "one question and its answer"),
            _gloss("first audio", "the moment the silence ends"),
            _gloss("worker", "the voice process"),
            _gloss("API", "the server that keeps the state and the rules"),
            _gloss("context", "what Sarjy knows this turn"),
        ).arrange(DOWN, buff=0.05, aligned_edge=RIGHT)
        chips.move_to([6.35, 0, 0], aligned_edge=RIGHT)
        chips.shift(UP * (-0.6 - chips.get_top()[1]))
        self.play(LaggedStart(*[FadeIn(c, shift=LEFT * 0.12) for c in chips], lag_ratio=0.18), run_time=1.6)
        self.wait(8.0)
        self.sowhat("Five hops. Every later scene is about one of them.")
        self.wait(4.0)
