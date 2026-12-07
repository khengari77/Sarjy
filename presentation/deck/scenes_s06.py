"""Scene 12 (v3): the rest of the work since 23 Nov, by theme, sized by share of merged changes.

Source: data/themes_v3.json (git log of merged PRs to 7 Dec, grouped by branch name; approximate).
"""

# ruff: noqa: F403, F405

from __future__ import annotations

import json
from pathlib import Path

from common import *  # noqa: F403

DATA = json.loads((Path(__file__).parent / "data" / "themes_v3.json").read_text())
TOTAL = DATA["total"]
THEMES = sorted(DATA["themes"], key=lambda t: -t["n"])
COLOUR = {
    "latency": ACCENT_T,
    "memory": REMEMBER,
    "screens": HEAR,
    "cleanup": MUTED,
    "site": SPEAK,
    "commands": THINK,
    "fun": GOOD,
}

ROW_H, Y_TOP = 0.46, 1.95
X_NAME, NAME_W = -6.35, 2.75
X_BAR, BAR_MAX = -3.45, 2.7
X_WHAT, WHAT_W = 0.1, 6.25


def share(t):
    return round(100 * t["n"] / TOTAL)


class S06Changes(Deck):
    NUM = 12
    ACT = "V · Since 23 Nov"
    TITLE = "After latency, memory took the largest share of the work"
    LIT = ()

    def build(self):
        self.begin_beat()
        head = VGroup(
            T("theme", 14, MUTED).move_to([X_NAME, Y_TOP + 0.45, 0], aligned_edge=LEFT),
            T("share of merged changes, 23 Nov to 7 Dec", 14, MUTED).move_to(
                [X_BAR, Y_TOP + 0.45, 0], aligned_edge=LEFT
            ),
            T("what it gave the user", 14, MUTED).move_to([X_WHAT, Y_TOP + 0.45, 0], aligned_edge=LEFT),
        )
        self.solid(head)
        self.play(FadeIn(head), run_time=0.4)

        top = THEMES[0]["n"]
        rows = []
        for i, t in enumerate(THEMES):
            y = Y_TOP - i * ROW_H
            col = COLOUR[t["key"]]
            name = fit_text_in(t["name"], NAME_W, 0.4, 16, TEXT, MEDIUM, 1)
            name.move_to([X_NAME + name.width / 2, y, 0])
            w = max(BAR_MAX * t["n"] / top, 0.06)
            bar = RoundedRectangle(
                width=w, height=0.28, corner_radius=0.05, fill_color=col, fill_opacity=0.85, stroke_width=0
            )
            bar.move_to([X_BAR + w / 2, y, 0])
            pct = T(f"{share(t)}%", 14, TEXT, SEMIBOLD).next_to(bar, RIGHT, buff=0.1)
            what = fit_text_in(t["what"], WHAT_W, 0.4, 14, MUTED if t["key"] == "latency" else TEXT, NORMAL, 1)
            what.move_to([X_WHAT + what.width / 2, y, 0])
            row = VGroup(name, bar, pct, what)
            self.solid(row)
            rows.append(row)

        for k in range(0, len(rows), 3):
            grp = rows[k : k + 3]
            self.play(*[FadeIn(r, shift=RIGHT * 0.1) for r in grp], run_time=0.6)
            self.wait(2.5)
        self.hold(
            notes="Shares of the "
            + str(TOTAL)
            + " pull requests merged from 23 Nov to 7 Dec, grouped by branch name, so the split is approximate: "
            + "; ".join(f"{t['name']} {t['n']}" for t in THEMES)
            + ". Latency was a third of the work and has its own scenes. Memory was next: the observer saves in the "
            "background, a fact is permanent or for this chat only, and the popup shows what Sarjy remembers."
        )

        fun = [r for r, t in zip(rows, THEMES, strict=True) if t["key"] in ("fun", "commands")]
        box = SurroundingRectangle(VGroup(*fun), color=GOOD, buff=0.1, corner_radius=0.1, stroke_width=2)
        tag_ = chip("small in size, the most visible in a demo", GOOD, size=14).next_to(box, DOWN, buff=0.12)
        tag_.align_to(box, RIGHT)
        self.layer(box)
        self.solid(tag_)
        self.play(Create(box), FadeIn(tag_), run_time=0.6)
        self.solid(self.sowhat("Most of the work is not visible in a demo; the numbers and the code show it."))
        self.wait(3.5)
        self.hold(
            notes="Voice commands, Wordle, lessons, web search and tones are under a fifth of the work, but they are "
            "what you will try first. Since 2 Dec: Jev decides commands (R1 to R3), web search, tones, teach-me "
            "lessons with a Learned list, random Wordle rounds, the adaptive greeting and the phone layout."
        )
