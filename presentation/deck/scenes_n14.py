"""Scene 14: ideas tried and dropped, and what we traded away. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *

PIVOT = np.array([0.0, 1.20, 0.0])
ARM = 2.60
TIP = 0.13  # radians, right side down: "bought" weighs more
HANG = 0.85
STONE_W, STONE_H = 2.05, 2.7

# src: research/07-latency-pr-audit.md / "Tried and did not help, reverted or rejected"
IDEAS = [
    ("Preemptive generation", "no gain", "half the turns split"),
    ("Speech pre-warm", "no gain", "0 ms reserve"),
    ("Prompt cache", "no gain", "no change"),
    ("Build request once", "reverted", "about 10 ms"),
    ("Classify during turn start", "tail only", "0 to 4 ms"),
]
# src: research/05-sacrifices-ledger.md
TRADES = [
    ("Arabic waits,\nEnglish first", "never a wrong-\nlanguage voice"),
    ("no silent provider\nfallback", "no hidden\nsecond bill"),
    ("preemptive\ngeneration off", "correct turn\ncount"),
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
    TITLE = "Tried, dropped, and traded"
    LIT = ()

    def build(self):
        self.begin_beat()
        self._base_slide_config.notes = "Five latency ideas were tried and dropped; each has a measured result."

        # --- step 1: tombstones -------------------------------------------
        ground = Line([-6.2, -1.45, 0], [6.2, -1.45, 0], stroke_color=LINE, stroke_width=2)
        stones = VGroup(*[_tombstone(*it) for it in IDEAS])
        stones.arrange(RIGHT, buff=0.25).move_to([0, 0.0, 0])
        stones.align_to(ground, DOWN).shift(UP * 0.02)
        self.solid(*stones)
        self.play(Create(ground), run_time=0.4)
        self.play(LaggedStart(*[FadeIn(s, shift=UP * 0.3) for s in stones], lag_ratio=0.2), run_time=2.0)
        self.wait(5.0)
        s1 = self.sowhat("Each idea that failed was dropped with a number.")
        self.wait(3.5)
        self.hold(notes="Each rejected idea has a number; that is why the rest can be trusted.")
        self.play(FadeOut(stones), FadeOut(ground), FadeOut(s1), run_time=0.5)

        # --- step 2: the scale --------------------------------------------
        parts, plates = _scale()
        gave = chip("gave up", MUTED, size=14)
        bought = chip("bought", GOOD, size=14)
        gave.move_to(plates[0][0] + np.array([0, HANG + 0.55, 0]))
        bought.move_to(plates[1][0] + np.array([0, HANG + 0.55, 0]))
        self.play(FadeIn(parts), FadeIn(gave), FadeIn(bought), run_time=0.8)
        cur = None
        for lt, rt in TRADES:
            lg = self._card(lt, plates[0][0], MUTED)
            rg = self._card(rt, plates[1][0], GOOD)
            new = VGroup(lg, rg)
            if cur is None:
                self.play(FadeIn(new), run_time=0.4)
            else:
                self.play(FadeOut(cur), FadeIn(new), run_time=0.4)
            cur = new
            self.wait(2.6)
        self.solid(gave, bought, cur)
        self.hold(notes="None of these were free; each was a trade on purpose.")
        s2 = self.sowhat("None of these were free; each was a trade on purpose.")
        self.wait(2.5)
        self.hold(notes="The failed experiments are kept in the repository record, with their numbers.")
        self.play(FadeOut(parts), FadeOut(gave), FadeOut(bought), FadeOut(cur), FadeOut(s2), run_time=0.5)

        # --- step 3: honest line ------------------------------------------
        box = card(10.0, 2.0, fill=PANEL)
        line = fit_text_in(
            "We keep the experiments that failed; the numbers are in the repo.",
            9.0,
            1.4,
            28,
            TEXT,
            MEDIUM,
            max_lines=2,
            align=ORIGIN,
        )
        line.move_to(box)
        self.solid(VGroup(box, line))
        self.play(FadeIn(VGroup(box, line), shift=UP * 0.15), run_time=0.7)
        self.wait(4.0)
        self.sowhat("Dropped ideas stay on record, with their results.")
        self.wait(2.0)

    def _card(self, text, plate_c, color):
        box = card(2.9, 0.95, fill=PANEL, stroke=color)
        txt = fit_text_in(text.replace("\n", " "), 2.6, 0.75, 16, TEXT, MEDIUM, max_lines=2, align=ORIGIN)
        txt.move_to(box)
        g = VGroup(box, txt)
        g.move_to(plate_c + np.array([0, -0.07 - 0.15 - 0.475, 0]))
        return g
