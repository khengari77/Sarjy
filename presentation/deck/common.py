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
# Graphite base from the app (apps/web/src/lib/ui/tokens.css, 7 Dec); accents from the orb palette.
BG, PANEL, ELEV, RAISED = "#0e0f12", "#16181c", "#1c1f24", "#262a31"
TEXT, MUTED, LINE = "#f2f3f5", "#aeb3bc", "#3d424b"
ACCENT, ACCENT_T = "#9a74f7", "#baa7ff"
GOOD, BAD = "#57dfb8", "#ff7d9d"
# Phase colours double as the five hop colours of scene 3 and never change meaning.
HEAR, REMEMBER, THINK, SPEAK, LEARN = "#4da8ff", "#e9b454", "#b09af9", "#4add91", "#4cc9b6"
ERROR = "#ff7d8b"
EVIDENCE = {"A": "#57dfb8", "B": "#e9b454", "C": "#aeb3bc"}  # measured / baseline+expected / counted

FONT = "Inter"
TEXT_SCALE, SUPER, MIN_SIZE = 0.8, 4, 14

# --- geometry tokens ------------------------------------------------------
R_PANEL, R_CONTROL = 0.18, 0.12
STROKE_THIN, STROKE_STRONG = 1.5, 2.5
SAFE = 0.5  # safe margin inside the frame, frame units
# Header band: titles live left of the minimap; the minimap has one fixed corner.
TITLE_X0, TITLE_X1 = -6.9, 1.2
TITLE_LEFT = -W / 2 + 0.7
TITLE_W = TITLE_X1 - TITLE_LEFT
MINIMAP_SCALE, MINIMAP_MARGIN = 0.8, 0.7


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


def _wrap_text(text, w, h, size, color, weight, max_lines, align=LEFT):
    words = str(text).split()
    lines, cur = [], []
    for word in words:
        cand = " ".join([*cur, word])
        if cur and T(cand, size, color, weight).width > w:
            lines.append(" ".join(cur))
            cur = [word]
            if T(word, size, color, weight).width > w:
                return None
        else:
            cur.append(word)
    if cur:
        lines.append(" ".join(cur))
        if T(lines[-1], size, color, weight).width > w:
            return None
    if len(lines) > max_lines:
        return None
    g = VGroup(*[T(line, size, color, weight) for line in lines])
    if len(lines) > 1:
        g.arrange(DOWN, buff=0.12 * size / 16, aligned_edge=align)
    if g.width > w + 1e-6 or g.height > h + 1e-6:
        return None
    return g.move_to(ORIGIN)


def fit_text_in(text, w, h, size=16, color=TEXT, weight=NORMAL, max_lines=2, align=LEFT):
    """Inter text wrapped at word boundaries, at most `max_lines` lines, fitting `w` x `h`.

    Shrinks by at most 2 points under `size`; raises ValueError (never silently
    shrinks further) when the text still does not fit.
    """
    if not str(text).split():
        return T("", size, color, weight)
    low = max(MIN_SIZE, size - 2)
    candidates = [size, *[s for s in np.arange(size - 0.5, low - 1e-9, -0.5)]]
    for s in candidates:
        g = _wrap_text(text, w, h, s, color, weight, max_lines, align)
        if g is not None:
            return g
    raise ValueError(f"fit_text_in: {text!r} does not fit in {w:g} x {h:g} (minimum size {low:g})")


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


def badge(n, color=ACCENT_T, r=0.17):
    """One numbered badge for every scene: a filled circle with the number centred in BG."""
    dot = Circle(radius=r, fill_color=color, fill_opacity=1, stroke_width=0)
    return VGroup(dot, T(str(n), 15, BG, SEMIBOLD).move_to(dot))


def tag(text, color=ERROR, parent=None, size=14):
    """A never-rotated pill chip; with `parent`, seats it inside the top-right corner."""
    t = T(text, size, color, MEDIUM)
    h = t.height + 0.2
    box = RoundedRectangle(
        width=t.width + 0.44,
        height=h,
        corner_radius=h / 2,
        fill_color=ELEV,
        fill_opacity=1,
        stroke_color=color,
        stroke_width=1.2,
    )
    t.move_to(box)
    g = VGroup(box, t)
    if parent is not None:
        pad = 0.15
        maxw, maxh = max(0.1, parent.width - 2 * pad), max(0.1, parent.height - 2 * pad)
        if g.width > maxw:
            g.scale_to_fit_width(maxw)
        if g.height > maxh:
            g.scale_to_fit_height(maxh)
        g.move_to(parent.get_corner(UR) + np.array([-g.width / 2 - pad, -g.height / 2 - pad, 0]))
        # Guard the degenerate case of a parent barely larger than the tag.
        g.shift(
            np.array(
                [
                    max(0.0, parent.get_left()[0] - g.get_left()[0])
                    - max(0.0, g.get_right()[0] - parent.get_right()[0]),
                    max(0.0, parent.get_bottom()[1] - g.get_bottom()[1])
                    - max(0.0, g.get_top()[1] - parent.get_top()[1]),
                    0,
                ]
            )
        )
    return g


def bubble(w, h, text, tail="left", fill=PANEL, stroke=LINE, text_color=TEXT, size=16, weight=NORMAL):
    """One closed rounded-rectangle path with a triangular tail, and centred text.

    Returns VGroup(shape, text); shape[0] is the single closed VMobject.
    """
    if tail not in ("left", "right", "top", "bottom"):
        raise ValueError(f"bubble tail must be left/right/top/bottom, not {tail!r}")
    # Build a left-tail bubble, then mirror/rotate; w and h stay the on-screen rectangle size.
    bw, bh = (h, w) if tail in ("top", "bottom") else (w, h)
    r = min(0.2, bw / 2, bh / 2)
    depth = min(0.3, bw * 0.25)
    half = min(bh * 0.22, bh / 2 - r - 0.01)
    x0, x1 = -bw / 2, bw / 2
    y0, y1 = -bh / 2, bh / 2
    p = VMobject()
    p.start_new_path(np.array([x0, y0 + r, 0]))
    p.add_line_to(np.array([x0, -half, 0]))
    p.add_line_to(np.array([x0 - depth, 0, 0]))
    p.add_line_to(np.array([x0, half, 0]))
    p.add_line_to(np.array([x0, y1 - r, 0]))
    p.add_quadratic_bezier_curve_to(np.array([x0, y1, 0]), np.array([x0 + r, y1, 0]))
    p.add_line_to(np.array([x1 - r, y1, 0]))
    p.add_quadratic_bezier_curve_to(np.array([x1, y1, 0]), np.array([x1, y1 - r, 0]))
    p.add_line_to(np.array([x1, y0 + r, 0]))
    p.add_quadratic_bezier_curve_to(np.array([x1, y0, 0]), np.array([x1 - r, y0, 0]))
    p.add_line_to(np.array([x0 + r, y0, 0]))
    p.add_quadratic_bezier_curve_to(np.array([x0, y0, 0]), np.array([x0, y0 + r, 0]))
    p.close_path()
    if tail == "right":
        p.flip(UP, about_point=ORIGIN)
    elif tail == "top":
        p.rotate(-PI / 2, about_point=ORIGIN)
    elif tail == "bottom":
        p.rotate(PI / 2, about_point=ORIGIN)
    p.set_fill(fill, 1).set_stroke(stroke, STROKE_THIN)
    t = T(text, size, text_color, weight)
    if t.width > w - 2 * r:
        t.scale_to_fit_width(w - 2 * r)
    if t.height > h - 2 * r:
        t.scale_to_fit_height(h - 2 * r)
    t.move_to(ORIGIN)
    return VGroup(p, t)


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
    TOTAL = 13
    ACT = ""
    TITLE = ""  # plain-language "what you are looking at"
    LIT = ()  # minimap parts under discussion; empty = no minimap
    ORB = None  # orb state for the corner orb; None = no corner orb

    def begin_beat(self):
        self._base_slide_config = BaseSlideConfig(auto_next=True)

    def step(self, src=None, notes=None):
        self._cut(True, src, notes)

    def hold(self, src=None, notes=None):
        if os.environ.get("SARJY_LAYOUT_CHECK"):
            lint_layout(self, getattr(self, "_solids", ()))
        self._cut(False, src, notes)

    def solid(self, *mobs):
        """Register top-level mobjects as solids for the optional layout lint."""
        solids = getattr(self, "_solids", None)
        if solids is None:
            solids = self._solids = []
        for m in mobs:
            if not any(m is x for x in solids):
                solids.append(m)
        return self

    def layer(self, *mobs):
        """Exempt intentionally layered mobjects (e.g. a label drawn over its own card)."""
        layers = getattr(self, "_layers", None)
        if layers is None:
            layers = self._layers = []
        for m in mobs:
            if not any(m is x for x in layers):
                layers.append(m)
        return self

    def _cut(self, auto_next, src=None, notes=None):
        """Close the step just played with ITS settings: next_slide(**kw) would configure the following step.

        manim-slides stores the closing slide with self._base_slide_config and applies next_slide's
        arguments to the slide after it, so hold(notes=...) used to pause and annotate one step late.
        """
        self._base_slide_config = BaseSlideConfig(auto_next=auto_next, notes=notes or "")
        if src is not None:
            self.next_slide(src=src)
        else:
            self.next_slide()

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
            fit(t, w=TITLE_W)
            if items:
                t.next_to(items[-1], DOWN, buff=0.18, aligned_edge=LEFT)
            else:
                t.move_to([TITLE_LEFT, H / 2 - 0.7, 0], aligned_edge=LEFT)
            items.append(t)
        self.header = VGroup(*items)
        num = T(f"{self.NUM} / {self.TOTAL}", 14, MUTED)
        num.move_to([W / 2 - 0.7, -H / 2 + 0.45, 0], aligned_edge=RIGHT)
        brand = T("SARJY", 14, MUTED, SEMIBOLD)
        brand.move_to([-W / 2 + 0.7, -H / 2 + 0.45, 0], aligned_edge=LEFT)
        self.foot = VGroup(num, brand)
        self.add(self.foot)
        if self.LIT:
            self.mm = minimap(self.LIT, MINIMAP_SCALE)
            self.mm.move_to([W / 2 - MINIMAP_MARGIN, H / 2 - MINIMAP_MARGIN, 0], aligned_edge=UR)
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


class LayoutError(RuntimeError):
    """A layout-lint violation (overlapping solids or a solid outside the safe area)."""


def _solid_label(m):
    name = getattr(m, "name", None)
    if isinstance(name, str) and name and name != type(m).__name__:
        return name
    for sub in m.get_family():
        text = getattr(sub, "text", None)
        if isinstance(text, str) and text.strip():
            return f"{type(m).__name__} {text.strip()[:36]!r}"
    c = m.get_center()
    return f"{type(m).__name__}@({c[0]:.2f}, {c[1]:.2f})"


def _mounted(scene, m):
    def walk(group):
        return any(sub is m or walk(sub.submobjects) for sub in group)

    return walk(scene.mobjects)


def _visible(m):
    leaves = [sub for sub in m.get_family() if not sub.submobjects]
    return any(sub.get_fill_opacity() > 0.01 or sub.get_stroke_opacity() > 0.01 for sub in leaves)


def lint_layout(deck, solids):
    """Fail if registered solids overlap (>0.03 in both axes) or leave the safe area."""
    layers = getattr(deck, "_layers", ())
    active = [m for m in solids if _mounted(deck, m) and _visible(m) and not any(m is x for x in layers)]
    xmin, xmax = -W / 2 + SAFE, W / 2 - SAFE
    ymin, ymax = -H / 2 + SAFE, H / 2 - SAFE
    errors, boxes = [], []
    for m in active:
        left, right = m.get_left()[0], m.get_right()[0]
        bottom, top = m.get_bottom()[1], m.get_top()[1]
        boxes.append((m, left, right, bottom, top))
        out = []
        if left < xmin - 1e-6:
            out.append(f"left {left:.2f} < {xmin:.2f}")
        if right > xmax + 1e-6:
            out.append(f"right {right:.2f} > {xmax:.2f}")
        if bottom < ymin - 1e-6:
            out.append(f"bottom {bottom:.2f} < {ymin:.2f}")
        if top > ymax + 1e-6:
            out.append(f"top {top:.2f} > {ymax:.2f}")
        if out:
            errors.append(f"{_solid_label(m)} leaves the safe area ({', '.join(out)})")
    for i, (m1, left1, right1, bottom1, top1) in enumerate(boxes):
        for m2, left2, right2, bottom2, top2 in boxes[i + 1 :]:
            ox = min(right1, right2) - max(left1, left2)
            oy = min(top1, top2) - max(bottom1, bottom2)
            if ox > 0.03 and oy > 0.03:
                errors.append(f"{_solid_label(m1)} overlaps {_solid_label(m2)} by {ox:.2f} x {oy:.2f} frame units")
    if errors:
        raise LayoutError("Layout lint failed:\n  " + "\n  ".join(errors))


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
