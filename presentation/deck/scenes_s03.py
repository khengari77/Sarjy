"""Scene 3: one question, one minute (the plain-language intro). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

# Five hops of equal width across the left of the stage; the rail is the timed path, the dashed part is not.
XS = (-5.00, -3.29, -1.58, 0.13, 1.84)
RAIL_Y = 2.35
BADGE_Y = 1.47
VERB_Y = 0.86
SENT_TOP = 0.62

# The glossary lives in one fixed column on the right, one row per word, equal spacing.
GLOSSARY = (
    ("turn", "one question and its answer"),
    ("first audio", "the moment the silence ends"),
    ("worker", "the voice process"),
    ("API", "the server that keeps the state and the rules"),
    ("context", "what Sarjy knows this turn"),
)
ROW_Y = (1.52, 0.77, 0.02, -0.73, -1.48)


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


def _glossary_column(x_right=6.44):
    """One panel on the right: term chip plus gloss, five rows at equal spacing."""
    panel = card(3.70, 4.30, fill=PANEL).move_to([x_right - 3.70 / 2, 0.15, 0])
    head = T("the words this talk uses", 15, MUTED, MEDIUM)
    head.move_to([panel.get_left()[0] + 0.22, 2.06, 0], aligned_edge=LEFT)
    rows = VGroup()
    for (term, gloss), y in zip(GLOSSARY, ROW_Y, strict=True):
        bg = card(3.26, 0.60, fill=ELEV, r=R_CONTROL).move_to([panel.get_center()[0], y, 0])
        term_chip = chip(term, ACCENT_T, fill=PANEL, size=14, padx=0.16, pady=0.05)
        term_chip.move_to([bg.get_left()[0] + 0.17 + term_chip.width / 2, y, 0])
        text = fit_text_in(gloss, 1.72, 0.58, size=14, max_lines=3)
        text.move_to([bg.get_left()[0] + 0.17 + 1.08 + 0.10 + text.width / 2, y, 0])
        rows.add(VGroup(bg, term_chip, text))
    return VGroup(panel, head), rows


class S03OneMinute(Deck):
    NUM = 2
    ACT = "II · How it works"
    TITLE = "What happens when you talk to Sarjy"
    LIT = ()

    def build(self):
        self.begin_beat()
        self._base_slide_config.notes = (
            "One question passes through five hops. The bar under the first four is the wait the rest of the "
            "talk measures; learning is after the answer, off the clock."
        )
        self.wait(0.8)  # let the plain-language title read for a moment

        hops = [
            ("HEAR", HEAR, "microphone to words", _icon_mic, "listening"),
            ("REMEMBER", REMEMBER, "the server builds what Sarjy knows right now", _icon_server, "memory"),
            ("THINK", THINK, "the language model writes the reply", _icon_spark, "thinking"),
            ("SPEAK", SPEAK, "words become a voice", _icon_speaker, "speaking"),
            ("LEARN", LEARN, "note what mattered, after the answer", _icon_bookmark, "idle"),
        ]
        col_w = 1.55

        # the rail: solid through the timed hops, dashed to LEARN
        rail = Line([XS[0], RAIL_Y, 0], [XS[3], RAIL_Y, 0], stroke_color=LINE, stroke_width=2.4).set_z_index(-3)
        dashed = DashedLine(
            [XS[3], RAIL_Y, 0], [XS[4], RAIL_Y, 0], dash_length=0.12, stroke_color=LINE, stroke_width=2.2
        ).set_z_index(-3)

        glows, stations = VGroup(), VGroup()
        for (name, col, line, icon_fn, _state), x in zip(hops, XS, strict=True):
            glow = (
                Circle(radius=0.52, fill_color=col, fill_opacity=0, stroke_width=0)
                .move_to([x, BADGE_Y, 0])
                .set_z_index(-1)
            )
            station_badge = card(0.62, 0.62, fill=ELEV, stroke=col, r=0.17).move_to([x, BADGE_Y, 0])
            station_badge.set_stroke(col, 1.6, opacity=0.6)
            icon = icon_fn(col)
            if icon.width > 0.40 or icon.height > 0.34:
                icon.scale_to_fit_height(0.34)
            icon.move_to(station_badge)
            stem = Line([x, RAIL_Y - 0.06, 0], [x, BADGE_Y + 0.31, 0], stroke_color=col, stroke_width=1.2)
            stem.set_stroke(opacity=0.35)
            dot = Circle(radius=0.055, fill_color=col, fill_opacity=1, stroke_width=0).move_to([x, RAIL_Y, 0])
            verb = T(name, 20, col, SEMIBOLD)
            fit(verb, w=col_w - 0.10)
            verb.move_to([x, VERB_Y, 0])
            sentence = fit_text_in(line, col_w - 0.12, 0.70, size=14, max_lines=4)
            sentence.move_to([x, SENT_TOP - sentence.height / 2, 0])
            stations.add(VGroup(stem, dot, station_badge, icon, verb, sentence))
            glows.add(glow)

        self.add(*glows)
        self.layer(*glows)
        self.add(rail, dashed)
        self.solid(rail, dashed)
        self.play(Create(rail), Create(dashed), run_time=0.7)
        self.play(LaggedStart(*[FadeIn(s, shift=UP * 0.08) for s in stations], lag_ratio=0.12), run_time=1.6)
        self.solid(*stations)

        # the clock under hops 1-4 only: the wait the rest of the talk measures
        bar_mid = (XS[0] + XS[3]) / 2
        bar_w = XS[3] - XS[0]
        bar_y = -0.65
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
        ).move_to([XS[0] - 0.38, bar_y, 0])
        wait_label = T("typical wait", 14, MUTED).move_to([bar_mid, bar_y - 0.30, 0])
        self.add(track, clock, wait_label)
        self.solid(track, clock, wait_label)
        self.play(FadeIn(track), FadeIn(clock), FadeIn(wait_label), run_time=0.5)
        self.add(always_redraw(fill_bar))

        # the user's sentence, with the orb riding in it
        bubble_shape = bubble(2.60, 0.64, "", tail="left")[0]
        question = fit_text_in("What is the weather in Tripoli?", 1.50, 0.40, size=14, max_lines=3)
        orb = self.make_orb(0.42, "idle")
        Group(orb, question).arrange(RIGHT, buff=0.10)
        bubble_group = Group(bubble_shape, orb, question)
        bubble_group.move_to([XS[0] - 0.15, RAIL_Y, 0])
        self.layer(bubble_group)
        self.play(FadeIn(bubble_group, shift=RIGHT * 0.12), run_time=0.9)
        self.wait(1.0)

        def light(k):
            return [glows[k].animate.set_fill(opacity=0.16), stations[k][2].animate.set_stroke(width=3.0, opacity=1.0)]

        def dim(k):
            return [glows[k].animate.set_fill(opacity=0.05), stations[k][2].animate.set_stroke(width=1.6, opacity=0.6)]

        # hop 1: hear
        orb.to("listening")
        self.play(*light(0), waited.animate.set_value(0.25), run_time=0.5)
        self.wait(3.8)

        # hops 2-4: remember, think, speak
        anchor = XS[0]

        def glide(x):
            nonlocal anchor
            delta = x - anchor
            anchor = x
            return bubble_group.animate.shift([delta, 0, 0])

        for k in range(1, 4):
            self.play(
                glide(XS[k]),
                waited.animate.set_value((k + 1) / 4),
                run_time=0.9,
                rate_func=smooth,
            )
            orb.to(hops[k][4])
            self.play(*dim(k - 1), *light(k), run_time=0.4)
            self.wait(3.8)

        # speech starts here: a short sound pulse, then the sentence is spent
        rings = VGroup(
            *[Circle(radius=0.26, stroke_color=SPEAK, stroke_width=2.0).move_to([XS[3], RAIL_Y, 0]) for _ in range(2)]
        )
        self.layer(*rings)
        self.play(*[r.animate(rate_func=linear).scale(1.8).set_stroke(opacity=0) for r in rings], run_time=0.9)
        self.play(FadeOut(bubble_shape), FadeOut(question), run_time=0.4)

        # hop 5: learn, after the answer, off the clock
        self.play(orb.animate.move_to([XS[4], RAIL_Y, 0]), run_time=1.0, rate_func=smooth)
        orb.to("idle")
        off_clock = T("off the clock", 14, MUTED).move_to([XS[4], -0.35, 0])
        self.play(*dim(3), *light(4), FadeIn(off_clock), run_time=0.5)
        self.solid(off_clock)
        self.wait(3.4)
        self.hold(
            notes="Five hops explain the machine; the glossary gives the words the rest of the talk uses: "
            "turn, first audio, worker, API, context."
        )

        # step 2: the glossary, once, in one tidy column on the right
        panel, rows = _glossary_column()
        self.layer(panel)
        self.solid(*rows)
        self.play(FadeIn(panel, shift=LEFT * 0.15), run_time=0.7)
        self.play(LaggedStart(*[FadeIn(r, shift=LEFT * 0.10) for r in rows], lag_ratio=0.15), run_time=1.6)
        self.wait(3.2)
        self.sowhat("Five hops. Every later scene is about one of them.")
        self.wait(3.0)
