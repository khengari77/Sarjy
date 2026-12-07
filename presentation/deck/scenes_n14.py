"""Scene 11 (v3): latency ideas tried and dropped, each with its result. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *

PIVOT = np.array([0.0, 1.20, 0.0])
ARM = 2.60
TIP = 0.13  # radians, right side down: "bought" weighs more
HANG = 0.85
STONE_W, STONE_H = 2.05, 2.7

# src: docs/latency-progress.md / "What did not work or was dropped"
IDEAS = [
    ("Preemptive generation", "kept off", "early replies were often incomplete"),
    ("End-of-turn wait 1.0 s", "reverted", "cut off a hesitant speaker 3 times"),
    ("Prompt-cache work", "skipped", "no link to first-chunk time"),
    ("First clause to speech early", "dropped", "measured, no gain"),
    ("Data copy in the worker", "replaced", "speculation did it; the API stays the source"),
]


def _stone(w=STONE_W, h=STONE_H):
    r = w / 2
    pts = [[-r, -h / 2, 0], [-r, h / 2 - r, 0]]
    for ang in np.linspace(np.pi, 0, 25):
        pts.append([r * np.cos(ang), h / 2 - r + r * np.sin(ang), 0])
    pts.append([r, -h / 2, 0])
    m = VMobject(fill_color=PANEL, fill_opacity=1, stroke_color=LINE, stroke_width=1.5)
    m.set_points_as_corners(pts)
    return m


def _tombstone(idea, verdict, number):
    stone = _stone()
    name = fit_text_in(idea, 1.6, 0.85, 16, TEXT, MEDIUM, max_lines=3, align=ORIGIN)
    ver = fit_text_in(verdict, 1.6, 0.4, 15, BAD, MEDIUM, max_lines=1, align=ORIGIN)
    num = fit_text_in(number, 1.6, 0.7, 15, MUTED, NORMAL, max_lines=2, align=ORIGIN)
    txt = VGroup(name, ver, num).arrange(DOWN, buff=0.28)
    txt.move_to(stone).shift(DOWN * 0.2)
    return VGroup(stone, txt)


def _scale():
    """One group: beam tilted first, then pans and strings hung from the tilted endpoints."""
    left = PIVOT + np.array([-ARM * np.cos(TIP), ARM * np.sin(TIP), 0.0])
    right = PIVOT + np.array([ARM * np.cos(TIP), -ARM * np.sin(TIP), 0.0])
    beam = Line(left, right, stroke_color=MUTED, stroke_width=7)
    base_y = -0.55
    base = card(1.8, 0.12, fill=ELEV, r=0.06).move_to([0, base_y, 0])
    pillar = Line([0, base_y, 0], PIVOT, stroke_color=LINE, stroke_width=6)
    pivot = Circle(radius=0.13, fill_color=ACCENT_T, fill_opacity=1, stroke_width=0).move_to(PIVOT)
    parts = VGroup(base, pillar, beam, pivot)
    plates = []
    for end, col in ((left, MUTED), (right, GOOD)):
        plate_c = end + np.array([0, -HANG, 0])
        plate = card(2.0, 0.13, fill=ELEV, r=0.06).move_to(plate_c)
        for dx in (-0.9, 0.9):
            parts.add(Line(end, plate_c + np.array([dx, 0, 0]), stroke_color=LINE, stroke_width=1.4))
        parts.add(plate)
        plates.append((plate_c, col))
    return parts, plates


class N14TriedDropped(Deck):
    NUM = 11
    ACT = "IV · Deep dive: latency"
    TITLE = "Five ideas did not make it, and each has a reason"
    LIT = ()

    def build(self):
        self.begin_beat()
        ground = Line([-6.2, -1.45, 0], [6.2, -1.45, 0], stroke_color=LINE, stroke_width=2)
        stones = VGroup(*[_tombstone(*it) for it in IDEAS])
        stones.arrange(RIGHT, buff=0.25).move_to([0, 0.0, 0])
        stones.align_to(ground, DOWN).shift(UP * 0.02)
        self.solid(*stones)
        self.play(Create(ground), run_time=0.4)
        self.play(LaggedStart(*[FadeIn(s, shift=UP * 0.3) for s in stones], lag_ratio=0.2), run_time=2.0)
        self.wait(4.0)
        self.solid(self.sowhat("What failed stays on record, with its result."))
        self.wait(3.5)
        self.hold(
            notes="Preemptive generation, LiveKit's early reply, was switched on by accident through the endpointing "
            "settings and produced incomplete replies, so it stays off. A 1.0 s end-of-turn limit improved the slow "
            "tail in one run, then cut off my own hesitant speech three times the same afternoon, so it went back to "
            "1.2 s. Prompt caching: DeepSeek never caches the last 128 to 255 tokens, and the hit rate showed no link "
            "to first-chunk time, so I skipped it. Sending the first clause to speech early was measured and dropped. "
            "A per-chat data copy in the worker was replaced by speculative start, which keeps the API as the only "
            "authority over erasure, saves and limits."
        )
