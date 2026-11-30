"""Scene 9: the week on a timeline, then by theme. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from common import *  # noqa: F403

HERE = Path(__file__).parent
PRS = json.loads((HERE / "data/prs_since_1119.json").read_text())
BY_NUMBER = {p["number"]: p for p in PRS}
AUDIT = (HERE / "../research/07-latency-pr-audit.md").read_text()

# Theme names are kept plain; the data file's categories only pick the colour and the size.
NAMES = {
    "Latency": "faster replies",
    "Memory and context": "memory",
    "Interface": "screens",
    "Voice commands": "voice commands",
    "Reliability": "reliability",
    "Accounts and access": "accounts",
    "Cleanup and tests": "cleanup",
    "Providers": "voices and models",
    "Wordle": "Wordle",
}
# (colour, fill opacity): the five hop colours keep their meaning; the rest are muted line tones.
COLOURS = {
    "Latency": (ACCENT_T, 0.9),
    "Memory and context": (REMEMBER, 0.9),
    "Interface": (HEAR, 0.9),
    "Voice commands": (THINK, 0.9),
    "Reliability": (SPEAK, 0.9),
    "Accounts and access": (MUTED, 0.42),
    "Cleanup and tests": (MUTED, 0.28),
    "Providers": (LINE, 0.9),
    "Wordle": (LINE, 0.62),
}
HOP = {"Latency", "Memory and context", "Interface", "Voice commands", "Reliability"}

# Shortened only by cutting words off the end of the title in the data file.
HEADLINES = {
    "Latency": [
        (354, "Worker: end-of-turn VAD silence configurable"),
        (357, "Worker: the model call no longer waits for the budget reservation"),
        (359, "Worker call start: bootstrap in parallel with connect"),
    ],
    "Memory and context": [
        (281, "Memory mode: off / ask / auto setting"),
        (284, "Change toast (web): Remembered chip with Undo"),
        (285, "Forget really forgets in this chat"),
    ],
    "Interface": [
        (327, "Web: AA contrast tokens and light-theme orb colours"),
        (344, "Calm centre: one quiet status line, plain caption"),
        (349, "Memory becomes a popup: header launcher, dialog"),
    ],
}

TOTAL = len(PRS)
COUNTS = Counter(p["category"] for p in PRS)
CATS = [c for c, _ in COUNTS.most_common()]
SHARES = {c: COUNTS[c] / TOTAL for c in CATS}

# One plain-word chip per day, from the largest themes of that day in data/prs_since_1119.json.
DAY_CHIPS = (
    (23, "accounts, cleanup", "Accounts and access"),
    (24, "faster replies", "Latency"),
    (25, "memory", "Memory and context"),
    (26, "memory", "Memory and context"),
    (27, "memory, screens", "Memory and context"),
    (28, "reliability, speed", "Reliability"),
    (29, "faster replies", "Latency"),
)
TODAY = 30

# Count the audit's measurement tools inside the latency theme, to confirm the "about a third" note.
_measure = set()
_in = False
for line in AUDIT.splitlines():
    if line.startswith("## Measurement/diagnostic PRs"):
        _in = True
        continue
    if _in and line.startswith("## "):
        break
    if _in:
        _measure.update(int(n) for n in re.findall(r"#(\d+)", line))
MEASURED = sum(1 for n in _measure if BY_NUMBER.get(n, {}).get("category") == "Latency")
MEASURED_SHARE = MEASURED / COUNTS["Latency"]
SHOW_NOTE = 0.28 <= MEASURED_SHARE <= 0.40


def _split(items, x0, y0, x1, y1, out):
    """Squarish treemap: split the long side, at the point nearest half the area."""
    if len(items) == 1:
        out.append((items[0][0], (x0, y0, x1, y1)))
        return
    total = sum(v for _, v in items)
    best, cut, acc = 9.0, 1, 0.0
    for i in range(1, len(items)):
        acc += items[i - 1][1]
        score = abs(acc / total - 0.5)
        if score < best:
            best, cut = score, i
    left, right = items[:cut], items[cut:]
    frac = sum(v for _, v in left) / total
    if x1 - x0 >= y1 - y0:
        xm = x0 + (x1 - x0) * frac
        _split(left, x0, y0, xm, y1, out)
        _split(right, xm, y0, x1, y1, out)
    else:
        ym = y0 + (y1 - y0) * frac
        _split(left, x0, y0, x1, ym, out)
        _split(right, x0, ym, x1, y1, out)


def _label(name, w, h):
    """The plain name, wrapped at word boundaries and fitted inside the tile; never clipped."""
    for size in (34, 30, 26, 22, 20, 18, 17, 16, 15, 14):
        try:
            return fit_text_in(name, w - 0.24, h - 0.24, size=size, max_lines=3)
        except ValueError:
            continue
    raise ValueError(f"no label fits {name!r} in {w:.2f} x {h:.2f}")


def _headline(number, head):
    title = BY_NUMBER[number]["title"]
    if not title.startswith(head):
        raise ValueError(f"#{number} does not start with {head!r}: {title!r}")
    return T(head, 19, TEXT, MEDIUM)


class S06Changes(Deck):
    NUM = 9
    ACT = "III · 23 Nov to today"
    TITLE = "What changed since 23 November"
    LIT = ()

    def build(self):
        self.begin_beat()

        # --- step 1: the week as a calendar strip --------------------------------
        self._week_strip()
        self.hold(
            notes="The week has an order: accounts first, then the waits, then memory, then reliability and speed again."
        )

        # --- step 2: the same weeks' themes, sized by share ----------------------
        self._theme_map()
        self.sowhat("Accounts, then faster replies, then memory, then reliability and speed again.")

    def _week_strip(self):
        x0, step = -5.53, 1.58
        cards = VGroup()
        for i, (day, words, cat) in enumerate(DAY_CHIPS):
            x = x0 + i * step
            colour = COLOURS[cat][0]
            box = card(1.42, 2.6, fill=PANEL, stroke=colour, r=R_PANEL, opacity=0.92).move_to([x, 0, 0])
            num = T(str(day), 30, TEXT, SEMIBOLD).move_to([x, 0.82, 0])
            month = T("Nov", 14, MUTED).move_to([x, 0.5, 0])
            chip_box = RoundedRectangle(
                width=1.14,
                height=0.68,
                corner_radius=0.16,
                fill_color=ELEV,
                fill_opacity=1,
                stroke_color=colour,
                stroke_width=1.2,
            ).move_to([x, -0.18, 0])
            chip = fit_text_in(words, 0.98, 0.46, size=16, color=TEXT, weight=MEDIUM, max_lines=2)
            chip.move_to(chip_box)
            cards.add(VGroup(box, num, month, chip_box, chip))

        # The last column is today, not a data day: the week continues beyond 29 Nov.
        x = x0 + len(DAY_CHIPS) * step
        box = card(1.42, 2.6, fill=PANEL, stroke=MUTED, r=R_PANEL, opacity=0.3).move_to([x, 0, 0])
        today = T("today", 20, TEXT, SEMIBOLD).move_to([x, 0.82, 0])
        date = T(f"{TODAY} Nov", 14, MUTED).move_to([x, 0.5, 0])
        chip_box = RoundedRectangle(
            width=1.14,
            height=0.68,
            corner_radius=0.16,
            fill_color=BG,
            fill_opacity=0.8,
            stroke_color=MUTED,
            stroke_width=1.2,
        ).move_to([x, -0.18, 0])
        chip = fit_text_in("and on", 0.98, 0.46, size=16, color=MUTED, weight=MEDIUM, max_lines=1).move_to(chip_box)
        cards.add(VGroup(box, today, date, chip_box, chip))

        arrow = Arrow(
            [x0, -1.55, 0],
            [x, -1.55, 0],
            buff=0,
            color=MUTED,
            stroke_width=1.5,
            tip_length=0.12,
            max_tip_length_to_length_ratio=0.08,
        )
        caption = T("the day's biggest theme, from the merged changes", 16, MUTED).move_to([0, -1.95, 0])

        for g in cards:
            self.solid(g)
        self.solid(arrow, caption)
        self.play(Create(arrow), FadeIn(caption), run_time=0.7)
        self.play(LaggedStart(*[FadeIn(g, shift=UP * 0.12) for g in cards], lag_ratio=0.08), run_time=1.4)
        self.wait(3.0)
        self.strip = VGroup(cards, arrow, caption)

    def _theme_map(self):
        self.play(FadeOut(self.strip), run_time=0.8)
        self.remove(self.strip)

        area = (-6.2, -1.9, 6.2, 1.95)
        rects = []
        _split(sorted(SHARES.items(), key=lambda kv: -kv[1]), *area, rects)

        groups, origins = VGroup(), {}
        by_cat = {}
        for cat, (x0, y0, x1, y1) in rects:
            w, h = x1 - x0, y1 - y0
            colour, fill_op = COLOURS[cat]
            box = RoundedRectangle(
                width=w - 0.06,
                height=h - 0.06,
                corner_radius=min(0.14, 0.15 * min(w, h)),
                fill_color=colour,
                fill_opacity=fill_op,
                stroke_color=colour,
                stroke_width=1.4,
            ).move_to([(x0 + x1) / 2, (y0 + y1) / 2, 0])
            text = _label(NAMES[cat], w, h).move_to(box)
            text.set_color(BG if cat in HOP else TEXT)
            group = VGroup(box, text)
            self.solid(group)
            groups.add(group)
            by_cat[cat] = group
            origins[cat] = box.copy()

        self.play(LaggedStart(*[FadeIn(g, scale=0.94) for g in groups], lag_ratio=0.06), run_time=1.6)
        caption = T("each tile is its share of the week's changes", 16, MUTED).move_to([0, -2.15, 0])
        self.solid(caption)
        self.play(FadeIn(caption), run_time=0.5)
        self.wait(1.4)

        # --- two or three themes open, with headline changes --------------------
        for cat in ("Latency", "Memory and context", "Interface"):
            group = by_cat[cat]
            tile, label = group[0], group[1]
            others = VGroup(*[g[1] for g in by_cat.values() if g[1] is not label])
            orig = origins[cat]
            colour, _ = COLOURS[cat]
            panel = RoundedRectangle(
                width=7.4,
                height=2.9,
                corner_radius=0.2,
                fill_color=BG,
                fill_opacity=0.97,
                stroke_color=colour,
                stroke_width=2.2,
            ).move_to([0, 0.22, 0])
            veil = Rectangle(
                width=area[2] - area[0] + 0.2,
                height=area[3] - area[1] + 0.2,
                fill_color=BG,
                fill_opacity=0.66,
                stroke_width=0,
            ).move_to([0, (area[1] + area[3]) / 2, 0])
            veil.set_z_index(5)
            tile.set_z_index(9)

            heading = T(NAMES[cat], 26, colour, SEMIBOLD)
            body = VGroup(*[_headline(n, s) for n, s in HEADLINES[cat]]).arrange(DOWN, aligned_edge=LEFT, buff=0.16)
            content = VGroup(heading, body).arrange(DOWN, aligned_edge=LEFT, buff=0.24)
            content.move_to(panel.get_center())
            content.align_to(panel, LEFT).shift(RIGHT * 0.42)
            content.set_z_index(10)

            self.play(FadeIn(veil), others.animate.set_opacity(0), run_time=0.25)
            self.play(Transform(tile, panel), FadeOut(label), run_time=0.8)
            self.play(FadeIn(content, shift=RIGHT * 0.12), run_time=0.45)
            self.wait(3.4)
            self.play(FadeOut(content), Transform(tile, orig), run_time=0.65)
            self.play(FadeIn(label), FadeOut(veil), others.animate.set_opacity(1), run_time=0.3)
            tile.set_z_index(0)

        self.wait(1.0)

        if SHOW_NOTE:  # src: research/07-latency-pr-audit.md / Measurement/diagnostic PRs
            note = T("about a third of the faster-reply work is measurement tools", 18, MUTED).move_to([0, -2.15, 0])
            self.solid(note)
            self.play(FadeOut(caption), FadeIn(note), run_time=0.7)
            self.wait(3.0)
