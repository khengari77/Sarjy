"""Scene 4 (v3): every control on screen can also be done by voice, and how a command reaches the screen.

Facts (origin/main, 7 Dec): docs/voice-commands.md (phrases), apps/api/app/domain/ui_routing.py (QUESTION_OPTIONS
families, CALL_CONTROL_FAMILIES asked first, PANEL_FAMILIES act on the family alone, _DETAIL_FAMILIES need a detail),
apps/api/app/domain/contracts.py (Action union), services/voice-agent/main.py publish_command (topic sarjy.command,
"effect already committed"), apps/web/src/lib/commands/commandStore.ts.
"""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

GROUPS = (
    ("Look and sound", HEAR, ("“dark mode”", "“hide captions”", "“speak slower”", "“change your voice”")),
    ("Panels", LEARN, ("“show my conversations”", "“open my memories”", "“let's play Wordle”", "“help”")),
    ("This call", ERROR, ("“end the call”", "“mute my mic”", "“start a new chat”", "“rename this chat to …”")),
    ("Memory and tone", REMEMBER, ("“turn memory off”", "“forget my job”", "“undo that”", "“be more serious”")),
)

TIERS = (
    ("Opens a panel", "Changes nothing, so a confident answer on which panel is enough.", "acts at once", GOOD),
    (
        "Changes a setting",
        "Needs two agreeing answers: which setting, and to what. Undo is one word away.",
        "acts, then says so",
        THINK,
    ),
    (
        "Controls the call",
        "End, new chat and mute are asked first when Jev decided them. There is no voice unmute: "
        "a muted mic cannot be heard.",
        "asks “are you sure?”",
        ERROR,
    ),
)

FLOW = (
    ("You speak", "“make it dark”", MUTED),
    ("Phrase table or Jev", "ui_routing.py", ACCENT_T),
    ("A typed action", "contracts.py · SetTheme", ACCENT_T),
    ("API saves it", "the setting is committed first", ACCENT_T),
    ("Screen updates", "commandStore.ts", GOOD),
)


def _group(x, y, title, color, phrases, w=3.05, h=2.55):
    box = card(w, h, fill=PANEL, stroke=color)
    box.set_stroke(color, STROKE_THIN, opacity=0.8)
    head = fit_text_in(title, w - 0.4, 0.4, 18, TEXT, SEMIBOLD, 1)
    lines = VGroup(*[fit_text_in(p, w - 0.4, 0.32, 15, TEXT, NORMAL, 1) for p in phrases])
    lines.arrange(DOWN, buff=0.14, aligned_edge=LEFT)
    g = VGroup(head, lines).arrange(DOWN, buff=0.25, aligned_edge=LEFT)
    g.move_to(box)
    return VGroup(box, g).move_to([x, y, 0])


def _tier(y, n, title, body, foot, color):
    b = badge(n, color).move_to([-6.1, y, 0])
    t = T(title, 18, TEXT, SEMIBOLD).move_to([-5.7, y, 0], aligned_edge=LEFT)
    txt = fit_text_in(body, 6.6, 0.6, 15, MUTED, NORMAL, 2)
    txt.move_to([-2.4 + txt.width / 2, y, 0])
    f = chip(foot, color, size=14).move_to([5.2, y, 0])
    return VGroup(b, t, txt, f)


def _node(x, y, title, sub, color, w=2.15, h=1.25):
    box = card(w, h, fill=PANEL, stroke=color)
    t = fit_text_in(title, w - 0.3, 0.4, 16, TEXT, SEMIBOLD, 1, ORIGIN)
    s = fit_text_in(sub, w - 0.3, 0.5, 14, color if color != MUTED else MUTED, NORMAL, 2, ORIGIN)
    g = VGroup(t, s).arrange(DOWN, buff=0.12)
    g.move_to(box)
    return VGroup(box, g).move_to([x, y, 0])


class N05VoiceControls(Deck):
    NUM = 4
    ACT = "II · How it works"
    TITLE = "The app's controls can also be run by voice"
    LIT = ("Browser", "Worker", "API")

    def build(self):
        self.begin_beat()

        # ---- step 1: what you can say -------------------------------------------------
        xs = (-4.8, -1.6, 1.6, 4.8)
        groups = [_group(x, 0.55, *g[:2], g[2]) for x, g in zip(xs, GROUPS, strict=True)]
        self.solid(*groups)
        for g in groups:
            self.play(FadeIn(g, shift=UP * 0.12), run_time=0.45)
            self.wait(0.6)
        note = T("Short exact phrases act at once; any other wording goes to Jev", 15, MUTED).move_to([0, -1.25, 0])
        self.solid(note)
        self.play(FadeIn(note), run_time=0.3)
        self.wait(2.5)
        self.hold(
            notes="This was the MVP I set myself: voice commands and memory control. The command families in "
            "ui_routing.py: theme, captions, speed and voice; help, memories, history and Wordle; end the call, "
            "mute and new chat; memory mode and undo; plus forget, restore and tones. Short exact phrases act "
            "without any model call; anything worded differently goes to Jev."
        )

        # ---- step 2: risk decides how sure Sarjy must be --------------------------------
        self.play(FadeOut(VGroup(*groups, note)), run_time=0.4)
        kick = T("How sure Sarjy must be depends on what a mistake would cost:", 16, MUTED, MEDIUM)
        kick.move_to([-6.4, 2.2, 0], aligned_edge=LEFT)
        rows = [_tier(1.25 - i * 1.15, i + 1, *t) for i, t in enumerate(TIERS)]
        self.solid(kick, *rows)
        self.play(FadeIn(kick), run_time=0.3)
        for r in rows:
            self.play(FadeIn(r, shift=RIGHT * 0.1), run_time=0.5)
            self.wait(1.2)
        self.hold(
            notes="I graded commands by the cost of a mistake. Opening a panel changes nothing, so the family answer "
            "alone decides. A setting needs the family and the detail to agree. Ending the call, a new chat or mute "
            "would interrupt you, so when Jev rather than the exact table heard them, Sarjy asks first. And there is "
            "no voice unmute on purpose: a muted microphone is not sent, so Sarjy could never hear it."
        )

        # ---- step 3: how a command reaches the screen -----------------------------------
        self.play(FadeOut(VGroup(kick, *rows)), run_time=0.4)
        xs3 = (-5.3, -2.65, 0.0, 2.65, 5.3)
        nodes = [_node(x, 0.75, *f) for x, f in zip(xs3, FLOW, strict=True)]
        arrows = [
            Arrow(
                [xs3[i] + 1.1, 0.75, 0],
                [xs3[i + 1] - 1.1, 0.75, 0],
                buff=0,
                color=MUTED,
                stroke_width=2.5,
                max_tip_length_to_length_ratio=0.35,
            )
            for i in range(4)
        ]
        wire = chip("worker → browser: one reliable message, topic sarjy.command", ACCENT_T, size=14)
        wire.move_to([2.65, -0.55, 0])
        self.solid(*nodes, wire)
        self.layer(*arrows)
        self.play(FadeIn(nodes[0]), run_time=0.3)
        for a, n in zip(arrows, nodes[1:], strict=True):
            self.play(GrowArrow(a), FadeIn(n, shift=RIGHT * 0.1), run_time=0.45)
        self.play(FadeIn(wire), run_time=0.3)
        self.solid(self.sowhat("The model never edits the screen; it can only name an action the code allows."))
        self.wait(3.0)
        self.hold(
            notes="The path: the phrase table or Jev picks one action from a closed, typed list in contracts.py, so a "
            "model cannot invent a command. The API saves the change first; only then does the worker publish one "
            "result to the browser, and the browser's command store updates the screen. The settings panel uses the "
            "same store (VoiceSettings.svelte), so a tap and a voice command cannot disagree."
        )
