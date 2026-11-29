"""Scene 15: growth, next experiments, close (with the clickable site card). See ../SCENE_PLAN.md."""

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


def _num_chip(n, color=ACCENT_T):
    dot = Circle(radius=0.17, fill_color=color, fill_opacity=1, stroke_width=0)
    return VGroup(dot, T(str(n), 15, BG, SEMIBOLD).move_to(dot))


def _ceiling(n, big, small, x):
    box = card(3.9, 1.5, fill=PANEL).move_to([x, -0.9, 0])
    chip_n = _num_chip(n).move_to([x - 1.65, -0.38, 0])
    head = T(big, 28, TEXT, SEMIBOLD)
    sub = T(small, 16, MUTED)
    fit(sub, w=3.4)
    block = VGroup(head, sub).arrange(DOWN, aligned_edge=LEFT, buff=0.1)
    block.move_to([x + 0.1, -0.95, 0])
    block.align_to(box, LEFT).shift(RIGHT * 0.4)
    return VGroup(box, chip_n, block)


class S15Close(Deck):
    NUM = 15
    ACT = "IV · The design"
    TITLE = "Growth, what is next, and how to check"
    LIT = ()

    def build(self):
        self.begin_beat()
        self._base_slide_config.notes = (
            "Per-turn work is flat: a fixed window of recent turns. What runs out first is call minutes, "
            "then database connections, then snapshot storage."
        )

        # --- step 1: the work per turn stays flat; what runs out first -----------------
        rows = []
        for label, total, y in (("a short chat", 8, 2.0), ("a long chat", 36, 1.35)):
            name = T(label, 16, MUTED).move_to([-6.5, y, 0], aligned_edge=LEFT)
            blocks = VGroup(
                *[
                    Rectangle(width=0.17, height=0.3, fill_color=LINE, fill_opacity=1, stroke_width=0)
                    for _ in range(total)
                ]
            ).arrange(RIGHT, buff=0.05)
            blocks.move_to([-3.0, y, 0], aligned_edge=LEFT)
            reads = min(20, total)
            lit = VGroup(*blocks[total - reads :])
            tag = T(f"reads {reads} turns", 16, ACCENT_T, MEDIUM).next_to(blocks, RIGHT, buff=0.3)
            rows.append((name, blocks, lit, tag))
        for name, blocks, lit, tag in rows:
            self.play(FadeIn(name), FadeIn(blocks), run_time=0.5)
            self.play(lit.animate.set_fill(ACCENT_T, 1), FadeIn(tag, shift=LEFT * 0.1), run_time=0.6)
        self.wait(2.6)

        head = T("what runs out first, in order", 18, MUTED, MEDIUM).move_to([-6.5, 0.38, 0], aligned_edge=LEFT)
        c1 = _ceiling(1, "1,000 minutes", "of calls a month", -4.3)
        c2 = _ceiling(2, "about 20 of 60", "database connections in use", 0.0)
        c3 = _ceiling(3, "22 MB", "for about 4,500 turns of snapshots", 4.3)
        third = Rectangle(width=3.4, height=0.07, fill_color=LINE, fill_opacity=1, stroke_width=0)
        third.move_to([0.0 + 0.1, -1.5, 0])
        used = Rectangle(width=3.4 / 3, height=0.07, fill_color=ACCENT_T, fill_opacity=1, stroke_width=0)
        used.align_to(third, LEFT).align_to(third, DOWN)
        self.play(FadeIn(head), run_time=0.4)
        for c in (c1, c2, c3):
            self.play(FadeIn(c, shift=UP * 0.15), run_time=0.5)
            self.wait(0.8)
        self.play(FadeIn(third), FadeIn(used), run_time=0.4)
        self.wait(2.0)
        self.sowhat("Work per turn stays flat as chats grow; the limits are minutes, connections, storage.")
        self.wait(3.0)
        self.hold(notes="Next: what we would try, with the honest status of each number.")

        # --- step 2: next experiments, as estimates ------------------------------------
        everything = Group(
            *[m for r in rows for m in r[:2]],
            *[r[3] for r in rows],
            head,
            c1,
            c2,
            c3,
            third,
            used,
            self.sw,
        )
        self.play(FadeOut(everything), run_time=0.6)

        plan = [
            ("Today, measured", SCEN[0], "measured"),
            ("Shorter end-of-turn silence", SCEN[1], "estimate"),
            ("Cheaper conversation lock", SCEN[2], "estimate"),
            ("Both, and start the reply earlier", SCEN[4], "estimate"),
            ("Edge and database next to the API", SCEN[6], "hypothetical"),
        ]
        x0, per_s = -1.0, 3.6
        ys = [1.85, 1.1, 0.35, -0.4, -1.15]
        warn = chip("estimates: none of this is built yet", REMEMBER, size=14).move_to([-0.6, 2.62, 0])
        self.play(FadeIn(warn, shift=LEFT * 0.1), run_time=0.4)
        aim_x = x0 + 1.5 * per_s
        aim = DashedLine([aim_x, 2.25, 0], [aim_x, -1.55, 0], stroke_color=MUTED, stroke_width=2, dash_length=0.12)
        aim_tag = T("our aim", 14, MUTED).move_to([aim_x, 2.45, 0])
        bars = []
        for (label, row, kind), y in zip(plan, ys, strict=True):
            width = row["p50"] / 1000 * per_s
            lab = T(label, 16, TEXT if kind == "measured" else MUTED, MEDIUM)
            fit(lab, w=5.2)
            lab.move_to([x0 - 0.2 - lab.width / 2, y, 0])
            if kind == "measured":
                bar = Rectangle(width=width, height=0.42, fill_color=ACCENT_T, fill_opacity=0.95, stroke_width=0)
            elif kind == "estimate":
                bar = Rectangle(
                    width=width,
                    height=0.42,
                    fill_color=ACCENT_T,
                    fill_opacity=0.4,
                    stroke_color=ACCENT_T,
                    stroke_width=1.5,
                )
            else:
                bar = DashedVMobject(
                    Rectangle(width=width, height=0.42, stroke_color=MUTED, stroke_width=2, fill_opacity=0),
                    num_dashes=60,
                )
            bar.move_to([x0 + width / 2, y, 0])
            val = T(_secs(row["p50"]), 18, TEXT, SEMIBOLD).next_to(bar, RIGHT, buff=0.18)
            val = VGroup(BackgroundRectangle(val, color=BG, fill_opacity=1, buff=0.06), val)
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
        legend.move_to([0, -1.85, 0])
        self.play(FadeIn(aim), FadeIn(aim_tag), FadeIn(legend), run_time=0.5)
        for b in bars:
            self.play(FadeIn(b, shift=RIGHT * 0.15), run_time=0.55)
            self.wait(1.6)
        self.wait(2.0)
        sw2 = self.sowhat("The next experiments are written down, cheapest first. We have not built them yet.")
        self.wait(3.0)
        self.hold(notes="An honest ledger: what worked, what did not, what we do not know yet.")

        # --- step 2b: an honest ledger of results ---------------------------------------
        self.play(FadeOut(Group(*bars, aim, aim_tag, legend, warn, sw2)), run_time=0.6)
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
        cards = Group()
        for i, (heading, color, items) in enumerate(cols):
            x = -4.5 + i * 4.5
            box = card(4.1, 3.3, fill=PANEL, stroke=color).move_to([x, 0.2, 0])
            head = T(heading, 22, color, SEMIBOLD)
            lines = VGroup(*[T(t, 17, TEXT) for t in items])
            for ln in lines:
                fit(ln, w=3.6)
            lines.arrange(DOWN, aligned_edge=LEFT, buff=0.28)
            block = VGroup(head, lines).arrange(DOWN, aligned_edge=LEFT, buff=0.35)
            block.move_to(box).align_to(box, LEFT).shift(RIGHT * 0.3)
            cards.add(VGroup(box, block))
        for c in cards:
            self.play(FadeIn(c, shift=UP * 0.15), run_time=0.55)
            self.wait(2.4)
        sw3 = self.sowhat("Results with their limits stated.")
        self.wait(3.0)
        self.hold(notes="Measured results, stated limits. The link opens the product.")
        self.play(FadeOut(Group(cards, sw3)), run_time=0.6)

        # --- step 3: recap and the link ------------------------------------------------
        orb = self.make_orb(3.0).move_to([-4.4, 0.5, 0])
        pct = T(f"−{IMPR['p50_faster_pct']:.0f}%", 110, ACCENT_T, SEMIBOLD).move_to([2.2, 1.7, 0])
        cap = T(f"typical wait, {_secs(IMPR['baseline_p50'])} to {_secs(1769)}", 22, TEXT, MEDIUM).move_to(
            [2.2, 0.75, 0]
        )
        caveat = chip("first bucket: about 8 turns · now: about 120 scripted turns", MUTED, size=14).move_to(
            [2.2, 0.15, 0]
        )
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
        line = T("Measured results, stated limits. Try it yourself.", 30, TEXT, SEMIBOLD)
        fit(line, w=8.2)
        line.move_to([cx, -0.4, 0])
        self.play(FadeIn(line, shift=UP * 0.15), run_time=0.6)
        self.play(FadeIn(VGroup(link, label, click)), run_time=0.6)
        self.wait(6.0)
