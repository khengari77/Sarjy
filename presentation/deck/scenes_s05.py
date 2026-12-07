"""Scene 5: the four rules behind every decision (Act I). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

# number, two-word name, one plain line, accent colour (amber is kept for the memory law only)
LAWS = (
    (1, "FAIL CLOSED", "nothing fails quietly", ERROR),
    (2, "SERVER TRUTH", "the server owns the truth", ACCENT_T),
    (3, "ACT & UNDO", "every change is reversible", REMEMBER),
    (4, "MEASURE HONESTLY", "every claim shows its evidence", GOOD),
)

# the 2x2 rule grid on the left; the demo panel sits on the right, clear of the orb
CARD_W, CARD_H, CARD_GAP = 2.85, 1.35, 0.2
GRID_X = -3.45
GRID_TOP = 2.01
ORB_CENTRE = [-3.45, -2.15, 0]

PANEL_W, PANEL_H, PANEL_CENTRE = 6.6, 4.7, [3.0, 0.05, 0]


def _rule_card(i, name, line, colour):
    """One rule card: shared badge, fitted title, and a one-line plain gloss."""
    box = card(CARD_W, CARD_H, fill=ELEV, stroke=colour, r=R_PANEL)
    bdg = badge(i, colour).move_to([box.get_left()[0] + 0.32, box.get_top()[1] - 0.33, 0])
    title = fit_text_in(name, 2.02, 0.4, size=17, color=TEXT, weight=SEMIBOLD)
    title.move_to([box.get_left()[0] + 0.58, box.get_top()[1] - 0.33, 0], aligned_edge=LEFT)
    gloss = fit_text_in(line, 2.4, 0.55, size=14, color=MUTED, weight=MEDIUM)
    gloss.move_to([box.get_left()[0] + 0.22, box.get_bottom()[1] + 0.3, 0], aligned_edge=LEFT)
    return VGroup(box, bdg, title, gloss)


class S05FourLaws(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "I · The app"
    TITLE = "Four rules behind every decision"
    LIT = ()

    def _focus(self, i):
        for j, rule in enumerate(self.cards):
            box = rule[0]
            box.set_stroke(
                LAWS[j][3], width=STROKE_STRONG + 0.3 if j == i else STROKE_THIN, opacity=1.0 if j == i else 0.55
            )
            rule[2].set_opacity(1.0 if j == i else 0.7)
            rule[3].set_opacity(1.0 if j == i else 0.6)

    def _law_fail_closed(self):
        # a call in another language reaches a gate in front of an English-only voice
        req = chip("a call in another language", HEAR, size=15).move_to([1.35, 1.75, 0])
        gate = Line([3.1, 1.35, 0], [3.1, 2.05, 0], stroke_color=BAD, stroke_width=STROKE_STRONG)
        gate_lab = T("gate", 14, MUTED).move_to([3.1, 1.12, 0])
        box = card(2.4, 0.68, fill=PANEL).move_to([4.85, 1.7, 0])
        voice_lab = T("English-only voice", 14, TEXT, MEDIUM).move_to(box)
        stamp = tag("no silent fallback", BAD).move_to([4.85, 0.9, 0])

        # speech is paid for before any text is sent to the voice
        charge = T("speech is charged before it is spoken", 14, MUTED).move_to([1.35, 0.1, 0])
        bar_bg = RoundedRectangle(
            width=2.5,
            height=0.14,
            corner_radius=0.07,
            fill_color=ELEV,
            fill_opacity=1,
            stroke_width=0,
        ).move_to([1.15, -0.65, 0])
        bar_fill = RoundedRectangle(
            width=2.42,
            height=0.08,
            corner_radius=0.04,
            fill_color=ACCENT,
            fill_opacity=1,
            stroke_width=0,
        )
        bar_fill.move_to([bar_bg.get_left()[0] + 0.04 + bar_fill.width / 2, bar_bg.get_center()[1], 0])
        ledger_lab = T("ledger", 14, MUTED).move_to([0.05, -0.3, 0], aligned_edge=LEFT)
        line_card = card(0.95, 0.42, fill=PANEL, r=0.1).move_to([3.6, -0.65, 0])
        lines = VGroup(
            *[
                Rectangle(width=0.62, height=0.035, fill_color=MUTED, fill_opacity=0.55, stroke_width=0).move_to(
                    [3.6, -0.65 + dy, 0]
                )
                for dy in (0.09, 0.0, -0.09)
            ]
        )
        line = VGroup(line_card, lines)
        line_lab = T("reply text", 14, MUTED).move_to([3.6, -0.2, 0])
        voice = chip("voice", SPEAK, size=14).move_to([5.35, -0.65, 0])
        arrow = DashedLine([4.25, -0.65, 0], [4.7, -0.65, 0], stroke_color=MUTED, stroke_width=1.4, dash_length=0.06)
        scope = T("the wrong language is never spoken", 14, MUTED).move_to([0.05, -1.25, 0], aligned_edge=LEFT)

        self.play(FadeIn(req), FadeIn(gate), FadeIn(gate_lab), FadeIn(box), FadeIn(voice_lab), run_time=0.6)
        self.orb.to("error")
        self.play(gate.animate.set_stroke(BAD, width=4.0), run_time=0.35)
        self.play(FadeIn(stamp, scale=1.6), run_time=0.45)
        self.wait(0.3)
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
        self.play(GrowFromEdge(bar_fill, LEFT), run_time=1.0)
        self.play(line.animate.move_to([4.0, -0.65, 0]), line_lab.animate.move_to([4.0, -0.2, 0]), run_time=0.9)
        self.wait(0.8)
        self.play(FadeIn(scope), run_time=0.4)
        return VGroup(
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
        # many thin workers fan in to one server trunk that writes the truth
        ys = [1.55, 1.0, 0.45, -0.1, -0.65]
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
                ).move_to([0.35, y, 0])
                for y in ys
            ]
        )
        fans = VGroup(
            *[
                CubicBezier(
                    [0.41, y, 0],
                    [0.95, y, 0],
                    [1.15, 0.3, 0],
                    [1.65, 0.3, 0],
                    stroke_color=MUTED,
                    stroke_width=1.3,
                )
                for y in ys
            ]
        )
        worker_lab = T("many thin worker pipes", 14, MUTED).move_to([0.0, -1.35, 0], aligned_edge=LEFT)
        junction = Dot([1.65, 0.3, 0], radius=0.065, color=TEXT)
        trunk = Line([1.65, 0.3, 0], [3.2, 0.3, 0], stroke_color=ACCENT_T, stroke_width=6)
        trunk_lab = T("server", 14, ACCENT_T, SEMIBOLD).move_to([2.45, 0.52, 0])
        body = card(2.6, 2.2, fill=PANEL, opacity=0.9).move_to([4.8, 0.25, 0])
        stamp = tag("context hash", GOOD).move_to([4.8, 1.04, 0])
        notebook = card(1.55, 1.0, fill=ELEV, stroke=TEXT, r=0.12).move_to([4.8, 0.2, 0])
        spine = Line([4.15, -0.2, 0], [4.15, 0.7, 0], stroke_color=MUTED, stroke_width=1.4)
        rows = VGroup(
            *[
                Rectangle(width=0.9, height=0.035, fill_color=MUTED, fill_opacity=0.45, stroke_width=0).move_to(
                    [4.95, 0.55 - 0.2 * k, 0]
                )
                for k in range(3)
            ]
        )
        notebook_lab = T("notebook", 14, MUTED).move_to([4.8, -0.52, 0])
        pulse = Dot([1.65, 0.3, 0], radius=0.06, color=TEXT)

        self.play(FadeIn(worker_lab), run_time=0.35)
        self.play(LaggedStart(*[GrowFromEdge(p, UP) for p in pipes], lag_ratio=0.12, run_time=1.0))
        self.play(LaggedStart(*[Create(f) for f in fans], lag_ratio=0.1), run_time=0.8)
        self.play(FadeIn(junction), GrowFromPoint(trunk, [1.65, 0.3, 0]), FadeIn(trunk_lab), run_time=0.65)
        self.play(FadeIn(body), FadeIn(notebook), FadeIn(spine), FadeIn(rows), FadeIn(notebook_lab), run_time=0.6)
        self.play(FadeIn(pulse), pulse.animate.move_to([3.5, 0.3, 0]), run_time=0.9)
        self.play(FadeOut(pulse), FadeIn(stamp), run_time=0.4)
        self.wait(1.0)
        return VGroup(
            pipes,
            fans,
            worker_lab,
            junction,
            trunk,
            trunk_lab,
            body,
            stamp,
            notebook,
            spine,
            rows,
            notebook_lab,
        )

    def _law_act_undo(self):
        # a remembered fact shows a toast; Undo takes it back
        toast = card(5.6, 1.2, fill=PANEL, stroke=REMEMBER).move_to([3.0, 0.9, 0])
        title = T("Remembered", 20, TEXT, SEMIBOLD).move_to([0.5, 1.15, 0], aligned_edge=LEFT)
        sub = T("a fact you told it", 14, MUTED).move_to([0.5, 0.75, 0], aligned_edge=LEFT)
        undo = chip("Undo", REMEMBER, size=15).move_to([5.0, 0.9, 0])
        target = undo.get_center() + RIGHT * 0.35
        cursor = Dot([5.9, -1.4, 0], radius=0.08, color=TEXT)
        tap = Circle(radius=0.18, stroke_color=REMEMBER, stroke_width=2).move_to(target)
        offsets = (
            LEFT * 1.9 + UP * 0.4,
            LEFT * 0.9 + DOWN * 0.45,
            RIGHT * 0.5 + UP * 0.5,
            RIGHT * 1.7 + DOWN * 0.25,
            RIGHT * 1.0 + DOWN * 0.4,
            LEFT * 0.3 + UP * 0.2,
        )
        puffs = VGroup(*[Dot([3.0, 0.9, 0] + off, radius=0.05, color=REMEMBER) for off in offsets])
        puffs.set_opacity(0.7)
        undone = T("Undone", 20, TEXT, SEMIBOLD).move_to(title, aligned_edge=LEFT)
        reversed_sub = T("the fact is no longer saved", 14, MUTED).move_to(sub, aligned_edge=LEFT)
        note = T("one tap reverses any change", 14, MUTED).move_to([3.0, -0.05, 0])

        self.orb.to("memory")
        self.play(FadeIn(toast, shift=UP * 0.25), FadeIn(title), FadeIn(sub), FadeIn(undo), run_time=0.8)
        self.wait(0.7)
        self.play(cursor.animate.move_to(target), run_time=0.9)
        self.play(FadeIn(tap, scale=0.4), run_time=0.25)
        self.play(tap.animate.scale(3.0).set_opacity(0), run_time=0.4)
        self.add(puffs)
        self.play(
            Transform(title, undone),
            Transform(sub, reversed_sub),
            FadeOut(undo),
            FadeOut(cursor),
            LaggedStart(
                *[p.animate.shift(off * 2.5).set_opacity(0) for p, off in zip(puffs, offsets, strict=True)],
                lag_ratio=0.04,
            ),
            run_time=1.0,
        )
        self.play(FadeIn(note, shift=UP * 0.12), run_time=0.5)
        self.wait(1.0)
        return VGroup(toast, title, sub, note)

    def _law_measure_honestly(self):
        # a claim carries its evidence letter, and the aim line stays when it is missed
        claim = card(4.8, 0.9, fill=PANEL).move_to([2.55, 1.6, 0])
        claim_lab = T("claim", 14, MUTED).move_to([0.45, 1.78, 0], aligned_edge=LEFT)
        claim_txt = T("the wait is shorter", 17, TEXT, MEDIUM).move_to([0.45, 1.43, 0], aligned_edge=LEFT)
        mark = evidence_mark("A", size=16).move_to([4.5, 1.6, 0])
        stamp_note = T("measured before and after", 14, MUTED).move_to([2.55, 0.9, 0])

        base = Line([-0.05, -1.7, 0], [6.05, -1.7, 0], stroke_color=LINE, stroke_width=1.2)
        aim = DashedLine([-0.05, -0.75, 0], [6.05, -0.75, 0], stroke_color=ACCENT_T, stroke_width=2.0, dash_length=0.12)
        aim_lab = T("aim", 14, ACCENT_T, SEMIBOLD).move_to([5.95, -0.5, 0], aligned_edge=RIGHT)
        now = Rectangle(width=0.5, height=0.55, fill_color=ACCENT_T, fill_opacity=0.85, stroke_width=0)
        now.move_to([1.2, -1.425, 0])
        now_lab = T("now", 14, MUTED).move_to([1.2, -1.93, 0])
        gap = DashedLine([1.2, -1.15, 0], [1.2, -0.75, 0], stroke_color=MUTED, stroke_width=1.2, dash_length=0.05)
        missed = T("not reached", 14, MUTED).move_to([1.45, -0.5, 0], aligned_edge=LEFT)
        legend = T("A measured · B baseline + expected · C counted", 14, MUTED).move_to(
            [2.1, -1.93, 0], aligned_edge=LEFT
        )

        self.play(FadeIn(claim), run_time=0.35)
        self.play(FadeIn(claim_lab), FadeIn(claim_txt), run_time=0.4)
        self.play(
            Create(base),
            Create(aim),
            FadeIn(aim_lab),
            GrowFromEdge(now, DOWN),
            FadeIn(now_lab),
            run_time=1.0,
        )
        self.orb.to("thinking")
        self.wait(0.9)
        self.play(FadeIn(mark, scale=1.8), run_time=0.45)
        self.play(FadeIn(stamp_note), FadeIn(gap), FadeIn(missed), FadeIn(legend), run_time=0.65)
        self.wait(1.9)
        self.orb.to("idle")
        return VGroup(
            claim,
            claim_lab,
            claim_txt,
            mark,
            stamp_note,
            base,
            aim,
            aim_lab,
            now,
            now_lab,
            gap,
            missed,
            legend,
        )

    def _recap_item(self, i, line, colour):
        box = card(2.9, 1.4, fill=ELEV, stroke=colour, r=R_PANEL)
        bdg = badge(i, colour).move_to([0, 0.38, 0])
        lab = fit_text_in(line, 2.45, 0.85, size=15, color=TEXT, weight=MEDIUM).move_to([0, -0.3, 0])
        return VGroup(box, bdg, lab)

    def build(self):
        self.begin_beat()
        self._base_slide_config = BaseSlideConfig(auto_next=False)  # law 1 also ends on a click

        # the 2x2 rule grid, left; the orb sits clear below it
        self.cards = []
        for k, (i, name, line, colour) in enumerate(LAWS):
            rule = _rule_card(i, name, line, colour)
            col, row = k % 2, k // 2
            rule.move_to(
                [
                    GRID_X + (col - 0.5) * (CARD_W + CARD_GAP),
                    GRID_TOP - CARD_H / 2 - row * (CARD_H + CARD_GAP),
                    0,
                ]
            )
            self.cards.append(rule)
            self.add(rule)
        self.solid(*self.cards)

        self.orb = self.make_orb(1.6, "idle").move_to(ORB_CENTRE)
        self.orb.set_z_index(2)
        self.solid(self.orb)
        self.play(FadeIn(VGroup(*self.cards), shift=UP * 0.15), FadeIn(self.orb, scale=0.9), run_time=0.9)
        self.wait(0.9)

        panel = card(PANEL_W, PANEL_H, fill=ELEV, opacity=0.35).move_to(PANEL_CENTRE)
        panel.set_stroke(opacity=0.6)
        self.layer(panel)
        self.play(FadeIn(panel, shift=LEFT * 0.2), run_time=0.6)

        # step 1: fail closed
        self._focus(0)
        g1 = self._law_fail_closed()
        self.solid(g1)
        self.wait(1.2)
        self.hold(
            notes="Fail closed: a call in the wrong language is stopped, and speech is paid for before it is spoken."
        )

        # step 2: the server owns the truth
        self.play(FadeOut(g1), run_time=0.5)
        self._focus(1)
        self.orb.to("thinking")
        g2 = self._law_server_truth()
        self.solid(g2)
        self.wait(1.2)
        self.hold(notes="The worker is a thin pipe; the server compiles what Sarjy knows and stamps it with a hash.")

        # step 3: act, show, undo
        self.play(FadeOut(g2), run_time=0.5)
        self._focus(2)
        g3 = self._law_act_undo()
        self.solid(g3)
        self.wait(1.2)
        self.hold(notes="Every memory change shows a toast with Undo; undo reverses it.")

        # step 4: measure honestly
        self.play(FadeOut(g3), run_time=0.5)
        self._focus(3)
        g4 = self._law_measure_honestly()
        self.solid(g4)
        self.wait(1.2)
        self.hold(notes="Every claim carries its evidence letter; the aim line stays up when we miss it.")

        # recap, natural end
        self.play(FadeOut(panel), FadeOut(g4), FadeOut(self.orb), FadeOut(VGroup(*self.cards)), run_time=0.8)
        heading = T("the four rules", 18, MUTED).move_to([0, 1.2, 0])
        self.play(FadeIn(heading), run_time=0.4)
        rules = (
            "speech and language fail closed",
            "the server holds the truth",
            "every change is visible and reversible",
            "every claim says how it was measured",
        )
        xs = [-4.8, -1.6, 1.6, 4.8]
        recap = VGroup()
        for (i, _, _, colour), rule, x in zip(LAWS, rules, xs, strict=True):
            item = self._recap_item(i, rule, colour).move_to([x, 0, 0])
            recap.add(item)
            self.play(FadeIn(item, shift=UP * 0.15), run_time=0.3)
        self.solid(heading, recap)
        self.wait(1.2)
        self.sowhat("Four rules explain most of what you will see.")
        self.wait(2.2)
