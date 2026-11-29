"""Procedural Living Cloud orb for Manim.

The product renders the orb with a WebGL shader (apps/web/src/lib/orb/render). This is a numpy port of the same idea:
a circular silhouette, a misty luminous centre, coloured billows drifting through it, and a state that shifts the
palette and the motion. State lives on the object; scenes call `orb.to("listening")`.
"""

from __future__ import annotations

import numpy as np
from manim import ImageMobject

# Design tokens (apps/web/src/lib/ui/tokens.css, dark block)
PALETTE = [
    (0x54, 0x8F, 0xFF),
    (0x3B, 0x6F, 0xFF),
    (0x9A, 0x74, 0xF7),
    (0xBA, 0xA7, 0xFF),
    (0x57, 0xD7, 0xD2),
    (0xF6, 0x7C, 0x9F),
]
AMBER = (0xFF, 0xD3, 0x7E)

# state -> (palette weights, motion speed, energy, extra tint)
STATES = {
    "idle": ([1.0, 1.0, 0.8, 0.6, 0.5, 0.3], 0.35, 0.10, None),
    "connecting": ([1.2, 1.0, 0.5, 0.7, 0.4, 0.1], 0.55, 0.18, None),
    "listening": ([1.6, 1.3, 0.3, 0.5, 1.2, 0.1], 0.80, 0.55, None),
    "thinking": ([0.5, 0.9, 1.7, 1.4, 0.2, 0.5], 1.10, 0.28, None),
    "speaking": ([0.9, 0.7, 0.5, 0.5, 1.8, 0.3], 0.95, 0.70, None),
    "memory": ([0.7, 0.6, 0.6, 0.5, 0.3, 0.3], 0.70, 0.35, (AMBER, 0.65)),
    "error": ([0.5, 0.4, 0.4, 0.3, 0.2, 1.8], 0.50, 0.15, None),
    "offline": ([0.5, 0.5, 0.4, 0.4, 0.3, 0.2], 0.12, 0.05, ((0x8F, 0xA3, 0xB8), 0.55)),
}


def _smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


class Orb(ImageMobject):
    """A living cloud. `size` is the on-screen diameter in Manim units; `res` the bitmap resolution."""

    def __init__(self, size: float = 3.0, res: int = 300, state: str = "idle", seed: int = 7, **kw):
        self.res = res
        self.phase = 0.0
        self.level = 0.0  # extra audio-like energy, 0..1, set by scenes
        self.seed = seed
        self.state = state
        self._weights = np.array(STATES[state][0], float)
        self._speed, self._energy = STATES[state][1], STATES[state][2]
        self._tint, self._tint_k = STATES[state][3] or (None, 0.0)
        self._target = state
        self._ease = 0.0
        yy, xx = np.mgrid[-1 : 1 : complex(res), -1 : 1 : complex(res)]
        self._x, self._y = xx.astype(np.float32), yy.astype(np.float32)
        self._r = np.sqrt(self._x**2 + self._y**2)
        self._ang = np.arctan2(self._y, self._x)
        arr = self._frame()
        super().__init__(arr, **kw)
        self.scale_to_fit_width(size)
        self._size_target = size
        self.add_updater(self._tick)

    # --- state ---------------------------------------------------------
    def to(self, state: str):
        """Change state; the cloud eases to the new palette over about 0.6 s of scene time."""
        self._target = state
        self._ease = 1.0
        return self

    def _blend_state(self, dt: float):
        if self._ease <= 0:
            return
        w, sp, en, tint = STATES[self._target]
        k = min(1.0, dt / 0.35)
        self._weights += (np.array(w) - self._weights) * k
        self._speed += (sp - self._speed) * k
        self._energy += (en - self._energy) * k
        if tint:
            self._tint = tint[0]
            self._tint_k += (tint[1] - self._tint_k) * k
        else:
            self._tint_k += (0.0 - self._tint_k) * k
        if abs(self._energy - en) < 0.003 and abs(self._speed - sp) < 0.003:
            self._ease = 0.0
            self.state = self._target

    # --- rendering -----------------------------------------------------
    def _frame(self) -> np.ndarray:
        t = self.phase
        x, y, r, ang = self._x, self._y, self._r, self._ang
        s = self.seed
        energy = float(np.clip(self._energy + 0.55 * self.level, 0, 1))
        # domain warp: two low-frequency sinus fields displace the sampling position
        wx = 0.35 * np.sin(2.1 * y + 1.3 * t + s) + 0.22 * np.sin(3.7 * x - 0.9 * t)
        wy = 0.35 * np.sin(2.4 * x - 1.1 * t + 2 * s) + 0.22 * np.sin(3.3 * y + 0.8 * t)
        px, py = x + wx, y + wy
        cols = np.array(PALETTE, np.float32) / 255.0
        w = self._weights.astype(np.float32)
        acc = np.zeros(x.shape + (3,), np.float32)
        wsum = np.zeros(x.shape, np.float32)
        for i in range(len(PALETTE)):
            a = i * 1.047 + 0.37 * t * (1 + 0.1 * i) + s
            cx, cy = 0.55 * np.cos(a) * (0.6 + 0.4 * np.sin(0.5 * t + i)), 0.55 * np.sin(a * 0.9 + i)
            d2 = (px - cx) ** 2 + (py - cy) ** 2
            wi = w[i] * np.exp(-d2 / (0.30 + 0.12 * np.sin(t * 0.7 + i)))
            acc += wi[..., None] * cols[i]
            wsum += wi
        base = acc / np.maximum(wsum[..., None], 1e-3)
        if self._tint_k > 0.01 and self._tint is not None:
            tint = np.array(self._tint, np.float32) / 255.0
            k = self._tint_k * (0.45 + 0.4 * np.sin(2.0 * t + 3 * r)[..., None])
            base = base * (1 - k) + tint * k
        # misty centre: brighter and whiter toward the middle, billows modulate density
        core = np.exp(-(r**2) / 0.30)
        billow = 0.5 + 0.5 * np.sin(5.0 * px + 2.0 * t) * np.sin(4.2 * py - 1.4 * t)
        mist = 0.30 * core * (0.55 + 0.45 * billow) + 0.10 * energy
        rgb = np.clip(base * (0.62 + 0.55 * billow[..., None] * 0.6) + mist[..., None], 0, 1)
        # rim light from the upper left, soft inner darkening near the edge
        rim = _smoothstep(0.55, 1.0, r) * (0.5 + 0.5 * np.cos(ang + 2.4))
        rgb = np.clip(rgb + 0.22 * rim[..., None] * np.array([0.8, 0.85, 1.0], np.float32), 0, 1)
        rgb *= (1.0 - 0.22 * _smoothstep(0.7, 1.0, r))[..., None]
        # silhouette: near-circular with faint breathing, soft edge; halo outside
        edge = 0.93 + 0.012 * np.sin(3 * ang + t) + 0.02 * energy * np.sin(5 * ang - 2 * t) + 0.015 * np.sin(0.8 * t)
        body = _smoothstep(edge + 0.05, edge - 0.10, r)
        halo = 0.18 * np.exp(-(((r - edge) / 0.12) ** 2)) * (1 - body)
        alpha = np.clip(body * (0.80 + 0.20 * core) + halo, 0, 1)
        out = np.zeros((self.res, self.res, 4), np.uint8)
        out[..., :3] = (rgb * 255).astype(np.uint8)
        out[..., 3] = (alpha * 255).astype(np.uint8)
        return out

    def _tick(self, mob, dt):
        self._blend_state(dt)
        self.phase += dt * (0.6 + 1.6 * self._speed)
        mob.pixel_array = self._frame()
        return mob


def render_still(path: str, state: str = "idle", t: float = 3.0, res: int = 520):
    """Debug helper: write one PNG of the orb on the stage colour."""
    from PIL import Image

    o = Orb.__new__(Orb)
    # build without Manim machinery
    o.res = res
    o.phase = t
    o.level = 0.0
    o.seed = 7
    w, sp, en, tint = STATES[state]
    o._weights, o._speed, o._energy = np.array(w, float), sp, en
    o._tint, o._tint_k = tint or (None, 0.0)
    yy, xx = np.mgrid[-1 : 1 : complex(res), -1 : 1 : complex(res)]
    o._x, o._y = xx.astype(np.float32), yy.astype(np.float32)
    o._r = np.sqrt(o._x**2 + o._y**2)
    o._ang = np.arctan2(o._y, o._x)
    arr = Orb._frame(o)
    bg = Image.new("RGBA", (res, res), (0x08, 0x0F, 0x29, 255))
    bg.alpha_composite(Image.fromarray(arr, "RGBA"))
    bg.convert("RGB").save(path)
