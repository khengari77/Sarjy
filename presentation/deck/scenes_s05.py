"""Scene 5: the four rules behind every decision (Act II). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

# number, two-word name, accent colour (amber is kept for the memory law only)
LAWS = (
    (1, "FAIL CLOSED", ERROR),
    (2, "SERVER TRUTH", ACCENT_T),
    (3, "ACT & UNDO", REMEMBER),
    (4, "MEASURE HONESTLY", GOOD),
)

# petal centres: hero (around the large orb) then the condensed flower on the left
HERO = {1: [-1.95, 1.28, 0], 2: [1.95, 1.28, 0], 3: [1.95, -1.08, 0], 4: [-1.95, -1.08, 0]}
FLOWER = {1: [-5.23, 1.53, 0], 2: [-3.07, 1.53, 0], 3: [-3.07, -0.43, 0], 4: [-5.23, -0.43, 0]}


# the quarter-circle wash sits on the petal corner that faces the orb, so four tiles read as one flower
PETAL_CORNER = {1: DR, 2: DL, 3: UL, 4: UR}
PETAL_ARC = {1: (90, 90), 2: (0, 90), 3: (270, 90), 4: (180, 90)}


def _petal(i, name, colour):
    """Rounded petal tile: quarter-circle wash, number badge, two-word name."""
    tile = RoundedRectangle(
        width=2.05,
        height=0.9,
        corner_radius=0.22,
        fill_color=ELEV,
        fill_opacity=0.92,
        stroke_color=colour,
        stroke_width=1.3,
    )
    fold = Sector(
        radius=0.58,
        start_angle=PETAL_ARC[i][0] * DEGREES,
        angle=PETAL_ARC[i][1] * DEGREES,
        fill_color=colour,
        fill_opacity=0.14,
        stroke_width=0,
    )
    fold.move_arc_center_to(tile.get_corner(PETAL_CORNER[i]))
    badge = Circle(radius=0.14, fill_color=colour, fill_opacity=1, stroke_width=0)
    badge.move_to(tile.get_corner(UL) + RIGHT * 0.3 + DOWN * 0.22)
    num = T(str(i), 14, BG, SEMIBOLD).move_to(badge)
    label = T(name, 14, TEXT, SEMIBOLD)
    label.move_to([tile.get_left()[0] + 0.3, tile.get_center()[1] - 0.19, 0], aligned_edge=LEFT)
    return VGroup(tile, fold, badge, num, label)


def _petal_icon(i, colour):
    """Small recap chip version of a petal."""
    box = RoundedRectangle(
        width=1.3,
        height=0.9,
        corner_radius=0.2,
        fill_color=ELEV,
        fill_opacity=1,
        stroke_color=colour,
        stroke_width=1.5,
    )
    fold = Sector(
        radius=0.58,
        start_angle=PETAL_ARC[i][0] * DEGREES,
        angle=PETAL_ARC[i][1] * DEGREES,
        fill_color=colour,
        fill_opacity=0.18,
        stroke_width=0,
    )
    fold.move_arc_center_to(box.get_corner(PETAL_CORNER[i]))
    num = T(str(i), 26, TEXT, SEMIBOLD).move_to(box)
    return VGroup(box, fold, num)


def _panel_tag(text):
    return T(text, 14, ACCENT_T, SEMIBOLD).move_to([-1.5, 1.84, 0], aligned_edge=LEFT)


class S05FourLaws(Deck):
    NUM = 5
    ACT = "II · How Sarjy works"
    TITLE = "Four rules behind every decision"
    LIT = ()

    def _focus(self, i):
        for j, petal in enumerate(self.petals):
            petal[0].set_stroke(LAWS[j][2], width=2.6 if j == i else 1.2, opacity=1.0 if j == i else 0.5)

    def _law_fail_closed(self):
        tag = _panel_tag("1 · FAIL CLOSED")
        req = chip("a call in another language", HEAR, size=15).move_to([0.15, 1.02, 0])
        gate = Line([3.15, 0.42, 0], [3.15, 1.62, 0], stroke_color=MUTED, stroke_width=2.0)
        gate_lab = T("gate", 14, MUTED).move_to([3.15, 0.25, 0])
        box = card(2.45, 0.68, fill=PANEL).move_to([4.85, 1.02, 0])
        voice_lab = T("English-only voice", 14, TEXT, MEDIUM).move_to(box)
        stamp = VGroup(
            RoundedRectangle(
                width=2.15,
                height=0.5,
                corner_radius=0.08,
                fill_color=BG,
                fill_opacity=0.96,
                stroke_color=BAD,
                stroke_width=2.0,
            ),
            T("no silent fallback", 15, BAD, SEMIBOLD),
        )
        stamp[1].move_to(stamp[0])
        stamp.rotate(-7 * DEGREES).move_to([1.8, 0.33, 0])

        charge = T("speech is charged before it is spoken", 14, MUTED).move_to([2.3, -0.32, 0])
        bar_bg = RoundedRectangle(
            width=2.5,
            height=0.14,
            corner_radius=0.07,
            fill_color=ELEV,
            fill_opacity=1,
            stroke_width=0,
        ).move_to([-0.3, -0.9, 0])
        bar_fill = RoundedRectangle(
            width=2.42,
            height=0.08,
            corner_radius=0.04,
            fill_color=ACCENT,
            fill_opacity=1,
            stroke_width=0,
        )
        bar_fill.move_to([bar_bg.get_left()[0] + 0.04 + bar_fill.width / 2, bar_bg.get_center()[1], 0])
        ledger_lab = T("ledger", 14, MUTED).move_to([-1.5, -0.64, 0], aligned_edge=LEFT)
        line_card = card(0.95, 0.42, fill=PANEL, r=0.1).move_to([1.55, -0.9, 0])
        lines = VGroup(
            *[
                Rectangle(width=0.62, height=0.035, fill_color=MUTED, fill_opacity=0.55, stroke_width=0).move_to(
                    [1.55, -0.9 + dy, 0]
                )
                for dy in (0.09, 0.0, -0.09)
            ]
        )
        line = VGroup(line_card, lines)
        line_lab = T("reply text", 14, MUTED).move_to([1.55, -0.6, 0])
        voice = chip("voice", SPEAK, size=14).move_to([5.05, -0.9, 0])
        arrow = DashedLine([2.1, -0.9, 0], [4.45, -0.9, 0], stroke_color=MUTED, stroke_width=1.4, dash_length=0.07)
        scope = T("voice path only", 14, MUTED).move_to([-1.5, -1.6, 0], aligned_edge=LEFT)

        self.play(
            FadeIn(tag),
            FadeIn(req),
            FadeIn(gate),
            FadeIn(gate_lab),
            FadeIn(box),
            FadeIn(voice_lab),
            run_time=0.6,
        )
        self.orb.to("error")
        self.play(req.animate.move_to([1.8, 1.02, 0]), run_time=1.0)
        self.play(FadeIn(stamp, scale=1.8), run_time=0.45)
        self.wait(0.35)
        self.play(
            FadeIn(charge),
            FadeIn(bar_bg),
            FadeIn(ledger_lab),
            FadeIn(line),
            FadeIn(line_lab),
            FadeIn(voice),
            FadeIn(arrow),
            run_time=0.6,
        )
        self.play(GrowFromEdge(bar_fill, LEFT), run_time=1.2)
        self.play(line.animate.move_to([4.0, -0.9, 0]), line_lab.animate.move_to([4.0, -0.6, 0]), run_time=1.0)
        self.wait(1.0)
        self.play(FadeIn(scope), run_time=0.4)
        return VGroup(
            tag,
            req,
            gate,
            gate_lab,
            box,
            voice_lab,
            stamp,
            charge,
            bar_bg,
            bar_fill,
            ledger_lab,
            line,
            line_lab,
            voice,
            arrow,
            scope,
        )

    def _law_server_truth(self):
        tag = _panel_tag("2 · SERVER TRUTH")
        ys = [1.38, 0.82, 0.26, -0.30, -0.86]
        pipes = VGroup(
            *[
                RoundedRectangle(
                    width=0.12,
                    height=0.5,
                    corner_radius=0.06,
                    fill_color=ELEV,
                    fill_opacity=1,
                    stroke_color=MUTED,
                    stroke_width=1.0,
                ).move_to([-1.45, y, 0])
                for y in ys
            ]
        )
        fans = VGroup(
            *[
                CubicBezier(
                    [-1.38, y, 0],
                    [-0.45, y, 0],
                    [0.35, 0.25, 0],
                    [1.25, 0.25, 0],
                    stroke_color=MUTED,
                    stroke_width=1.3,
                )
                for y in ys
            ]
        )
        worker_lab = T("many thin worker pipes", 14, MUTED).move_to([-1.5, -1.48, 0], aligned_edge=LEFT)
        junction = Dot([1.25, 0.25, 0], radius=0.065, color=TEXT)
        trunk = Line([1.25, 0.25, 0], [3.8, 0.25, 0], stroke_color=ACCENT_T, stroke_width=6)
        trunk_lab = T("server", 14, ACCENT_T, SEMIBOLD).move_to([2.5, 0.47, 0])
        body = card(2.55, 2.1, fill=PANEL, opacity=0.9).move_to([5.05, 0.12, 0])
        notebook = card(1.55, 1.2, fill=ELEV, stroke=TEXT, r=0.12).move_to([5.05, 0.18, 0])
        spine = Line([4.4, -0.28, 0], [4.4, 0.72, 0], stroke_color=MUTED, stroke_width=1.4)
        rows = VGroup(
            *[
                Rectangle(width=0.95, height=0.035, fill_color=MUTED, fill_opacity=0.45, stroke_width=0).move_to(
                    [5.2, 0.42 - 0.2 * k, 0]
                )
                for k in range(3)
            ]
        )
        notebook_lab = T("notebook", 14, MUTED).move_to([5.05, -0.6, 0])
        stamp = VGroup(
            RoundedRectangle(
                width=1.0,
                height=0.34,
                corner_radius=0.06,
                fill_color=GOOD,
                fill_opacity=0.12,
                stroke_color=GOOD,
                stroke_width=1.6,
            ),
            T("HASH", 14, GOOD, SEMIBOLD),
        )
        stamp[1].move_to(stamp[0])
        stamp.rotate(-8 * DEGREES).move_to([5.45, 0.66, 0])
        pulse = Dot([1.25, 0.25, 0], radius=0.06, color=TEXT)

        self.play(FadeIn(tag), FadeIn(worker_lab), run_time=0.4)
        self.play(
            LaggedStart(*[GrowFromEdge(p, UP) for p in pipes], lag_ratio=0.12, run_time=1.0),
        )
        self.play(LaggedStart(*[Create(f) for f in fans], lag_ratio=0.1), run_time=0.9)
        self.play(FadeIn(junction), GrowFromPoint(trunk, [1.25, 0.25, 0]), FadeIn(trunk_lab), run_time=0.7)
        self.play(FadeIn(body), FadeIn(notebook), FadeIn(spine), FadeIn(rows), FadeIn(notebook_lab), run_time=0.7)
        self.play(FadeIn(stamp, scale=1.8), run_time=0.4)
        self.play(FadeIn(pulse), pulse.animate.move_to([5.05, 0.25, 0]), run_time=1.1)
        self.wait(1.1)
        return VGroup(
            tag,
            pipes,
            fans,
            worker_lab,
            junction,
            trunk,
            trunk_lab,
            body,
            notebook,
            spine,
            rows,
            notebook_lab,
            stamp,
            pulse,
        )

    def _law_act_undo(self):
        tag = _panel_tag("3 · ACT & UNDO")
        toast = card(5.0, 1.15, fill=PANEL, stroke=REMEMBER).move_to([2.45, 0.55, 0])
        title = T("Remembered", 20, TEXT, SEMIBOLD).move_to([0.3, 0.8, 0], aligned_edge=LEFT)
        sub = T("a fact you told it", 14, MUTED).move_to([0.3, 0.42, 0], aligned_edge=LEFT)
        undo = chip("Undo", REMEMBER, size=15).move_to([4.35, 0.55, 0])
        target = undo.get_center() + RIGHT * 0.3
        cursor = Dot([6.2, -1.2, 0], radius=0.08, color=TEXT)
        tap = Circle(radius=0.18, stroke_color=REMEMBER, stroke_width=2).move_to(target)
        offsets = (
            LEFT * 1.7 + UP * 0.35,
            LEFT * 0.8 + DOWN * 0.45,
            RIGHT * 0.4 + UP * 0.5,
            RIGHT * 1.5 + DOWN * 0.25,
            RIGHT * 0.9 + DOWN * 0.4,
            LEFT * 0.3 + UP * 0.2,
        )
        puffs = VGroup(*[Dot([2.45, 0.55, 0] + off, radius=0.05, color=REMEMBER) for off in offsets])
        puffs.set_opacity(0.7)
        undone = chip("Undone", REMEMBER, size=14).move_to([2.45, 0.35, 0])

        self.play(FadeIn(tag), run_time=0.3)
        self.orb.to("memory")
        self.play(FadeIn(toast, shift=UP * 0.25), FadeIn(title), FadeIn(sub), FadeIn(undo), run_time=0.8)
        self.wait(0.8)
        self.play(cursor.animate.move_to(target), run_time=0.9)
        self.play(FadeIn(tap, scale=0.4), run_time=0.25)
        self.play(tap.animate.scale(3.0).set_opacity(0), run_time=0.4)
        self.add(puffs)
        self.play(
            FadeOut(toast),
            FadeOut(title),
            FadeOut(sub),
            FadeOut(undo),
            FadeOut(cursor),
            LaggedStart(
                *[p.animate.shift(off * 2.5).set_opacity(0) for p, off in zip(puffs, offsets, strict=True)],
                lag_ratio=0.04,
            ),
            run_time=1.0,
        )
        self.play(FadeIn(undone, shift=UP * 0.15), run_time=0.5)
        self.wait(1.0)
        return VGroup(tag, undone)

    def _law_measure_honestly(self):
        tag = _panel_tag("4 · MEASURE HONESTLY")
        claim = card(4.2, 1.0, fill=PANEL).move_to([2.0, 1.05, 0])
        claim_lab = T("claim", 14, MUTED).move_to([0.2, 1.32, 0], aligned_edge=LEFT)
        claim_txt = T("the wait is shorter", 17, TEXT, MEDIUM).move_to([0.2, 0.98, 0], aligned_edge=LEFT)
        stamp = VGroup(
            Circle(radius=0.4, fill_color=GOOD, fill_opacity=0.95, stroke_color=GOOD, stroke_width=2),
            T("A", 28, BG, BOLD),
        )
        stamp[1].move_to(stamp[0])
        stamp.rotate(-10 * DEGREES).move_to([3.95, 1.02, 0])
        stamp_note = T("measured before and after", 14, MUTED).move_to([3.95, 0.36, 0])
        base = Line([-1.5, -1.28, 0], [6.3, -1.28, 0], stroke_color=LINE, stroke_width=1.2)
        aim = DashedLine([-1.5, -0.5, 0], [6.3, -0.5, 0], stroke_color=ACCENT_T, stroke_width=2.0, dash_length=0.12)
        aim_lab = T("aim", 14, ACCENT_T, SEMIBOLD).move_to([6.3, -0.33, 0], aligned_edge=RIGHT)
        now = Rectangle(width=0.5, height=0.46, fill_color=ACCENT_T, fill_opacity=0.85, stroke_width=0)
        now.move_to([-0.85, -1.05, 0])
        now_lab = T("now", 14, MUTED).move_to([-0.85, -1.46, 0])
        gap = DashedLine([-0.85, -0.82, 0], [-0.85, -0.5, 0], stroke_color=MUTED, stroke_width=1.2, dash_length=0.05)
        missed = T("not reached", 14, MUTED).move_to([-0.68, -0.72, 0], aligned_edge=LEFT)
        legend = T("A measured · B baseline + expected · C counted", 14, MUTED).move_to([4.0, -1.66, 0])

        self.play(FadeIn(tag), FadeIn(claim), run_time=0.4)
        self.play(FadeIn(claim_lab), FadeIn(claim_txt), run_time=0.4)
        self.play(
            Create(base),
            Create(aim),
            FadeIn(aim_lab),
            GrowFromEdge(now, DOWN),
            FadeIn(now_lab),
            run_time=1.1,
        )
        self.orb.to("thinking")
        self.wait(1.0)
        self.play(FadeIn(stamp, scale=2.2), run_time=0.5)
        self.play(FadeIn(stamp_note), FadeIn(gap), FadeIn(missed), FadeIn(legend), run_time=0.7)
        self.wait(2.2)
        self.orb.to("idle")
        return VGroup(
            tag, claim, claim_lab, claim_txt, stamp, stamp_note, base, aim, aim_lab, now, now_lab, gap, missed, legend
        )

    def build(self):
        self.begin_beat()
        self._base_slide_config = BaseSlideConfig(auto_next=False)  # law 1 also ends on a click
        self.orb = self.make_orb(2.4, "idle").move_to([0, 0.1, 0])
        self.orb.set_z_index(2)
        self.play(FadeIn(self.orb, scale=0.9), run_time=0.9)

        self.petals = []
        for i, name, colour in LAWS:
            p = _petal(i, name, colour)
            p.move_to([0, 0.1, 0]).scale(0.25)
            p.set_z_index(-1)
            self.petals.append(p)
            self.add(p)
        self.play(
            *[p.animate.scale(4.0).move_to(HERO[i]) for p, (i, _, _) in zip(self.petals, LAWS, strict=True)],
            run_time=1.4,
        )
        self.wait(1.5)
        self.play(
            self.orb.animate.scale(0.56).move_to([-4.15, 0.55, 0]),
            *[p.animate.move_to(FLOWER[i]) for p, (i, _, _) in zip(self.petals, LAWS, strict=True)],
            run_time=1.1,
        )

        panel = card(8.4, 4.0, fill=ELEV, opacity=0.35).move_to([2.45, 0.15, 0])
        panel.set_stroke(opacity=0.6)
        self.play(FadeIn(panel, shift=LEFT * 0.2), run_time=0.6)

        # step 1: fail closed
        self._focus(0)
        g1 = self._law_fail_closed()
        self.wait(1.7)
        self.hold(
            notes="Fail closed: a call in the wrong language is stopped, and speech is paid for before it is spoken."
        )

        # step 2: the server owns the truth
        self.play(FadeOut(g1), run_time=0.5)
        self._focus(1)
        self.orb.to("thinking")
        g2 = self._law_server_truth()
        self.wait(1.7)
        self.hold(notes="The worker is a thin pipe; the server compiles what Sarjy knows and stamps it with a hash.")

        # step 3: act, show, undo
        self.play(FadeOut(g2), run_time=0.5)
        self._focus(2)
        g3 = self._law_act_undo()
        self.wait(1.7)
        self.hold(notes="Every memory change shows a toast with Undo; undo reverses it.")

        # step 4: measure honestly
        self.play(FadeOut(g3), run_time=0.5)
        self._focus(3)
        g4 = self._law_measure_honestly()
        self.wait(1.7)
        self.hold(notes="Every claim carries its evidence letter; the aim line stays up when we miss it.")

        # recap, natural end
        self.play(FadeOut(panel), FadeOut(g4), FadeOut(self.orb), FadeOut(VGroup(*self.petals)), run_time=0.8)
        heading = T("the four rules", 18, MUTED).move_to([0, 1.15, 0])
        self.play(FadeIn(heading), run_time=0.4)
        rules = (
            "speech and language fail closed",
            "the server holds the truth",
            "every change is visible and reversible",
            "every claim says how it was measured",
        )
        xs = [-4.65, -1.55, 1.55, 4.65]
        for (i, _, colour), rule, x in zip(LAWS, rules, xs, strict=True):
            icon = _petal_icon(i, colour).move_to([x, 0.1, 0])
            label = fit(T(rule, 14, TEXT, MEDIUM), w=2.95).move_to([x, -0.75, 0])
            self.play(FadeIn(icon, shift=UP * 0.2), run_time=0.3)
            self.play(FadeIn(label), run_time=0.25)
        self.wait(1.6)
        self.sowhat("Four rules explain most of what you will see.")
        self.wait(2.4)
