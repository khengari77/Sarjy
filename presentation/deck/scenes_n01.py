"""Scene 1 (v3): what Sarjy is, with real screenshots (merges the old N02 tour). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *

APP = HERE / "assets" / "app" / "v3"

POINTS = (
    ("Talk to it", "Speak naturally, and interrupt it at any time.", HEAR),
    ("It remembers", "Facts about you are kept across conversations.", REMEMBER),
    ("You stay in control", "Every memory is listed; undo, hide or delete it.", LEARN),
)


def _shot(name, w):
    """A screenshot at its true aspect ratio inside a rounded frame; returns (group, frame)."""
    img = ImageMobject(str(APP / (name if "." in name else f"small_{name}.jpg")))
    img.scale_to_fit_width(w)
    frame = RoundedRectangle(
        width=img.width + 0.08,
        height=img.height + 0.08,
        corner_radius=0.12,
        stroke_color=LINE,
        stroke_width=STROKE_STRONG,
        fill_opacity=0,
    ).move_to(img)
    return Group(img, frame), frame


def _cap(text, under, w):
    t = fit_text_in(text, w, 0.7, size=16, color=MUTED, max_lines=2, align=ORIGIN)
    t.next_to(under, DOWN, buff=0.2)
    return t


class N01Meet(Deck):
    NUM = 1
    ACT = "I · Sarjy"
    TITLE = "Sarjy is a voice assistant that remembers, and you stay in control"
    LIT = ()

    def build(self):
        self.begin_beat()

        # --- step 1: the app, and three promises -----------------------------------
        g1, f1 = _shot("03-speaking", 6.3)
        g1.move_to([-3.05, 0.25, 0])
        c1 = _cap("the live app, mid-answer", f1, 6.3)
        rows = VGroup()
        for i, (head, body, col) in enumerate(POINTS, start=1):
            b = badge(i, col)
            h = T(head, 20, TEXT, SEMIBOLD)
            t = fit_text_in(body, 4.3, 0.6, size=16, color=MUTED, max_lines=2)
            txt = VGroup(h, t).arrange(DOWN, buff=0.08, aligned_edge=LEFT)
            rows.add(VGroup(b, txt).arrange(RIGHT, buff=0.22, aligned_edge=UP))
        rows.arrange(DOWN, buff=0.4, aligned_edge=LEFT).move_to([3.75, 0.3, 0])
        self.solid(f1, c1, *rows)
        self.play(FadeIn(g1, scale=0.97), FadeIn(c1), run_time=0.8)
        self.play(LaggedStart(*[FadeIn(r, shift=UP * 0.1) for r in rows], lag_ratio=0.3), run_time=1.5)
        self.wait(1.5)
        self.hold(
            notes="Sarjy is a voice assistant in the browser: tap the orb and talk, interrupt it whenever you like. "
            "It remembers facts about you across conversations, and it shows you every one of them. "
            "These are real screenshots of the hosted app, taken on 7 December."
        )

        # --- step 2: memory you can see and undo -----------------------------------
        self.play(FadeOut(g1), FadeOut(c1), FadeOut(rows), run_time=0.5)
        ga, fa = _shot("zoom_toast.jpg", 5.4)
        gb, fb = _shot("zoom_memory.jpg", 6.0)
        ga.move_to([-3.6, 0.6, 0])
        gb.move_to([3.0, 0.15, 0])
        ca = _cap("saved automatically, with Undo right there", fa, 5.4)
        cb = _cap("every memory listed: hide, restore or delete", fb, 6.0)
        self.solid(fa, fb, ca, cb)
        self.play(FadeIn(ga), FadeIn(ca), run_time=0.7)
        self.play(FadeIn(gb), FadeIn(cb), run_time=0.7)
        self.wait(2.0)
        self.hold(
            notes="In automatic mode Sarjy saves a lasting fact on its own and says so: a 'Remembered' note with "
            "Undo. The memory window lists everything it keeps; a hidden fact is not used until you restore it. "
            "Only credentials are never saved."
        )

        # --- step 3: the external API, and why ------------------------------------
        self.play(FadeOut(ga), FadeOut(gb), FadeOut(ca), FadeOut(cb), run_time=0.5)
        gc, fc = _shot("10-web-search", 6.3)
        gc.move_to([-3.05, 0.35, 0])
        cc = _cap("a weather answer, and what Sarjy saw to give it", fc, 6.3)
        box = card(5.1, 3.4, fill=PANEL, stroke=ACCENT_T, r=R_PANEL).move_to([3.45, 0.35, 0])
        head = T("External APIs: weather and web search", 18, TEXT, SEMIBOLD)
        fit(head, w=4.6)
        src = T("Open-Meteo forecasts · DeepSeek web search", 14, ACCENT_T)
        fit(src, w=4.6)
        why = fit_text_in(
            "A model only knows what it was trained on. Weather and search answer 'now' questions, like "
            "this weekend's forecast or today's news, which a voice assistant gets all the time. The lookup "
            "is shown in 'What Sarjy saw', so you can check it.",
            4.6,
            1.9,
            size=16,
            color=MUTED,
            max_lines=7,
        )
        inner = VGroup(head, src, why).arrange(DOWN, buff=0.18, aligned_edge=LEFT).move_to(box)
        self.solid(fc, cc, VGroup(box, inner))
        self.play(FadeIn(gc), FadeIn(cc), run_time=0.7)
        self.play(FadeIn(box), FadeIn(inner, shift=UP * 0.1), run_time=0.8)
        self.solid(self.sowhat("Useful by voice, remembered across chats, always under your control."))
        self.wait(3.0)
        self.hold(
            notes="The brief asked for at least one external API. Sarjy calls Open-Meteo for weather and DeepSeek's "
            "web search for current facts. Why: these are the questions a model cannot answer from training, and "
            "people ask them by voice all the time. 'What Sarjy saw' shows the lookup it used, so an answer can be "
            "checked."
        )
