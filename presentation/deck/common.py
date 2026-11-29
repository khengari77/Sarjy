"""Shared look for the Sarjy deck: Living Cloud tokens (apps/web/src/lib/ui/tokens.css, dark block), 16:9, Inter.

Every scene extends `Deck`. A scene = one idea, cut into click steps with `step()` / `hold()`.
Clarity rules live in presentation/SCENE_PLAN.md section 1 (rule 7): a title card that says what you are looking at,
a minimap with the part under discussion lit, and a one-sentence so-what that stays on screen.
"""

# ruff: noqa: F403, F405

from __future__ import annotations

from pathlib import Path

import numpy as np
from manim import *  # noqa: F403
from manim_slides import Slide
from manim_slides.config import BaseSlideConfig
from orb import Orb

HERE = Path(__file__).parent

config.frame_height = 8
config.frame_width = 8 * 16 / 9
import os

if os.environ.get("DECK_PREVIEW"):  # quick drafts: DECK_PREVIEW=1 uv run manim render ...
    config.pixel_height, config.pixel_width, config.frame_rate = 540, 960, 15
else:
    config.pixel_height, config.pixel_width, config.frame_rate = 1080, 1920, 30
W, H = config.frame_width, config.frame_height

# --- tokens ---------------------------------------------------------------
BG, PANEL, ELEV, RAISED = "#080f29", "#101b3b", "#19284b", "#203463"
TEXT, MUTED, LINE = "#f3f6ff", "#a6b6dc", "#3a4a78"
ACCENT, ACCENT_T = "#6f5cf2", "#a596ff"
GOOD, BAD = "#57dfb8", "#ff7d9d"
# Phase colours double as the five hop colours of scene 3 and never change meaning.
HEAR, REMEMBER, THINK, SPEAK, LEARN = "#4da8ff", "#e9b454", "#b09af9", "#4add91", "#4cc9b6"
ERROR = "#ff7d8b"
EVIDENCE = {"A": "#57dfb8", "B": "#e9b454", "C": "#a6b6dc"}  # measured / baseline+expected / counted

FONT = "Inter"
TEXT_SCALE, SUPER, MIN_SIZE = 0.8, 4, 14


def T(s, size=28, color=TEXT, weight=NORMAL, **kw):
    """Inter text. Sizes are slide points; glyphs render at 4x and scale down for even spacing."""
    size = max(size, MIN_SIZE)
    t = Text(s, font=FONT, font_size=size * TEXT_SCALE * SUPER, color=color, weight=weight, **kw)
    return t.scale(1 / SUPER)


def fit(m, w=None, h=None):
    if w and m.width > w:
        m.scale_to_fit_width(w)
    if h and m.height > h:
        m.scale_to_fit_height(h)
    return m


def card(w, h, fill=PANEL, stroke=LINE, r=0.22, opacity=1.0):
    return RoundedRectangle(
        width=w, height=h, corner_radius=r, fill_color=fill, fill_opacity=opacity, stroke_color=stroke, stroke_width=1.5
    )


def chip(text, color=ACCENT_T, fill=None, size=16, padx=0.3, pady=0.13, weight=MEDIUM):
    t = T(text, size, color, weight)
    box = RoundedRectangle(
        width=t.width + 2 * padx,
        height=t.height + 2 * pady,
        corner_radius=(t.height + 2 * pady) / 2,
        fill_color=fill or ELEV,
        fill_opacity=1,
        stroke_color=color,
        stroke_width=1.2,
    )
    t.move_to(box)
    return VGroup(box, t)


def evidence_mark(level, size=16):
    """Round badge with the evidence letter (A measured, B baseline + expected, C counted)."""
    c = EVIDENCE[level]
    dot = Circle(radius=0.16, fill_color=c, fill_opacity=1, stroke_width=0)
    t = T(level, size, BG, SEMIBOLD).move_to(dot)
    return VGroup(dot, t)


def source_badge(text, size=14):
    bar = Rectangle(width=0.05, height=0.26, fill_color=ACCENT, fill_opacity=1, stroke_width=0)
    t = T(text, size, MUTED)
    bar.next_to(t, LEFT, buff=0.14)
    return VGroup(bar, t)


NODES = ["Browser", "LiveKit", "Worker", "API", "Database", "Providers"]


def minimap(lit=(), scale=1.0):
    """Six dots in a row, the system chain; `lit` names the part(s) under discussion."""
    items = VGroup()
    for name in NODES:
        on = name in lit
        d = Circle(radius=0.075, fill_color=ACCENT_T if on else LINE, fill_opacity=1, stroke_width=0)
        lab = T(name, 14, TEXT if on else MUTED, MEDIUM if on else NORMAL)
        lab.next_to(d, DOWN, buff=0.07)
        items.add(VGroup(d, lab))
    items.arrange(RIGHT, buff=0.32, aligned_edge=UP)
    line = Line(items[0][0].get_center(), items[-1][0].get_center(), stroke_color=LINE, stroke_width=1.5)
    line.set_z_index(-1)
    return VGroup(line, items).scale(scale)


class Deck(Slide):
    """One scene = one idea. Set the class attributes; implement `build()`."""

    NUM = 0
    TOTAL = 15
    ACT = ""
    TITLE = ""  # plain-language "what you are looking at"
    LIT = ()  # minimap parts under discussion; empty = no minimap
    ORB = None  # orb state for the corner orb; None = no corner orb

    def begin_beat(self):
        self._base_slide_config = BaseSlideConfig(auto_next=True)

    def step(self, src=None, notes=None):
        self._cut(True, src, notes)

    def hold(self, src=None, notes=None):
        self._cut(False, src, notes)

    def _cut(self, auto_next, src=None, notes=None):
        kw = {"auto_next": auto_next}
        if src is not None:
            kw["src"] = src
        if notes is not None:
            kw["notes"] = notes
        self.next_slide(**kw)

    # --- chrome ----------------------------------------------------------
    def chrome(self):
        self.camera.background_color = ManimColor(BG)
        items = []
        if self.ACT:
            k = T(self.ACT.upper(), 15, ACCENT_T, MEDIUM)
            k.move_to([-W / 2 + 0.7, H / 2 - 0.55, 0], aligned_edge=LEFT)
            items.append(k)
        if self.TITLE:
            t = T(self.TITLE, 30, TEXT, SEMIBOLD)
            t.next_to(items[-1], DOWN, buff=0.18, aligned_edge=LEFT)
            items.append(t)
        self.header = VGroup(*items)
        num = T(f"{self.NUM} / {self.TOTAL}", 14, MUTED)
        num.move_to([W / 2 - 0.7, -H / 2 + 0.45, 0], aligned_edge=RIGHT)
        brand = T("SARJY", 14, MUTED, SEMIBOLD)
        brand.move_to([-W / 2 + 0.7, -H / 2 + 0.45, 0], aligned_edge=LEFT)
        self.foot = VGroup(num, brand)
        self.add(self.foot)
        if self.LIT:
            self.mm = minimap(self.LIT, 0.8).move_to([W / 2 - 3.0, H / 2 - 0.7, 0])
            self.add(self.mm)
        return self.header

    def sowhat(self, text, color=TEXT):
        """One sentence that stays on screen: what the audience should keep from this scene."""
        t = T(text, 24, color, MEDIUM)
        fit(t, w=W - 2.4)
        bar = Rectangle(width=0.07, height=t.height + 0.2, fill_color=ACCENT, fill_opacity=1, stroke_width=0)
        g = VGroup(bar, t).arrange(RIGHT, buff=0.25)
        g.move_to([0, -H / 2 + 1.25, 0])
        self.play(FadeIn(g, shift=UP * 0.2), run_time=0.6)
        self.sw = g
        return g

    def make_orb(self, size=2.6, state="idle", **kw):
        return Orb(size=size, state=state, **kw)

    def construct(self):
        header = self.chrome()
        if len(header):
            self.play(FadeIn(header, shift=RIGHT * 0.25), run_time=0.6)
        self.build()
        self.wait(1.2)

    def build(self):
        raise NotImplementedError


def waveform(n=48, width=6.0, height=1.4, color=HEAR):
    """Bars driven by a ValueTracker-like `level` attribute the scene updates. Returns (group, set_level)."""
    bars = VGroup(
        *[
            Rectangle(width=width / n * 0.55, height=0.04, fill_color=color, fill_opacity=1, stroke_width=0)
            for _ in range(n)
        ]
    )
    bars.arrange(RIGHT, buff=width / n * 0.45)
    state = {"level": 0.0, "t": 0.0}
    rng = np.random.default_rng(3)
    phases = rng.uniform(0, 6.28, n)

    def upd(g, dt):
        state["t"] += dt
        for i, b in enumerate(g):
            env = np.sin(np.pi * (i + 0.5) / n) ** 0.8
            v = 0.04 + height * state["level"] * env * (0.35 + 0.65 * abs(np.sin(7 * state["t"] + phases[i] * 3)))
            b.stretch_to_fit_height(v)
            b.move_to([b.get_center()[0], g.get_center()[1], 0])
        return g

    bars.add_updater(upd)

    def set_level(x):
        state["level"] = x

    return bars, set_level


def ticker(tracker, fmt, size=66, color=ACCENT_T, weight=SEMIBOLD, pos=ORIGIN):
    """Live number tied to a ValueTracker. Text is rebuilt only when the formatted string changes (Text is slow)."""
    cache: dict[str, Mobject] = {}

    def make():
        s = fmt(tracker.get_value())
        if s not in cache:
            cache[s] = T(s, size, color, weight)
        return cache[s].copy().move_to(pos)

    return always_redraw(make)
