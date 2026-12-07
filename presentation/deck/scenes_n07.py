"""Scene 4 (v3): memory works in the background: act, show, undo. See ../SCENE_PLAN.md.

Facts (origin/main, 7 Dec): apps/api/app/services/memory_observer.py, apps/api/app/services/temporary_memory.py,
apps/api/app/domain/memory_policy.py, services/voice-agent/main.py (_observe_memory), commit fc0d9d80 (R1).
"""

# ruff: noqa: F403, F405

import numpy as np
from common import *  # noqa: F403
from PIL import Image

CODE = "apps/api/app/services/memory_observer.py"
V3 = HERE / "assets" / "app" / "v3"


def _crop(name, box, w):
    """A cropped app screenshot inside a rounded frame; returns (group, frame)."""
    arr = np.array(Image.open(V3 / f"small_{name}.jpg").convert("RGB").crop(box))
    img = ImageMobject(arr)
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


def _box(text, color, w, h, size=16, lines=2):
    b = card(w, h, fill=PANEL, stroke=color)
    t = fit_text_in(text, w - 0.35, h - 0.2, size, TEXT, MEDIUM, lines, align=ORIGIN).move_to(b)
    return VGroup(b, t)


def _arrow(a, b, color=MUTED, dashed=False):
    cls = DashedLine if dashed else Line
    ln = cls(a, b, stroke_color=color, stroke_width=2.5)
    ln.add_tip(tip_length=0.16, tip_width=0.16)
    return ln


def _scope(title, body, color, w, h):
    box = card(w, h, fill=PANEL, stroke=color)
    t = T(title, 18, color, SEMIBOLD)
    b = fit_text_in(body, w - 0.45, h - 0.75, 15, TEXT, NORMAL, 4)
    g = VGroup(t, b).arrange(DOWN, buff=0.16, aligned_edge=LEFT).move_to(box)
    g.shift(RIGHT * (box.get_left()[0] + 0.25 - g.get_left()[0]))
    return VGroup(box, g)


class N07Memory(Deck):
    NUM = 4
    ACT = "II · How it works"
    TITLE = "Memory works in the background: act, show, undo"
    LIT = ("Worker", "API", "Database")

    def build(self):
        self.begin_beat()

        # ---- step 1: two lanes, the reply never waits for the save ------------------
        YA, YB = 1.75, -0.05
        la = T("reply path", 14, MUTED, MEDIUM).move_to([-6.45, YA + 0.62, 0], aligned_edge=LEFT)
        lb = T("after the reply, in the background", 14, MUTED, MEDIUM).move_to(
            [-4.75, YB + 1.02, 0], aligned_edge=LEFT
        )
        speak = _box("You: “I really like green tea”", HEAR, 3.0, 0.8).move_to([-4.95, YA, 0])
        reply = _box("Sarjy answers", SPEAK, 2.2, 0.8).move_to([-1.2, YA, 0])
        a1 = _arrow(speak.get_right() + RIGHT * 0.05, reply.get_left() + LEFT * 0.05)
        jev = _scope(
            "Jev checks",
            "A lasting fact? Which kind? Taking something back? Does it replace a fact already saved?",
            ACCENT_T,
            3.0,
            1.75,
        ).move_to([-4.95, YB, 0])
        save = _box("Saved for good, across chats", REMEMBER, 2.2, 1.0, size=15).move_to([-1.2, YB, 0])
        a2 = _arrow(speak.get_bottom() + DOWN * 0.05, jev.get_top() + UP * 0.05, dashed=True)
        a3 = _arrow(jev.get_right() + RIGHT * 0.05, save.get_left() + LEFT * 0.05)
        toast, tframe = _crop("04-toast", (590, 650, 925, 725), 4.4)
        toast.move_to([3.85, YB, 0])
        a4 = _arrow(save.get_right() + RIGHT * 0.05, tframe.get_left() + LEFT * 0.08)
        tcap = T("what you see: one tap undoes it", 14, MUTED).next_to(tframe, DOWN, buff=0.18)
        limit = tag("limit: the save can land a moment after the reply", ERROR).move_to([-3.6, -1.45, 0])
        path = chip(CODE, ACCENT_T, size=14).move_to([3.85, -1.45, 0])
        self.solid(la, lb, speak, reply, jev, save, tframe, tcap, limit, path)
        self.layer(a1, a2, a3, a4)
        self.play(FadeIn(la), FadeIn(speak), run_time=0.4)
        self.play(Create(a1), FadeIn(reply), run_time=0.5)
        self.play(FadeIn(lb), Create(a2), FadeIn(jev), run_time=0.6)
        self.play(Create(a3), FadeIn(save), run_time=0.5)
        self.play(Create(a4), FadeIn(toast), FadeIn(tcap), run_time=0.6)
        self.play(FadeIn(limit), FadeIn(path), run_time=0.4)
        self.wait(3.0)
        self.hold(
            notes="After a finished user turn, the worker calls POST /internal/agent/memory/observe in the background "
            "(services/voice-agent/main.py, _observe_memory), after the reply. Jev rates three questions (a fact? "
            "which tier? negated?) and, for each of at most 3 closest saved facts, 'does the new fact replace this "
            "one?'. A save returns a journalled change; the worker publishes it and the app shows 'Remembered' with "
            "Undo. Failures are quiet no-ops. The next turn waits for a save in flight up to a cap; a slower save "
            "still lands, just later."
        )

        # ---- step 2: two kinds of memory, and what is never kept --------------------
        self.play(
            FadeOut(Group(la, lb, speak, reply, jev, save, toast, tcap, a1, a2, a3, a4, limit, path)), run_time=0.4
        )
        temp = _scope(
            "Temporary: this chat",
            "The chat's key facts, kept without asking in every mode. They end with the chat; a permanent fact wins.",
            LEARN,
            5.9,
            1.45,
        ).move_to([-3.45, 1.5, 0])
        perm = _scope(
            "Permanent: across chats",
            "From “remember …” or a lasting fact. Automatic (default) saves it, then shows "
            "“Remembered” with Undo. Ask first asks one yes/no. Off keeps nothing.",
            REMEMBER,
            5.9,
            1.75,
        ).move_to([-3.45, -0.25, 0])
        never = chip("never saved: a password, card or ID number with its value", ERROR, size=14)
        never.move_to([-3.45, -1.6, 0])
        win, wframe = _crop("05-memory-window", (220, 66, 640, 412), 4.6)
        win.move_to([3.6, 0.45, 0])
        wcap = T("the memory window lists every saved fact", 14, MUTED).next_to(wframe, DOWN, buff=0.18)
        self.solid(temp, perm, never, wframe, wcap)
        self.play(FadeIn(temp, shift=UP * 0.12), run_time=0.5)
        self.play(FadeIn(perm, shift=UP * 0.12), run_time=0.5)
        self.play(FadeIn(win), FadeIn(wcap), run_time=0.6)
        self.play(FadeIn(never), run_time=0.4)
        self.solid(self.sowhat("Sarjy acts, shows what it did, and Undo is one tap away."))
        self.wait(3.5)
        self.hold(
            notes="memory_policy.decide: Off skips; a credential is skipped in any mode; Ask first, or a negated fact, "
            "asks. Automatic saves permanently, health, money and other people included; Undo is the consent step. "
            "Temporary memory (temporary_memory.py) holds one conversation's key facts, always on, and refuses "
            "credentials, ID, card and phone numbers and emails. Forget by voice says how many facts match and asks "
            "first; 'undo' restores. Limit: the user guide still says health facts wait for a card; the code no "
            "longer does."
        )
