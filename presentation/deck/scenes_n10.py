"""Scene 8 (v3): the live-site failures since 19 Nov, by root cause. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

ROW_H, Y_TOP = 1.05, 1.75
X_BADGE, X_BEFORE, X_AFTER, X_SRC = -6.25, -5.85, -0.9, 3.95
BEFORE_W, AFTER_W = 4.0, 4.6

ROWS = (
    {
        "title": "Getting in",
        "before": "One shared invitation link; a stale connection showed 'not available'. It failed in the demo.",
        "after": "Real accounts, email or Google. A stale session check is retried once before any error is shown.",
        "src": "services/account_auth.py",
        "notes": "Root cause on 19 Nov: everyone shared one invitation link, and a stale connection made the session "
        "check fail outright. Now each person has an account, email or Google, and the browser retries the "
        "session check once before it shows an error.",
    },
    {
        "title": "502 errors",
        "before": "The web server called the API across the public network: one more hop that could fail alone.",
        "after": "Web server and API in one container; the API listens only on 127.0.0.1. One exits, both restart.",
        "src": "infra/web-api-entrypoint.sh",
        "notes": "The 502s were the web server reaching the API through the host's public proxy. Rather than retry "
        "around it, I removed the hop: the API runs beside the web server and listens only on 127.0.0.1, and if "
        "either process exits both restart, so they are never half up.",
    },
    {
        "title": "A far database",
        "before": "Database in another country: 30 to 100 ms for every statement, many per request.",
        "after": "Same region as the app, and fewer statements per turn; web API calls about 840 → 240 ms on average.",
        "src": "routes/worker.py",
        "notes": "Every statement paid a cross-border round trip, so the fix was two-sided: move the database next to "
        "the app, and make fewer trips; a turn start went from 12 statements to 3. Mean web API time went from "
        "841 to 244 ms.",
    },
)

LIMIT = "Trade-off kept on purpose: one app and one database server are single points of failure."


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
    NUM = 8
    ACT = "III · What you asked"
    TITLE = "Each live-site failure had a root cause, and each fix removes it"
    LIT = ("Browser", "API", "Database")

    def build(self):
        self.begin_beat()
        heads = VGroup(
            T("before", 14, ERROR).move_to([X_BEFORE, Y_TOP + 0.65, 0], aligned_edge=LEFT),
            T("now", 14, GOOD).move_to([X_AFTER, Y_TOP + 0.65, 0], aligned_edge=LEFT),
            T("code", 14, MUTED).move_to([X_SRC, Y_TOP + 0.65, 0], aligned_edge=LEFT),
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
        self.solid(self.sowhat("Remove the cause, not the symptom: no retries around a hop that need not exist."))
        self.wait(3.0)
        self.hold(
            notes="It can still fail: one app and one database server. For a one-person demo I chose fewer moving "
            "parts over redundancy; a standby database would be the next step if it grew."
        )
