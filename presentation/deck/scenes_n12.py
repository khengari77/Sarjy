"""Scene 12: the waits, before and after, plus the call-start wait. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json
from pathlib import Path

from common import *  # noqa: F403

DATA = json.loads((Path(__file__).parent / "data" / "improvement.json").read_text())
EOT, LEDGER, TURN, CALL = (DATA["stages"][i] for i in (0, 1, 2, 3))
CARD_W, CARD_H, GAP = 1.75, 1.3, 0.4
X0 = -W / 2 + 0.9 + CARD_W / 2


def _cx(i):
    return X0 + i * (CARD_W + GAP)


def _step_card(i, y, text, colour, num=None, dur=None):
    """One wait as a card at column i; optional order badge above and duration chip below."""
    box = card(CARD_W, CARD_H, fill=ELEV, stroke=colour, r=R_PANEL).move_to([_cx(i), y, 0])
    label = fit_text_in(text, CARD_W - 0.3, CARD_H - 0.3, 16, TEXT, MEDIUM, 3, ORIGIN).move_to(box)
    parts = [box, label]
    if num is not None:
        parts.append(badge(num, colour).move_to([_cx(i), y + CARD_H / 2 + 0.3, 0]))
    if dur:
        parts.append(chip(dur, colour, size=14, padx=0.2, pady=0.05).move_to([_cx(i), y - CARD_H / 2 - 0.3, 0]))
    return VGroup(*parts)


def _link(a, b, y, colour=MUTED):
    return Arrow(
        [_cx(a) + CARD_W / 2 + 0.04, y, 0],
        [_cx(b) - CARD_W / 2 - 0.04, y, 0],
        buff=0,
        color=colour,
        stroke_width=2.2,
        tip_length=0.11,
        max_tip_length_to_length_ratio=0.5,
    )


def _pad_label(text, x, y, colour, size=16):
    t = T(text, size, colour, MEDIUM)
    pad = RoundedRectangle(
        width=t.width + 0.3,
        height=t.height + 0.14,
        corner_radius=0.1,
        fill_color=BG,
        fill_opacity=1,
        stroke_width=0,
    )
    return VGroup(pad, t).move_to([x, y, 0])


class N12FixedWaits(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "III · 23 Nov to today"
    TITLE = "Fixed: the waits"
    LIT = ("Worker", "API", "Providers")

    def _swap(self, old, *new):
        anims = [FadeOut(m) for m in old]
        anims += [FadeIn(m, shift=UP * 0.1) for m in new]
        self.play(*anims, run_time=0.7)

    def build(self):
        self.begin_beat()
        old = []

        # ---- Step 1: before, every wait queued behind the one before ----------
        y1 = 0.35
        src1 = chip("problem 5 · #264 Replies felt slow", ACCENT_T, size=14, padx=0.2, pady=0.05)
        src1.move_to([-W / 2 + 0.7 + src1.width / 2, 2.1, 0])
        before = [
            ("wait for the end of speech", HEAR, EOT["display"]["before"]),
            ("turn start: many database queries", REMEMBER, TURN["display"]["before"]),
            ("command check before the model", THINK, "about 1 s"),  # src: S07 research/07 #241, 900-1400 ms
            ("wait for the budget reservation", MUTED, LEDGER["display"]["before"]),
            ("model writes first words", THINK, None),
            ("speech, then first sound", SPEAK, None),
        ]
        cards = [_step_card(i, y1, t, c, i + 1, d) for i, (t, c, d) in enumerate(before)]
        links = [_link(i, i + 1, y1) for i in range(5)]
        note = T("each wait starts only when the one before ends", 16, MUTED).move_to([0, -1.5, 0])
        self.solid(src1, note, *cards, *links)
        self.play(FadeIn(src1), run_time=0.5)
        for i, c in enumerate(cards):
            self.play(FadeIn(c, shift=RIGHT * 0.1), *([GrowArrow(links[i - 1])] if i else []), run_time=0.45)
        self.play(FadeIn(note), run_time=0.4)
        sw = self.sowhat("Each wait started only after the one before it.")
        self.wait(5.0)
        self.hold(notes="Before: one turn is a chain. Each step waited for the step before it.")
        old = [src1, note, *cards, *links, sw]

        # ---- Step 2: after, the steps that were not needed yet run in parallel ----
        after_top = [
            ("wait for the end of speech", HEAR, EOT["display"]["after"]),
            ("turn start: three queries", REMEMBER, TURN["display"]["after"]),
            ("model writes first words", THINK, None),
            ("speech, then first sound", SPEAK, None),
        ]
        xs = [0, 1, 2, 3]
        y2 = 0.5
        top = [_step_card(x, y2, t, c, None, d) for x, (t, c, d) in zip(xs, after_top, strict=True)]
        top_links = [_link(i, i + 1, y2) for i in range(3)]
        lower_y = -1.65
        low = [
            _step_card(1, lower_y, "budget reservation, not awaited", MUTED, None, None),
            _step_card(2, lower_y, "command check, alongside the model", THINK, None, None),
        ]
        ties = [
            DashedLine(
                [_cx(x), y2 - CARD_H / 2 - 0.55, 0],
                [_cx(x), lower_y + CARD_H / 2 + 0.05, 0],
                color=MUTED,
                stroke_width=1.5,
            )
            for x in (1, 2)
        ]
        tr_y = 2.0
        x_start, x_after, x_before = -W / 2 + 0.9, _cx(3) + CARD_W / 2, _cx(5) + CARD_W / 2
        track_b = Line([x_start, tr_y, 0], [x_before, tr_y, 0], color=LINE, stroke_width=4)
        track_a = Line([x_start, tr_y, 0], [x_after, tr_y, 0], color=ACCENT_T, stroke_width=4)
        saved = Line([x_after, tr_y, 0], [x_before, tr_y, 0], color=GOOD, stroke_width=4)
        brace = Brace(saved, DOWN, buff=0.08, color=GOOD)
        saved_label = _pad_label("time saved", (x_after + x_before) / 2, tr_y + 0.38, GOOD)
        src2 = chip("same turn, drawn again", MUTED, size=14, padx=0.2, pady=0.05)
        src2.move_to([x_start + src2.width / 2, tr_y + 0.55, 0])
        grp2 = [src2, track_b, track_a, saved, brace, saved_label, *top, *top_links, *low, *ties]
        self.solid(*grp2)
        self.play(*[FadeOut(m) for m in old], run_time=0.6)
        self.play(FadeIn(src2), Create(track_b), run_time=0.6)
        for i, c in enumerate(top):
            self.play(FadeIn(c, shift=RIGHT * 0.1), *([GrowArrow(top_links[i - 1])] if i else []), run_time=0.4)
        self.play(*[FadeIn(m) for m in (*low, *ties)], run_time=0.6)
        self.play(Create(track_a), run_time=0.5)
        self.play(Create(saved), FadeIn(brace), FadeIn(saved_label), run_time=0.7)
        sw = self.sowhat("Steps not needed yet now start earlier, in parallel.")
        self.wait(5.0)
        self.hold(
            notes="After: the budget reservation and the command check no longer block the model. The turn is shorter."
        )
        old = [*grp2, sw]

        # ---- Step 3: one mark per change ------------------------------------
        marks = []
        for _i, (stage, colour, name, ev) in enumerate(
            [
                (EOT, HEAR, "end-of-turn wait", "A"),
                (TURN, REMEMBER, "turn start", "B"),
                (LEDGER, MUTED, "model waits for the budget", "B"),
            ]
        ):
            d = stage["display"]
            box = card(3.7, 2.6, fill=ELEV, stroke=colour, r=R_PANEL)
            title = fit_text_in(name, 3.0, 0.4, 18, TEXT, MEDIUM, 1, ORIGIN).move_to(box.get_top() + DOWN * 0.8)
            big = T(f"-{d['reduction_pct']}%", 48, colour, BOLD).move_to(box.get_center() + DOWN * 0.1)
            span = T(f"{d['before']} to {d['after']}", 18, TEXT, MEDIUM).move_to(box.get_bottom() + UP * 0.4)
            ev_mark = evidence_mark(ev, 16).move_to(box.get_corner(UL) + np.array([0.35, -0.35, 0]))
            marks.append(VGroup(box, title, big, span, ev_mark))
        VGroup(*marks).arrange(RIGHT, buff=0.5).move_to([0, 0.2, 0])
        foot = T("A measured in production, B baseline and expected; they do not add up", 14, MUTED)
        foot.move_to([0, -1.6, 0])
        src3 = chip("one mark per change", ACCENT_T, size=14, padx=0.2, pady=0.05)
        src3.move_to([-W / 2 + 0.7 + src3.width / 2, 2.1, 0])
        self.solid(src3, foot, *marks)
        self.play(*[FadeOut(m) for m in old], run_time=0.6)
        self.play(FadeIn(src3), run_time=0.4)
        for m in marks:
            self.play(FadeIn(m, shift=UP * 0.1), run_time=0.5)
        self.play(FadeIn(foot), run_time=0.4)
        sw = self.sowhat(f"The end-of-turn wait alone is down {EOT['display']['reduction_pct']}%.")
        self.wait(5.0)
        self.hold(notes="Each change has its own mark with its evidence level. We never add them together.")
        old = [src3, foot, *marks, sw]

        # ---- Step 4: call start, before and after ---------------------------
        src4 = chip("problem 6 · #328-#331 Silence when a call starts", ACCENT_T, size=14, padx=0.2, pady=0.05)
        src4.move_to([-W / 2 + 0.7 + src4.width / 2, 2.1, 0])
        scale = 7.0 / CALL["before"]
        bx0 = -4.6
        rows = []
        for y, name, val, colour, shown in [
            (0.7, "before", CALL["before"], BAD, CALL["display"]["before"]),
            (-0.4, "after", CALL["after"], GOOD, CALL["display"]["after"]),
        ]:
            lab = T(name, 20, MUTED, MEDIUM).move_to([bx0 - 0.3, y, 0], aligned_edge=RIGHT)
            bar = RoundedRectangle(
                width=val * scale,
                height=0.55,
                corner_radius=0.12,
                fill_color=colour,
                fill_opacity=0.9,
                stroke_width=0,
            ).move_to([bx0 + val * scale / 2, y, 0])
            num = T(shown, 26, TEXT, SEMIBOLD).move_to([bx0 + val * scale + 0.3, y, 0], aligned_edge=LEFT)
            rows.append(VGroup(lab, bar, num))
        half = chip(f"about half as long (-{CALL['display']['reduction_pct']}%)", GOOD, size=20, padx=0.35, pady=0.12)
        half.move_to([0.6, 1.65, 0])
        thin = T("click to agent in the room; 2 calls before, 20 after, so thin evidence", 14, MUTED)
        thin.move_to([0, -1.3, 0])
        self.solid(src4, half, thin, *rows)
        self.play(*[FadeOut(m) for m in old], run_time=0.6)
        self.play(FadeIn(src4), run_time=0.4)
        for r in rows:
            self.play(FadeIn(r), run_time=0.6)
        self.play(FadeIn(half, shift=UP * 0.1), FadeIn(thin), run_time=0.6)
        self.sowhat("A call now starts in about half the time.")
        self.wait(5.0)
        self.hold(
            notes="Call start: about 4 seconds before, about 2 after. Only two calls before, so the evidence is thin."
        )
