"""Scene 2 (v3): one spoken turn, part by part, with the code that runs it. Merges the old S03 and S04.

Every path on screen exists on origin/main (checked 7 Dec 2026).
"""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

# (node, colour, what it does in one turn, code path)
HOPS = (
    (
        "Browser",
        HEAR,
        "Your microphone in, Sarjy's voice out; the orb and the memory window",
        "apps/web/src/lib/audio/livekitAdapter.ts",
    ),
    (
        "LiveKit",
        HEAR,
        "Carries the audio both ways in real time; the API issues the room token",
        "apps/api/app/routes/voice.py",
    ),
    (
        "Worker",
        THINK,
        "Hears the end of your turn, starts the model on a predicted context",
        "services/voice-agent/speculation.py",
    ),
    ("API", REMEMBER, "Builds the real context, confirms the guess, keeps the rules", "apps/api/app/routes/worker.py"),
    ("Database", REMEMBER, "Memories, chats and per-turn timings in Postgres, same region", "migrations/versions/"),
    (
        "Providers",
        SPEAK,
        "Deepgram: speech to text and the voice; DeepSeek: the reply",
        "services/voice-agent/provider_factory.py",
    ),
)

ROW_H, Y_TOP = 0.56, 2.0
X_DOT, X_NAME, X_ROLE, X_PATH = -6.15, -5.85, -3.95, 1.75
NAME_W, ROLE_W, PATH_W = 1.75, 5.5, 4.65


def _row(i, hop):
    name, col, role, path = hop
    y = Y_TOP - i * ROW_H
    dot = Circle(radius=0.08, fill_color=col, fill_opacity=1, stroke_width=0).move_to([X_DOT, y, 0])
    n = T(name, 18, TEXT, SEMIBOLD)
    fit(n, w=NAME_W)
    n.move_to([X_NAME + n.width / 2, y, 0])
    r = fit_text_in(role, ROLE_W, ROW_H - 0.08, 14, MUTED, NORMAL, 2)
    r.move_to([X_ROLE + r.width / 2, y, 0])
    p = T(path, 14, ACCENT_T)
    fit(p, w=PATH_W)
    p.move_to([X_PATH + p.width / 2, y, 0])
    rule = Line(
        [X_DOT - 0.2, y - ROW_H / 2, 0],
        [X_PATH + PATH_W, y - ROW_H / 2, 0],
        stroke_color=LINE,
        stroke_width=1,
        stroke_opacity=0.5,
    )
    return VGroup(dot, n, r, p), rule


class S03OneMinute(Deck):
    NUM = 2
    ACT = "II · How it works"
    TITLE = "One spoken turn passes through six parts, each with its own code"
    LIT = ("Browser", "LiveKit", "Worker", "API", "Database", "Providers")

    def build(self):
        self.begin_beat()
        heads = VGroup(
            T("part", 14, MUTED).move_to([X_NAME, Y_TOP + 0.5, 0], aligned_edge=LEFT),
            T("what it does in one turn", 14, MUTED).move_to([X_ROLE, Y_TOP + 0.5, 0], aligned_edge=LEFT),
            T("where to look in the code", 14, MUTED).move_to([X_PATH, Y_TOP + 0.5, 0], aligned_edge=LEFT),
        )
        spine = Line([X_DOT, Y_TOP, 0], [X_DOT, Y_TOP - 5 * ROW_H, 0], stroke_color=LINE, stroke_width=2).set_z_index(
            -1
        )
        self.solid(heads)
        self.layer(spine)
        self.play(FadeIn(heads), Create(spine), run_time=0.6)

        rows = [_row(i, h) for i, h in enumerate(HOPS)]
        for row, rule in rows:
            self.solid(row)
            self.play(FadeIn(row, shift=RIGHT * 0.1), Create(rule), run_time=0.45)
            self.wait(0.6)
        self.wait(2.0)
        self.hold(
            notes="One turn, top to bottom: the browser streams your voice through LiveKit to the worker. The worker "
            "decides you have finished, predicts the context and starts DeepSeek at once (speculation.py). In "
            "parallel the API builds the real context from the database (routes/worker.py) and returns its hash; "
            "the worker plays the reply only if the hashes match. Deepgram does speech to text and the voice "
            "(provider_factory.py). Memory is saved after the reply, off the wait."
        )

        # ---- how it is hosted since 2 Dec -----------------------------------------
        box = card(12.6, 0.95, fill=PANEL, stroke=ACCENT_T).move_to([0, -1.8, 0])
        box.set_stroke(ACCENT_T, 1.4, opacity=0.7)
        left = box.get_left()[0] + 0.3
        head = T("Hosting since 2 Dec", 16, ACCENT_T, SEMIBOLD)
        l1 = T(
            "One app: the web server and a private copy of the API share one container (infra/web-api-entrypoint.sh).",
            14,
            TEXT,
        )
        l2 = T("The voice worker runs on LiveKit Cloud and calls the API's /internal routes.", 14, TEXT)
        body = VGroup(l1, l2).arrange(DOWN, buff=0.06, aligned_edge=LEFT)
        fit(body, w=12.0)
        VGroup(head, body).arrange(DOWN, buff=0.08, aligned_edge=LEFT).move_to(box)
        VGroup(head, body).shift(RIGHT * (left - head.get_left()[0]))
        self.layer(box)
        self.solid(head, body)
        self.play(FadeIn(box), FadeIn(head), FadeIn(body), run_time=0.6)
        self.wait(3.0)
        self.hold(
            notes="Before 2 Dec the web server reached the API through the platform's public front door, and that "
            "hop caused the 502 errors on 28 Nov and 2 Dec (#338). Now the web server calls a private API on "
            "127.0.0.1 inside the same container (infra/web-api.Dockerfile, infra/web-api-entrypoint.sh); if either "
            "process exits, the container restarts both. The web side calls only /v1, the worker only /internal."
        )
        self.solid(self.sowhat("Each part has one job and one place in the code to read."))
        self.wait(3.0)
        self.hold(notes="If you want to explore the code with me, these six paths are the entry points.")
