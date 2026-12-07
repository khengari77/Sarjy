"""Scene 7 (v3): what changed on the live deployment since 19 Nov. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

ROW_H, Y_TOP = 1.05, 1.75
X_BADGE, X_BEFORE, X_AFTER, X_SRC = -6.25, -5.85, -0.9, 4.75
BEFORE_W, AFTER_W = 4.0, 5.35

ROWS = (
    {
        "title": "Getting in",
        "before": "One shared invitation link. On 19 Nov sign-in failed during the demo.",
        "after": "Real accounts with email or Google sign-in; the session check retries once on a stale connection.",
        "src": "#211, #220, #332",
        "notes": "Getting in: the demo depended on one shared link, and on 19 Nov it failed in front of you. Now there "
        "are real accounts, email or Google, and the browser retries the session check once so a stale connection "
        "no longer shows 'not available'.",
    },
    {
        "title": "502 errors",
        "before": "The web server called the API through the public front door. That hop failed on 28 Nov and 2 Dec.",
        "after": "One app: web server and a private API in the same container. No public hop between them.",
        "src": "#338, #421, #432",
        "notes": "The 502s came from a hairpin: the web server reached the API through the host's public front door. "
        "Since 2 Dec it is one app, with the API listening on 127.0.0.1 inside the same container. The voice worker "
        "reaches it through the same app.",
    },
    {
        "title": "A far database",
        "before": "App in the Netherlands, database in London: 30 to 100 ms for every statement.",
        "after": "Database in the same region as the app; web API calls fell from about 840 to 240 ms on average.",
        "src": "database move, 2 Dec",
        "notes": "The database moved from London to the same region as the app on 2 Dec. Before the switch a script "
        "compared all 27 tables row by row: all equal. Web API calls went from 841 ms to 244 ms mean.",
    },
)

LIMIT = (
    "Not solved: one app and one database server are single points of failure. On 4 Dec the database disk filled; "
    "it was restored from the 03:00 backup in about 50 minutes, with no data lost."
)


def _row(i, r, y):
    b = badge(i + 1, ACCENT_T).move_to([X_BADGE, y + 0.2, 0])
    title = T(r["title"], 18, TEXT, SEMIBOLD).move_to([X_BEFORE, y + 0.2, 0], aligned_edge=LEFT)
    before = fit_text_in(r["before"], BEFORE_W, 0.5, 14, MUTED, NORMAL, 2)
    before.next_to(title, DOWN, buff=0.1, aligned_edge=LEFT)
    after = fit_text_in(r["after"], AFTER_W, 0.62, 16, TEXT, NORMAL, 2)
    after.move_to([X_AFTER + after.width / 2, y, 0])
    src = T(r["src"], 14, ACCENT_T).move_to([X_SRC, y, 0], aligned_edge=LEFT)
    fit(src, w=W / 2 - SAFE - X_SRC)
    arrow = Arrow(
        [X_AFTER - 0.55, y, 0],
        [X_AFTER - 0.12, y, 0],
        buff=0,
        color=GOOD,
        stroke_width=3,
        max_tip_length_to_length_ratio=0.4,
    )
    rule = Line(
        [X_BADGE - 0.25, y - ROW_H / 2, 0],
        [W / 2 - SAFE, y - ROW_H / 2, 0],
        stroke_color=LINE,
        stroke_width=1,
        stroke_opacity=0.6,
    )
    return VGroup(b, title, before, arrow, after, src), rule


class N10FixedAccess(Deck):
    NUM = 7
    ACT = "III · What you asked"
    TITLE = "The live site now has one app, real accounts and a nearby database"
    LIT = ("Browser", "API", "Database")

    def build(self):
        self.begin_beat()
        heads = VGroup(
            T("before", 14, ERROR).move_to([X_BEFORE, Y_TOP + 0.65, 0], aligned_edge=LEFT),
            T("now", 14, GOOD).move_to([X_AFTER, Y_TOP + 0.65, 0], aligned_edge=LEFT),
            T("source", 14, MUTED).move_to([X_SRC, Y_TOP + 0.65, 0], aligned_edge=LEFT),
        )
        self.solid(heads)
        self.play(FadeIn(heads), run_time=0.4)
        for i, r in enumerate(ROWS):
            row, rule = _row(i, r, Y_TOP - i * ROW_H)
            self.solid(row)
            self.play(FadeIn(row[:3], shift=RIGHT * 0.1), run_time=0.5)
            self.wait(1.2)
            self.play(GrowArrow(row[3]), FadeIn(row[4:], shift=LEFT * 0.1), Create(rule), run_time=0.6)
            self.wait(1.8)
            self.hold(notes=r["notes"])

        limit = fit_text_in(LIMIT, W - 2.2, 0.6, 14, MUTED, NORMAL, 2, ORIGIN)
        limit.move_to([0, Y_TOP - 3 * ROW_H - 0.05, 0])
        self.solid(limit)
        self.play(FadeIn(limit), run_time=0.5)
        self.solid(self.sowhat("Sign in and try it today: it no longer depends on one link."))
        self.wait(3.0)
        self.hold(
            notes="I will not claim it cannot fail. One app is simpler and removed the 502s, but it is one point of "
            "failure, and so is the database server: on 4 Dec its disk filled. The backup restore took about 50 "
            "minutes and lost nothing; the cause is still open with the host."
        )
