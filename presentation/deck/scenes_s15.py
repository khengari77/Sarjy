"""Scene 15: next experiments, the honest ledger, and the close (with the clickable site card). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json

from common import *

SITE = "https://sarjy-web-dev-otbaod.cranl.net"  # src: README.md (hosted web address)
SITE_SHOWN = "sarjy-web-dev-otbaod.cranl.net"
# The closing card, in frame units (centre x, centre y, width, height). make_html.py lays a link over it.
LINK_BOX = (2.2, -1.25, 6.6, 1.0)

SCEN = json.loads((HERE / "data/scenarios.json").read_text())["rows"]  # src: data/scenarios.json (estimates)
IMPR = json.loads((HERE / "data/improvement.json").read_text())["vs"]["first_record"]


def _secs(ms):
    return f"{ms / 1000:.1f} s"


class S15Close(Deck):
    NUM = 15
    ACT = "III · 23 Nov to today"
    TITLE = "Results, limits, and how to try it"
    LIT = ()

    def build(self):
        self.begin_beat()
        self._base_slide_config.notes = (
            "Five experiments, cheapest first. Every saving is an estimate subtracted from the measured turn; "
            "only today's number was measured."
        )

        # --- step 1: the next experiments, as estimates --------------------------------
        plan = [
            ("Today, measured", SCEN[0], "measured"),
            ("Shorter end-of-turn silence", SCEN[1], "estimate"),
            ("Cheaper conversation lock", SCEN[2], "estimate"),
            ("Both, and start the reply earlier", SCEN[4], "estimate"),
            ("Edge and database next to the API", SCEN[6], "hypothetical"),
        ]
        label_x, bar_x0, per_s = -6.6, -2.85, 2.3
        ys = [1.7, 1.06, 0.42, -0.22, -0.86]

        warn = chip("estimates: none of this is built yet", REMEMBER, size=14).move_to([4.2, 2.3, 0])
        aim_x = bar_x0 + 1.5 * per_s
        aim = VGroup(
            DashedLine([aim_x, 1.9, 0], [aim_x, -1.15, 0], stroke_color=MUTED, stroke_width=2, dash_length=0.12),
            T("our aim, 1.5 s", 14, MUTED).move_to([aim_x, 2.3, 0]),
        )
        bars = []
        for (label, row, kind), y in zip(plan, ys, strict=True):
            width = row["p50"] / 1000 * per_s
            lab = fit_text_in(label, 3.5, 0.5, size=16, color=TEXT if kind == "measured" else MUTED, weight=MEDIUM)
            lab.move_to([label_x, y, 0], aligned_edge=LEFT)
            if kind == "measured":
                bar = Rectangle(width=width, height=0.4, fill_color=ACCENT_T, fill_opacity=0.95, stroke_width=0)
            elif kind == "estimate":
                bar = Rectangle(
                    width=width,
                    height=0.4,
                    fill_color=ACCENT_T,
                    fill_opacity=0.4,
                    stroke_color=ACCENT_T,
                    stroke_width=1.5,
                )
            else:
                bar = DashedVMobject(
                    Rectangle(width=width, height=0.4, stroke_color=MUTED, stroke_width=2, fill_opacity=0),
                    num_dashes=60,
                )
            bar.move_to([bar_x0 + width / 2, y, 0])
            val = T(_secs(row["p50"]), 18, TEXT, SEMIBOLD).move_to([1.45, y, 0], aligned_edge=LEFT)
            bars.append(VGroup(lab, bar, val))
        legend = VGroup(
            *[
                VGroup(
                    Square(0.15, fill_color=ACCENT_T, fill_opacity=o, stroke_color=ACCENT_T, stroke_width=1),
                    T(t, 14, MUTED),
                ).arrange(RIGHT, buff=0.1)
                for o, t in ((0.95, "measured"), (0.4, "estimate"), (0.0, "hypothetical"))
            ]
        ).arrange(RIGHT, buff=0.5)
        legend.move_to([-0.4, -1.55, 0])

        self.solid(warn, legend, *bars)
        self.layer(aim)
        self.play(FadeIn(warn, shift=LEFT * 0.1), run_time=0.4)
        self.play(FadeIn(aim), FadeIn(legend), run_time=0.5)
        for b in bars:
            self.play(FadeIn(b, shift=RIGHT * 0.15), run_time=0.55)
            self.wait(1.6)
        self.sowhat("The next experiments are written down, cheapest first. We have not built them yet.")
        self.solid(self.sw)
        self.wait(3.0)
        self.hold(notes="An honest ledger: what worked, what did not, what we do not know yet.")

        # --- step 2: an honest ledger of results ---------------------------------------
        self.play(FadeOut(Group(*bars, aim, legend, warn, self.sw)), run_time=0.6)
        cols = [
            (
                "What worked",
                GOOD,
                ["Typical wait down 44%", "End-of-turn wait down 32%", "Call start about half as long"],
            ),
            (
                "What did not, or cost us",
                BAD,
                [
                    "Slow tail is still 3.4 s",
                    "Preemptive generation split turns in two: off",
                    "A quarter second per call, cause unproven",
                ],
            ),
            (
                "What we do not know yet",
                REMEMBER,
                [
                    "Real users: the run is scripted, one account",
                    "Whether the estimates hold once built",
                    "First bucket was about 8 turns",
                ],
            ),
        ]
        cards = VGroup()
        for i, (heading, color, items) in enumerate(cols):
            x = -4.6 + i * 4.6
            box = card(4.0, 4.4, fill=PANEL, stroke=color).move_to([x, -0.1, 0])
            head = T(heading, 20, color, SEMIBOLD)
            fit(head, w=2.75)
            head = VGroup(badge(i + 1, color), head).arrange(RIGHT, buff=0.18)
            head.move_to([x - 2.0 + 0.3 + head.width / 2, 2.1 - 0.35, 0])
            lines = VGroup(*[fit_text_in(t, 3.2, 1.2, size=20, max_lines=3) for t in items])
            lines.arrange(DOWN, aligned_edge=LEFT, buff=0.55)
            lines.next_to(head, DOWN, buff=0.3, aligned_edge=LEFT)
            cards.add(VGroup(box, head, lines))
        self.solid(*cards)
        for c in cards:
            self.play(FadeIn(c, shift=UP * 0.15), run_time=0.55)
            self.wait(2.2)
        self.sowhat("Results with their limits stated.")
        self.solid(self.sw)
        self.wait(3.0)
        self.hold(notes="Measured results, stated limits. The link opens the product.")
        self.play(FadeOut(Group(cards, self.sw)), run_time=0.6)

        # --- step 3: recap and the link ------------------------------------------------
        orb = self.make_orb(3.0).move_to([-4.4, 0.6, 0])
        pct = T(f"−{IMPR['p50_faster_pct']:.0f}%", 110, ACCENT_T, SEMIBOLD).move_to([2.4, 1.65, 0])
        cap = T(f"typical wait, {_secs(IMPR['baseline_p50'])} to {_secs(1769)}", 22, TEXT, MEDIUM).move_to(
            [2.4, 0.9, 0]
        )
        caveat = chip("first bucket: about 8 turns · now: about 120 scripted turns", MUTED, size=14).move_to(
            [2.4, 0.35, 0]
        )
        self.solid(pct, cap, caveat)
        self.play(FadeIn(orb, scale=0.9), run_time=0.6)
        orb.to("idle")
        self.play(FadeIn(pct, shift=UP * 0.2), run_time=0.7)
        self.play(FadeIn(cap), FadeIn(caveat), run_time=0.5)
        self.wait(3.0)

        cx, cy, w, h = LINK_BOX
        link = card(w, h, fill=PANEL, stroke=ACCENT).move_to([cx, cy, 0])
        link.set_stroke(width=2.5)
        try_it = T("Try it", 20, ACCENT_T, SEMIBOLD)
        site = T(SITE_SHOWN, 26, TEXT, SEMIBOLD)
        label = VGroup(try_it, site).arrange(DOWN, aligned_edge=LEFT, buff=0.08)
        label.move_to([cx - w / 2 + 0.45 + label.width / 2, cy, 0])
        click = chip("click", ACCENT_T, size=14, padx=0.22, pady=0.08).move_to([cx + w / 2 - 0.85, cy, 0])
        link_group = VGroup(link, label, click)
        line = T("Measured results, stated limits. Try it yourself.", 30, TEXT, SEMIBOLD)
        fit(line, w=8.2)
        line.move_to([cx, -0.4, 0])
        self.solid(line, link_group)
        self.play(FadeIn(line, shift=UP * 0.15), run_time=0.6)
        self.play(FadeIn(link_group), run_time=0.6)
        self.wait(6.0)
