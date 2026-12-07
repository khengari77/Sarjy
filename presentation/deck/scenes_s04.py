"""Act I, scene 4: the responsibility map. See ../SCENE_PLAN.md section 5."""

# ruff: noqa: F403, F405

import os

from common import *  # noqa: F403

BOX_W, BOX_H = 3.85, 1.5
X = (-4.55, 0.0, 4.55)
Y_TOP, Y_BOTTOM = 1.15, -0.9

# name, what it owns, what it must never do (source: ../research/03-system-map.md)
ROLES = (
    ("Browser", "shows the app", "never decides"),
    ("LiveKit", "carries the audio", "never thinks"),
    ("Voice worker", "streams audio and words", "keeps no memory of you"),
    ("Server (API)", "owns your data and the rules, the single source of truth", "never takes the browser's word"),
    ("Database", "the durable record", "never stores raw audio"),
    ("Providers", "rented skills (speech to text, language model, text to speech)", "never gets the whole turn"),
)

# one turn: browser -> LiveKit -> worker -> API, with providers rented by the worker
TURN = ("Browser", "LiveKit", "Worker", "API", "Providers")

# the rules of the game (free plan, one model, caps: ../research/05-sacrifices-ledger.md;
# call minutes: task brief / ../SCENE_PLAN.md section 5, scene 4)
RULES = (
    "free hosting in one European region",
    "one language model (DeepSeek)",
    "daily money caps that fail closed",
    "1,000 call minutes a month",
)


def _role_box(name, role, never):
    box = card(BOX_W, BOX_H, fill=PANEL)
    head = T(name, 20, TEXT, SEMIBOLD)
    head.align_to(box.get_corner(UL), UL).shift(RIGHT * 0.2 + DOWN * 0.17)
    body = fit_text_in(role, BOX_W - 0.4, 0.66, size=16, color=TEXT, max_lines=2)
    if len(body) > 1:
        body.arrange(DOWN, buff=0.07, aligned_edge=LEFT)
    body.next_to(head, DOWN, buff=0.16).align_to(head, LEFT)
    ban = fit_text_in(never, BOX_W - 0.34, 0.3, size=14, color=MUTED, max_lines=1)
    ban.align_to(box.get_corner(DL), DL).shift(RIGHT * 0.17 + UP * 0.14)
    return VGroup(box, head, body, ban)


def _arrow(start, end, colour):
    return Arrow(
        start,
        end,
        buff=0,
        color=colour,
        stroke_width=2.2,
        tip_length=0.11,
        max_tip_length_to_length_ratio=0.4,
    )


def _elbow(x0, y0, y_mid, x1, y1, colour):
    """A connector that leaves the top row, runs along the row gap and drops into the bottom row."""
    stem = Line([x0, y0, 0], [x0, y_mid, 0], stroke_color=colour, stroke_width=2.2)
    run = Line([x0, y_mid, 0], [x1, y_mid, 0], stroke_color=colour, stroke_width=2.2)
    drop = _arrow([x1, y_mid, 0], [x1, y1, 0], colour)
    return VGroup(stem, run, drop)


def _rule(text):
    w, h = 3.0, 0.95
    box = card(w, h, fill=ELEV, stroke=ACCENT_T, r=h / 2)
    box.set_stroke(opacity=0.7)
    label = fit_text_in(text, w - 0.5, h - 0.3, size=16, color=ACCENT_T, weight=MEDIUM, max_lines=2)
    label.move_to(box)
    return VGroup(box, label)


class S04SystemMap(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "I · The app"
    TITLE = "Who does what"
    LIT = NODES

    def _light(self, lit):
        target = minimap(lit, MINIMAP_SCALE)
        target.move_to([W / 2 - MINIMAP_MARGIN, H / 2 - MINIMAP_MARGIN, 0], aligned_edge=UR)
        self.play(Transform(self.mm, target), run_time=0.4)

    def build(self):
        self.begin_beat()
        # Step notes describe the slide they open; the header of slide 1 is built here.
        self._base_slide_config.notes = (
            "Six parts, six jobs. Each box also says what that part must never do, "
            "so the boundary is as visible as the role."
        )

        boxes = VGroup()
        for i, (name, role, never) in enumerate(ROLES):
            x, y = X[i % 3], (Y_TOP if i < 3 else Y_BOTTOM)
            boxes.add(_role_box(name, role, never).move_to([x, y, 0]))
        self.solid(*boxes)

        self.play(LaggedStart(*[FadeIn(b, shift=UP * 0.2) for b in boxes], lag_ratio=0.1), run_time=1.6)
        self.wait(9.0)
        self.hold(
            notes=(
                "One turn runs left to right and down: your voice reaches the browser, LiveKit carries it, "
                "the worker streams audio and words, the server owns the turn and the record, and providers "
                "rent the speech and language skills."
            )
        )

        # --- step 2: one turn, as the coloured hops --------------------------
        links = VGroup(
            _arrow([-2.6, Y_TOP, 0], [-1.95, Y_TOP, 0], HEAR),
            _arrow([1.95, Y_TOP, 0], [2.6, Y_TOP, 0], HEAR),
            _elbow(2.75, 0.4, 0.18, -2.6, -0.13, REMEMBER),
            _arrow([-2.6, Y_BOTTOM, 0], [-1.95, Y_BOTTOM, 0], REMEMBER),
            _arrow([4.55, 0.4, 0], [4.55, -0.15, 0], THINK),
            _arrow([4.15, -0.15, 0], [4.15, 0.4, 0], SPEAK),
        )
        self._light(TURN)
        self.play(LaggedStart(*[Create(link) for link in links], lag_ratio=0.15), run_time=1.8)
        self.wait(8.0)
        self.hold(
            notes=(
                "The same hop colours as scene 3: blue for hearing, amber for the server building the turn, "
                "lilac for thinking, green for speaking. Nothing here holds state that belongs to another box."
            )
        )

        # --- step 3: the rules of the game ----------------------------------
        self.play(FadeOut(boxes), FadeOut(links), run_time=0.8)
        self._light(NODES)
        head = T("the rules of the game", 26, TEXT, SEMIBOLD).move_to([0, 1.35, 0])
        rules = VGroup(*[_rule(text) for text in RULES])
        spacing = 3.28
        for i, rule in enumerate(rules):
            rule.move_to([(i - 1.5) * spacing, -0.35, 0])
        self.play(FadeIn(head, shift=UP * 0.2), run_time=0.6)
        self.play(LaggedStart(*[FadeIn(r, shift=DOWN * 0.2) for r in rules], lag_ratio=0.15), run_time=1.2)
        self.solid(head, *rules)
        if os.environ.get("SARJY_LAYOUT_CHECK"):
            lint_layout(self, getattr(self, "_solids", ()))
        self.wait(7.5)

        self.sowhat("Six jobs, clear rules: the server owns the truth.")
        self.wait(2.5)
