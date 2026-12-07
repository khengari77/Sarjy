"""Scene 5 (v3): five design decisions, what each bought and what it cost. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

ROW_H, Y_TOP = 0.86, 1.85
X_BADGE, X_DEC, X_GAIN, X_COST = -6.25, -5.85, -2.45, 2.1
DEC_W, GAIN_W, COST_W = 3.2, 4.3, W / 2 - SAFE - 2.1

ROWS = (
    {
        "title": "One app",
        "gain": "Web, API and worker endpoint in one container: no network hop between them.",
        "cost": "One point of failure: if the container or the database stops, everything stops.",
        "notes": "The web server reaches the API inside the container, so the network hop that failed is gone, and the API is no longer exposed. The cost: one container and one database can take everything down. For a one-person demo on free hosting, I chose simplicity over redundancy.",
    },
    {
        "title": "DeepSeek only",
        "gain": "Fits the budget; one provider to tune, cache and cap.",
        "cost": "No fallback, and its speed changes from hour to hour.",
        "notes": "The budget allows one provider, so I tuned DeepSeek instead of benchmarking others. Its first-chunk time swings about 150 ms between hours, with no fallback.",
    },
    {
        "title": "English only",
        "gain": "Turn detection and voices tuned for one language.",
        "cost": "No other languages; Arabic speech stays off.",
        "notes": "The app is English only, so turn detection and the voice are tuned for one language; the Aura-2 voice has no Arabic.",
    },
    {
        "title": "Speculation, not a data copy",
        "gain": "The model starts early, and the API stays the one source of truth.",
        "cost": "A wrong guess wastes a model call; a request-hash check discards it.",
        "notes": "The worker predicts the context and starts the model at once (services/voice-agent/speculation.py); the reply is used only if the API's request hash matches. On 7 Dec the guess was exact on 55 of 55 turns.",
    },
    {
        "title": "Memory in the background",
        "gain": "Replies never wait for a save; a toast shows what was kept, with Undo.",
        "cost": "A save can land after the reply, so the next turn may not see it yet.",
        "notes": "An inline save took 3.7 to 10.5 s. Now Sarjy answers first and saves after, so a fact may not be saved before the very next turn.",
    },
)


def _row(i, r, y):
    b = badge(i + 1, ACCENT_T).move_to([X_BADGE, y, 0])
    title = fit_text_in(r["title"], DEC_W, 0.6, 18, TEXT, SEMIBOLD, 2)
    title.move_to([X_DEC + title.width / 2, y, 0])
    gain = fit_text_in(r["gain"], GAIN_W, 0.62, 15, TEXT, NORMAL, 2)
    gain.move_to([X_GAIN + gain.width / 2, y, 0])
    cost = fit_text_in(r["cost"], COST_W, 0.62, 15, MUTED, NORMAL, 2)
    cost.move_to([X_COST + cost.width / 2, y, 0])
    rule = Line(
        [X_BADGE - 0.25, y - ROW_H / 2, 0],
        [W / 2 - SAFE, y - ROW_H / 2, 0],
        stroke_color=LINE,
        stroke_width=1,
        stroke_opacity=0.6,
    )
    return VGroup(b, title, gain), cost, rule


class S14Ledger(Deck):
    NUM = 6
    ACT = "II · How it works"
    TITLE = "Five decisions, and what each one cost"
    LIT = ()

    def build(self):
        self.begin_beat()
        heads = VGroup(
            T("decision", 14, MUTED).move_to([X_DEC, Y_TOP + 0.6, 0], aligned_edge=LEFT),
            T("what it bought", 14, GOOD).move_to([X_GAIN, Y_TOP + 0.6, 0], aligned_edge=LEFT),
            T("what it cost", 14, ERROR).move_to([X_COST, Y_TOP + 0.6, 0], aligned_edge=LEFT),
        )
        self.solid(heads)
        self.play(FadeIn(heads), run_time=0.4)
        for i, r in enumerate(ROWS):
            left, cost, rule = _row(i, r, Y_TOP - i * ROW_H)
            self.solid(left, cost)
            self.play(FadeIn(left, shift=RIGHT * 0.1), Create(rule), run_time=0.5)
            self.wait(1.0)
            self.play(FadeIn(cost, shift=LEFT * 0.1), run_time=0.4)
            self.wait(1.5)
            self.hold(notes=r["notes"])

        self.solid(self.sowhat("Every decision had a price, and each price is written down."))
        self.wait(3.0)
        self.hold(notes="None of these were free; I chose each one on purpose.")
