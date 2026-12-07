"""Scene 3 (v3): a small model (Jev) decides meaning; code only guards the limits. See ../SCENE_PLAN.md.

Facts (origin/main, 7 Dec): docs/voice-commands.md, docs/jev-ui-commands.md, docs/jev-answer-eval.md,
apps/api/app/domain/ui_routing.py, commits fc0d9d80 (R1) and 5b3a2436 (R2), PR #439 (R3).
"""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

CODE = "apps/api/app/domain/ui_routing.py"


def _col(x, y, n, title, body, foot, color, w=3.5, h=3.0):
    box = card(w, h, fill=PANEL, stroke=color)
    b = badge(n, color)
    t = fit_text_in(title, w - 0.95, 0.4, 18, TEXT, SEMIBOLD, 1)
    head = VGroup(b, t).arrange(RIGHT, buff=0.18)
    body_t = fit_text_in(body, w - 0.45, 1.35, 15, TEXT, NORMAL, 5)
    f = tag(foot, color)
    g = VGroup(head, body_t, f).arrange(DOWN, buff=0.22, aligned_edge=LEFT)
    g.move_to(box)
    return VGroup(box, g).move_to([x, y, 0])


def _arrow(x0, x1, y, text):
    a = Arrow([x0, y, 0], [x1, y, 0], buff=0, color=MUTED, stroke_width=2.5, max_tip_length_to_length_ratio=0.3)
    lab = T(text, 14, MUTED).next_to(a, UP, buff=0.06)
    return VGroup(a, lab)


class N06JevCommands(Deck):
    NUM = 3
    ACT = "II · How it works"
    TITLE = "A small model decides meaning; code guards the limits"
    LIT = ("Worker", "API", "Providers")

    def build(self):
        self.begin_beat()

        # ---- step 1: the order every utterance takes ------------------------------
        Y = 0.45
        c1 = _col(
            -4.7,
            Y,
            1,
            "Exact phrase table",
            "The whole sentence must match: “dark mode”, “end the call”, “be more serious”. "
            "A phrase inside a longer sentence is conversation.",
            "free · no model call",
            GOOD,
        )
        c2 = _col(
            0,
            Y,
            2,
            "Jev, a small model",
            "One request with up to nine choice questions: which command, which setting, memory, "
            "yes or no. It acts only when the answers agree at 0.85 or higher.",
            "never blocks the turn",
            ACCENT_T,
        )
        c3 = _col(
            4.7,
            Y,
            3,
            "Main model",
            "Everything else is conversation. When Jev hears “remember …”, it makes the "
            "model call its memory tool on the first reply.",
            "DeepSeek",
            THINK,
        )
        a1 = _arrow(-2.85, -1.85, Y, "no match")
        a2 = _arrow(1.85, 2.85, Y, "not sure")
        path = chip(CODE, ACCENT_T, size=14).move_to([0, -1.65, 0])
        self.solid(c1, c2, c3, path)
        self.layer(a1, a2)
        self.play(FadeIn(c1, shift=RIGHT * 0.15), run_time=0.5)
        self.play(FadeIn(a1), FadeIn(c2, shift=RIGHT * 0.15), run_time=0.6)
        self.play(FadeIn(a2), FadeIn(c3, shift=RIGHT * 0.15), run_time=0.6)
        self.play(FadeIn(path), run_time=0.3)
        self.wait(3.0)
        self.hold(
            notes="Order: the exact phrase table, then Jev, then the main model. An exact match never calls Jev. Jev answers up to nine choice questions in one call and acts only when the answers agree at 0.85 or more. Remember needs 0.85; forget and recall 0.75, because forget only previews and recall only reads."
        )

        # ---- step 2: three decisions moved to Jev since 2 Dec ---------------------
        self.play(FadeOut(VGroup(c1, c2, c3, a1, a2, path)), run_time=0.4)
        kick = T("Since 2 December, Jev also decides:", 16, MUTED, MEDIUM).move_to([-6.4, 2.2, 0], aligned_edge=LEFT)
        Y2 = 0.6
        r1 = _col(
            -4.4,
            Y2,
            1,
            "Does a new fact replace an old one?",
            "“I moved to Dubai” replaces “I live in Cairo”. “I like espresso” keeps “I prefer tea”.",
            "22 of 22 live cases · regex had 11",
            REMEMBER,
            w=4.1,
            h=2.4,
        )
        r2 = _col(
            0,
            Y2,
            2,
            "Is that a yes to my question?",
            "“yeah sure”, “uh yeah go ahead” and “nah” now count when Sarjy asks to end the call or save a fact.",
            "62 of 63 replies · was 24",
            ACCENT_T,
            w=4.1,
            h=2.4,
        )
        r3 = _col(
            4.4,
            Y2,
            3,
            "What did you mean in Wordle?",
            "“give me another word” starts a new round; “I give up” gets a hint word, never the answer.",
            "the server keeps the answer",
            LEARN,
            w=4.1,
            h=2.4,
        )
        self.solid(kick, r1, r2, r3)
        self.play(FadeIn(kick), run_time=0.3)
        for r in (r1, r2, r3):
            self.play(FadeIn(r, shift=UP * 0.12), run_time=0.5)
            self.wait(1.2)
        self.hold(
            notes="R1: for each of the three closest saved facts, Jev answers 'does this replace it?'. On the live set regex got 11 of 22, Jev 22 of 22. R2: on 63 labelled replies, yes-detection went from 24 to 62 for ending the call and 61 for memory, with no wrong action. R3: in Wordle the hint uses an untried letter, never the answer."
        )

        # ---- step 3: what code still owns --------------------------------------------
        head = T("Code only guards limits:", 16, MUTED, MEDIUM)
        guards = VGroup(
            chip("a password with its value: never saved", ERROR, size=14),
            chip("over 25 words: no Jev call", MUTED, size=14),
            chip("Jev slow or down: the turn goes on", MUTED, size=14),
        ).arrange(RIGHT, buff=0.25)
        row = VGroup(head, guards).arrange(RIGHT, buff=0.3)
        fit(row, w=W - 2 * SAFE)
        row.move_to([0, -1.3, 0])
        self.solid(row)
        self.play(FadeIn(head), LaggedStart(*[FadeIn(g, shift=UP * 0.1) for g in guards], lag_ratio=0.2), run_time=0.9)
        self.solid(self.sowhat("No regex decides what you meant; it only holds the line."))
        self.wait(3.0)
        self.hold(
            notes="Code still blocks a credential stated with its value, skips Jev for messages over 25 words, and if Jev fails three times or takes over 1.2 s, the turn simply continues."
        )
