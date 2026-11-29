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

    def __init__(self, size: float = 3.0, res: int = 132, out_res: int = 320, state: str = "idle", seed: int = 7, **kw):
        self.res = res
        self.out_res = out_res
        self._acc = 0.0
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
        self._x, self._y = (xx * 1.3).astype(np.float32), (yy * 1.3).astype(np.float32)
        self._r = np.sqrt(self._x**2 + self._y**2)
        self._ang = np.arctan2(self._y, self._x)
        arr = self._frame()
        super().__init__(arr, **kw)
        self.scale_to_fit_width(size * 1.3)  # bitmap spans 1.3x the body so the halo fades inside it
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
    def _fbm(self, px, py, t, octaves=5):
        """Layered sinusoid noise with rotated axes, a cheap stand-in for simplex fbm. Returns 0..1."""
        tot = np.zeros_like(px)
        amp, freq, norm = 1.0, 1.6, 0.0
        for k in range(octaves):
            ca, sa = np.cos(0.9 * k + 0.3), np.sin(0.9 * k + 0.3)
            qx, qy = ca * px - sa * py, sa * px + ca * py
            tot += (
                amp
                * np.sin(freq * qx + 0.7 * t * (1 + 0.3 * k) + 1.7 * k + self.seed)
                * np.cos(freq * 0.83 * qy - 0.5 * t * (1 + 0.2 * k) + 0.9 * k)
            )
            norm += amp
            amp *= 0.55
            freq *= 1.95
        return 0.5 + 0.5 * tot / norm

    def _frame(self) -> np.ndarray:
        t = self.phase
        x, y, r, ang = self._x, self._y, self._r, self._ang
        energy = float(np.clip(self._energy + 0.55 * self.level, 0, 1))
        # two-pass domain warp for wispy, folded billows
        w1 = self._fbm(x * 0.9, y * 0.9, t * 0.8, 3)
        w2 = self._fbm(y * 0.9 + 3.1, x * 0.9 - 1.7, t * 0.7, 3)
        px, py = x + 0.55 * (w1 - 0.5), y + 0.55 * (w2 - 0.5)
        cols = np.array(PALETTE, np.float32) / 255.0
        w = self._weights.astype(np.float32)
        acc = np.zeros(x.shape + (3,), np.float32)
        wsum = np.zeros(x.shape, np.float32)
        for i in range(len(PALETTE)):
            a = i * 1.047 + 0.37 * t * (1 + 0.1 * i) + self.seed
            cx, cy = 0.5 * np.cos(a) * (0.6 + 0.4 * np.sin(0.5 * t + i)), 0.5 * np.sin(a * 0.9 + i)
            d2 = (px - cx) ** 2 + (py - cy) ** 2
            dens = self._fbm(px * 1.3 + i, py * 1.3 - i, t + i, 4)
            wi = w[i] * np.exp(-d2 / (0.20 + 0.06 * np.sin(t * 0.7 + i))) * (0.25 + 1.1 * dens**1.5)
            acc += wi[..., None] * cols[i]
            wsum += wi
        base = acc / np.maximum(wsum[..., None], 1e-3)
        if self._tint_k > 0.01 and self._tint is not None:
            tint = np.array(self._tint, np.float32) / 255.0
            band = 0.5 + 0.5 * np.sin(3.0 * px - 2.0 * t) * np.cos(2.5 * py + 1.3 * t)
            k = (self._tint_k * (0.25 + 0.75 * band))[..., None]
            base = base * (1 - k) + tint * k
        # structure: billow shading plus bright ridges (wisps) through the middle
        billow = self._fbm(px * 2.0, py * 2.0, t * 1.2, 5)
        ridge = (1.0 - np.abs(2.0 * billow - 1.0)) ** 3
        core = np.exp(-(r**2) / 0.35)
        shade = 0.45 + 0.85 * billow
        rgb = base * shade[..., None]
        rgb = rgb + (0.30 * ridge * (0.35 + 0.65 * core) + 0.22 * core * (0.4 + energy))[..., None] * np.array(
            [0.92, 0.94, 1.0], np.float32
        )
        # pinprick highlights
        spark = self._fbm(x * 9 + 5, y * 9, t * 2.2, 2)
        rgb = rgb + (np.clip((spark - 0.86) * 8, 0, 1) * core * 0.9)[..., None]
        rim = _smoothstep(0.6, 1.0, r) * (0.5 + 0.5 * np.cos(ang + 2.4))
        rgb = rgb + 0.20 * rim[..., None] * np.array([0.8, 0.85, 1.0], np.float32)
        rgb = np.clip(rgb, 0, 1) * (1.0 - 0.28 * _smoothstep(0.72, 1.0, r))[..., None]
        edge = 0.93 + 0.012 * np.sin(3 * ang + t) + 0.02 * energy * np.sin(5 * ang - 2 * t) + 0.015 * np.sin(0.8 * t)
        body = _smoothstep(edge + 0.04, edge - 0.06, r)
        halo = 0.20 * np.exp(-(((r - edge) / 0.11) ** 2)) * (1 - body)
        alpha = np.clip(body * (0.86 + 0.14 * core) + halo, 0, 1)
        out = np.zeros((self.res, self.res, 4), np.uint8)
        out[..., :3] = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
        out[..., 3] = (alpha * 255).astype(np.uint8)
        if getattr(self, "out_res", self.res) != self.res:
            from PIL import Image

            img = Image.fromarray(out, "RGBA").resize((self.out_res, self.out_res), Image.BICUBIC)
            out = np.asarray(img)
        return out

    def _tick(self, mob, dt):
        self._blend_state(dt)
        self.phase += dt * (0.6 + 1.6 * self._speed)
        self._acc += dt
        if self._acc >= 1 / 16:
            self._acc = 0.0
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
    o._x, o._y = (xx * 1.3).astype(np.float32), (yy * 1.3).astype(np.float32)
    o._r = np.sqrt(o._x**2 + o._y**2)
    o._ang = np.arctan2(o._y, o._x)
    o._fbm = Orb._fbm.__get__(o)
    arr = Orb._frame(o)
    bg = Image.new("RGBA", (res, res), (0x08, 0x0F, 0x29, 255))
    bg.alpha_composite(Image.fromarray(arr, "RGBA"))
    bg.convert("RGB").save(path)
