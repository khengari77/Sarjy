"""Scene 13 (v3): where latency stands, the limits, next week, and the clickable site card. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json

from common import *

SITE = "https://sarjy-web-dev-otbaod.cranl.net"  # src: README.md (hosted web address)
SITE_SHOWN = "sarjy-web-dev-otbaod.cranl.net"
# The closing card, in frame units (centre x, centre y, width, height). make_html.py lays a link over it.
LINK_BOX = (2.2, -1.25, 6.6, 1.0)

HEAD = json.loads((HERE / "data/latency_v3.json").read_text())["headline"]
WIN = json.loads((HERE / "data/stages_v3.json").read_text())["windows"]
BEST, NOW = WIN["1202b"], WIN["1207"]


def _secs(ms):
    return f"{ms / 1000:.1f} s"


def _tile(big, small, color, w=3.9, h=1.9):
    box = card(w, h, fill=PANEL, stroke=color)
    b = T(big, 34, color, SEMIBOLD)
    fit(b, w=w - 0.5)
    s = fit_text_in(small, w - 0.5, 0.6, 16, TEXT, NORMAL, 2)
    VGroup(b, s).arrange(DOWN, buff=0.18).move_to(box)
    return VGroup(box, b, s)


def _list_card(heading, color, items, w=6.0, h=3.1):
    box = card(w, h, fill=PANEL, stroke=color)
    head = T(heading, 20, color, SEMIBOLD)
    lines = VGroup(*[fit_text_in(t, w - 1.3, 0.7, 16, TEXT, NORMAL, 2) for t in items])
    lines.arrange(DOWN, aligned_edge=LEFT, buff=0.3)
    dots = VGroup(*[Dot(radius=0.045, color=color).next_to(ln[0] if len(ln) else ln, LEFT, buff=0.15) for ln in lines])
    body = VGroup(lines, dots)
    head.move_to(box.get_top() + DOWN * 0.45).align_to(box, LEFT).shift(RIGHT * 0.4)
    body.next_to(head, DOWN, buff=0.35, aligned_edge=LEFT).shift(RIGHT * 0.2)
    return VGroup(box, head, body)


class S15Close(Deck):
    NUM = 13
    ACT = "Close"
    TITLE = "Where it stands, what is still wrong, and next week"
    LIT = ()

    def build(self):
        self.begin_beat()
        f, t = HEAD["from"], HEAD["to"]

        # --- step 1: where latency stands ------------------------------------------------
        tiles = VGroup(
            _tile(f"{_secs(f['p50'])} → {_secs(t['p50'])}", f"typical wait, {f['label']} to {t['label']}", ACCENT_T),
            _tile(f"{_secs(f['p95'])} → {_secs(t['p95'])}", "slow tail, the same two runs", ACCENT_T),
            _tile(
                f"{_secs(BEST['ttfa']['p50'])} / {_secs(BEST['ttfa']['p95'])}",
                "best run, 2 Dec: typical / slow tail",
                GOOD,
            ),
        ).arrange(RIGHT, buff=0.35)
        tiles.move_to([0, 0.55, 0])
        cav = T(HEAD["caveat"], 14, MUTED).next_to(tiles, DOWN, buff=0.3)
        self.solid(*tiles, cav)
        for tl in tiles:
            self.play(FadeIn(tl, shift=UP * 0.12), run_time=0.5)
            self.wait(1.2)
        self.play(FadeIn(cav), run_time=0.4)
        self.solid(self.sowhat("About half the wait is gone; today is slower than the best day."))
        self.wait(3.0)
        self.hold(
            notes=f"Typical {f['p50']:,} to {t['p50']:,} ms (−{HEAD['drop_p50_pct']}%), slow tail {f['p95']:,} to "
            f"{t['p95']:,} ms (−{HEAD['drop_p95_pct']}%), server clock. The best run was 2 Dec: "
            f"{BEST['ttfa']['p50']:,} / {BEST['ttfa']['p95']:,} ms on {BEST['n']} turns. Today's run had "
            f"{NOW['n']} turns. Against the owner's aims (1.5 s typical, 2.5 s slow tail) today is just inside both."
        )

        # --- step 2: limits and next week -------------------------------------------------
        self.play(FadeOut(Group(tiles, cav, self.sw)), run_time=0.5)
        mfc_b, mfc_n = BEST["model_first_chunk"]["p50"], NOW["model_first_chunk"]["p50"]
        limits = _list_card(
            "Still wrong, or not known",
            ERROR,
            [
                f"Since 2 Dec the model's first words take about {round((mfc_n - mfc_b) / 10) * 10} ms longer; "
                "cause not isolated",
                "One app and one database: each is a single point of failure",
                "The benchmark is one scripted account, not real users",
            ],
        ).move_to([-3.25, 0.3, 0])
        nxt = _list_card(
            "Next week",
            ACCENT_T,
            [
                "Find the first-words slowdown: longer prompt, or time of day",
                "Trial Flux turn detection to end turns sooner",
                f"Start early on more turns: today {NOW['spec_used']} of {NOW['n']}",
                "A worker region next to the users",
            ],
        ).move_to([3.25, 0.3, 0])
        self.solid(limits, nxt)
        self.play(FadeIn(limits, shift=UP * 0.12), run_time=0.6)
        self.wait(3.0)
        self.play(FadeIn(nxt, shift=UP * 0.12), run_time=0.6)
        self.solid(self.sowhat("First find today's slowdown, then cut further."))
        self.wait(3.0)
        self.hold(
            notes=f"Limits: model first chunk p50 {mfc_b} ms on 2 Dec, {mfc_n} ms today; end of turn, turn start, "
            "command and TTS first byte did not move. On 4 Dec the database disk filled and the site was down about "
            "50 minutes; restored from the 03:00 backup, no data lost. Next week, cheapest first: compare the same "
            "prompt at different hours, and today's prompt against the 2 Dec prompt; Deepgram Flux trial; "
            f"speculation was used on {NOW['spec_used']} of {NOW['n']} turns, all exact; a worker region nearer users."
        )

        # --- step 3: the close and the link -----------------------------------------------
        self.play(FadeOut(Group(limits, nxt, self.sw)), run_time=0.5)
        orb = self.make_orb(3.0).move_to([-4.4, 0.4, 0])
        cx, cy, w, h = LINK_BOX
        line = T("Measured results, stated limits. Try it yourself.", 30, TEXT, SEMIBOLD)
        fit(line, w=8.2)
        line.move_to([cx, 0.6, 0])
        link = card(w, h, fill=PANEL, stroke=ACCENT).move_to([cx, cy, 0])
        link.set_stroke(width=2.5)
        try_it = T("Try it", 20, ACCENT_T, SEMIBOLD)
        site = T(SITE_SHOWN, 26, TEXT, SEMIBOLD)
        label = VGroup(try_it, site).arrange(DOWN, aligned_edge=LEFT, buff=0.08)
        label.move_to([cx - w / 2 + 0.45 + label.width / 2, cy, 0])
        click = chip("click", ACCENT_T, size=14, padx=0.22, pady=0.08).move_to([cx + w / 2 - 0.85, cy, 0])
        link_group = VGroup(link, label, click)
        self.solid(line, link_group)
        self.play(FadeIn(orb, scale=0.9), run_time=0.6)
        orb.to("idle")
        self.play(FadeIn(line, shift=UP * 0.15), run_time=0.6)
        self.play(FadeIn(link_group), run_time=0.6)
        self.wait(6.0)
        # Last step: the player stops here; the link card opens the product in this tab.
