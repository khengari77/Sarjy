"""Scene N02: what the app does, shown with real screenshots (Act I)."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

APP = HERE / "assets" / "app"


def _shot(name, w):
    """A screenshot at its true aspect ratio inside a rounded frame; returns (group, frame)."""
    img = ImageMobject(str(APP / f"small_{name}.jpg"))
    img.scale_to_fit_width(w)
    frame = RoundedRectangle(
        width=img.width + 0.1,
        height=img.height + 0.1,
        corner_radius=R_PANEL,
        stroke_color=LINE,
        stroke_width=STROKE_STRONG,
        fill_opacity=0,
    ).move_to(img)
    return Group(img, frame), frame


def _cap(text, under, w, size=18):
    t = fit_text_in(text, w, 0.8, size=size, color=MUTED, max_lines=2, align=ORIGIN)
    t.next_to(under, DOWN, buff=0.25)
    return t


class N02Tour(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "I · The app"
    TITLE = "What the app does"
    LIT = ()

    def _show(self, mobs, solids):
        self.solid(*solids)
        self.play(*[FadeIn(m) for m in mobs], run_time=0.8)

    def _clear(self, mobs):
        self.play(*[FadeOut(m) for m in mobs], FadeOut(self.sw), run_time=0.5)

    def _pair(self, a, b, ca, cb, w=5.6, y=0.45):
        ga, fa = _shot(a, w)
        gb, fb = _shot(b, w)
        ga.move_to([-3.2, y, 0])
        gb.move_to([3.2, y, 0])
        la, lb = _cap(ca, fa, w), _cap(cb, fb, w)
        return [ga, gb, la, lb], [fa, fb, la, lb]

    def build(self):
        self.begin_beat()
        # Step 1: filmstrip
        w, y = 3.8, 0.6
        shots = [_shot(n, w) for n in ("01-idle", "02-listening", "03-speaking")]
        caps = []
        for i, ((g, f), text) in enumerate(zip(shots, ("tap the orb", "it listens", "it answers"), strict=True)):
            g.move_to([(i - 1) * (w + 0.6), y, 0])
            caps.append(_cap(text, f, w))
        mobs = [g for g, _ in shots] + caps
        self._show(mobs, [f for _, f in shots] + caps)
        self.sowhat("You talk to it, and it talks back.")
        self.hold(notes="Step one: tap the orb, it listens, it answers. These are real screenshots.")
        self._clear(mobs)
        # Step 2: a command
        g, f = _shot("06-light", 6.2)
        g.move_to([-3.3, 0.35, 0])
        bub = bubble(3.2, 0.8, "light mode", tail="left")
        bub.move_to([2.2, 1.4, 0])
        cap = fit_text_in("the screen changes, right away", 4.6, 0.8, size=20, align=ORIGIN)
        cap.move_to([3.4, -1.0, 0])
        arrow = Arrow(bub.get_bottom() + DOWN * 0.15, cap.get_top() + UP * 0.2, buff=0, color=ACCENT_T, stroke_width=3)
        mobs = [g, bub, arrow, cap]
        self._show(mobs, [f, bub, arrow, cap])
        self.sowhat("Say a command, and the app obeys.")
        self.hold(notes="Step two: a spoken command changes the screen at once.")
        self._clear(mobs)
        # Step 3: toast + memory window
        mobs, solids = self._pair(
            "04-toast",
            "05-memory-window",
            "a note appears, with Undo",
            "everything it remembers is listed: hide, restore or delete",
        )
        self._show(mobs, solids)
        self.sowhat("It tells you what it remembers, and you decide.")
        self.hold(notes="Step three: a note appears with Undo; the memory window lists everything.")
        self._clear(mobs)
        # Step 4: wordle + transcript
        mobs, solids = self._pair("07-wordle", "08-transcript", "a daily word puzzle", "the full transcript")
        self._show(mobs, solids)
        self.sowhat("A small game, and a record of every talk.")
        self.hold(notes="Step four: the daily word puzzle and the full transcript.")
