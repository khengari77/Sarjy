"""Scene 6: a week of changes, by theme, then by day. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from common import *  # noqa: F403

HERE = Path(__file__).parent
PRS = json.loads((HERE / "data/prs_since_1119.json").read_text())
BY_NUMBER = {p["number"]: p for p in PRS}
AUDIT = (HERE / "../research/07-latency-pr-audit.md").read_text()

# Theme names are kept plain; the data file's categories only pick the colour and the size.
NAMES = {
    "Latency": "speed",
    "Memory and context": "memory and context",
    "Interface": "interface",
    "Voice commands": "voice commands",
    "Reliability": "reliability",
    "Accounts and access": "accounts and access",
    "Cleanup and tests": "cleanup and tests",
    "Providers": "providers",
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
DAYS = [date(2026, 11, d) for d in range(23, 30)]  # src: data/prs_since_1119.json / mergedAt
BY_DAY = defaultdict(Counter)
for p in PRS:
    BY_DAY[datetime.fromisoformat(p["mergedAt"].replace("Z", "+00:00")).date()][p["category"]] += 1
DAY_MAX = max(sum(BY_DAY[d].values()) for d in DAYS)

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
    """The category name only, as large as the tile allows and never below 14."""
    for size in (34, 26, 20, 17, 14):
        t = T(name, size)
        if t.width <= w - 0.3 and t.height <= h - 0.24:
            return t
    first, _, rest = name.partition(" ")
    return T(first + "\n" + rest, 14)


def _headline(number, head):
    title = BY_NUMBER[number]["title"]
    if not title.startswith(head):
        raise ValueError(f"#{number} does not start with {head!r}: {title!r}")
    return T(head, 19, TEXT, MEDIUM)


class S06Changes(Deck):
    NUM = 6
    ACT = "III · What changed since 19 Nov"
    TITLE = "A week of changes, by theme"
    LIT = ()

    def build(self):
        self.begin_beat()

        # --- step 1: one rectangle per theme, sized by its share -----------------
        area = (-5.95, -1.72, 5.95, 1.9)
        rects = []
        _split(sorted(SHARES.items(), key=lambda kv: -kv[1]), *area, rects)

        tiles, labels, origins = VGroup(), VGroup(), {}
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
            tiles.add(box)
            labels.add(text)
            origins[cat] = box.copy()

        self.play(
            LaggedStart(*[FadeIn(t, scale=0.94) for t in tiles], lag_ratio=0.06),
            LaggedStart(*[FadeIn(l) for l in labels], lag_ratio=0.06),
            run_time=1.6,
        )
        caption = T("each tile is its share of the week's changes", 16, MUTED).move_to([0, -2.15, 0])
        self.play(FadeIn(caption), run_time=0.5)
        self.wait(1.4)

        # --- two or three themes open, with headline changes --------------------
        for cat in ("Latency", "Memory and context", "Interface"):
            tile = tiles[CATS.index(cat)]
            label = labels[CATS.index(cat)]
            others = VGroup(*[l for l in labels if l is not label])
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
            self.wait(4.4)
            self.play(FadeOut(content), Transform(tile, orig), run_time=0.65)
            self.play(FadeIn(label), FadeOut(veil), others.animate.set_opacity(1), run_time=0.3)
            tile.set_z_index(0)

        self.wait(3.4)
        self.hold()

        # --- step 2: the same week as a calendar strip ---------------------------
        # The tiles fold down into the strip, then one column per day grows.
        self.play(
            *[
                t.animate.stretch_to_fit_height(0.02).move_to([t.get_center()[0], -0.6, 0]).set_opacity(0)
                for t in tiles
            ],
            labels.animate.set_opacity(0),
            FadeOut(caption),
            run_time=0.9,
        )
        self.remove(tiles, labels, caption)

        base, col_w, gap = -0.6, 1.3, 0.18
        scale = 2.7 / DAY_MAX
        columns, day_labels = VGroup(), VGroup()
        for i, day in enumerate(DAYS):
            x = -3 * (col_w + gap) + i * (col_w + gap)
            col = VGroup()
            y = base
            for cat in CATS:
                n = BY_DAY[day].get(cat, 0)
                if not n:
                    continue
                colour, _ = COLOURS[cat]
                seg = Rectangle(
                    width=col_w,
                    height=max(n * scale - 0.02, 0.02),
                    fill_color=colour,
                    fill_opacity=0.95 if cat in HOP else 0.7,
                    stroke_width=0,
                )
                seg.move_to([x, y + n * scale / 2, 0])
                col.add(seg)
                y += n * scale
            columns.add(col)
            lab = T(f"{day.day} Nov", 16, MUTED).move_to([x, base - 0.35, 0])
            day_labels.add(lab)

        entries = VGroup()
        for cat in CATS:
            colour, op = COLOURS[cat]
            dot = Square(0.16, fill_color=colour, fill_opacity=max(op, 0.7), stroke_width=0)
            entries.add(VGroup(dot, T(NAMES[cat], 14, MUTED)).arrange(RIGHT, buff=0.1))
        entries.arrange_in_grid(rows=2, buff=(0.4, 0.12), col_alignments="l" * 5).move_to([0, -2.0, 0])
        self.play(FadeIn(day_labels, shift=UP * 0.1), FadeIn(entries), run_time=0.4)
        for col in columns:
            self.play(FadeIn(col, shift=UP * 0.12), run_time=0.26)
        self.wait(2.4)

        if SHOW_NOTE:  # src: research/07-latency-pr-audit.md / Measurement/diagnostic PRs
            note = T("about a third of the speed changes are measurement tools", 18, MUTED)
            note.move_to([0, -1.4, 0])
            self.play(FadeIn(note), run_time=0.7)
            self.wait(6.6)

        self.sowhat("We measured first, then fixed what users feel.")
