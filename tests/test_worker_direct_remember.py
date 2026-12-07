"""An exact "remember that X" goes straight to the memory tool, with no model call deciding the obvious (#264).

Only with background saves on, only for a recognised kind of fact, and only once the turn is adopted. The server still
runs every check; whatever it does not clear goes back to the ordinary model path.
"""

import asyncio

import httpx
from main import memory_change_command
from test_worker_memory_background_save import SAVING, SPOKEN, SavingHarness, propose_bodies
from test_worker_memory_changes import CHANGE

COMMAND = {
    "request_id": "cmd-1",
    "kind": "executed",
    "action": "SetTheme",
    "settings": None,
    "navigation": None,
    "theme": "dark",
    "changed": True,
    "spoken": "Dark mode on.",
    "detail": None,
}


class CommandHarness(SavingHarness):
    def __init__(self, monkeypatch, *, command=None, **kwargs):
        super().__init__(monkeypatch, **kwargs)
        self.command = command

    def backend(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/internal/agent/command"):
            self.paths.append(request.url.path)
            return httpx.Response(200, json={"command": self.command})
        return super().backend(request)


def run_turn(monkeypatch, text, *, background=True, command=None, propose=SAVING):
    spoken: list[list[str]] = []

    async def steps(h, agent):
        agent.background_save = background
        h.tool_bodies["memory-propose"] = propose
        _, chunks = await h.say(agent, text)
        spoken.append(chunks)

    harness = CommandHarness(monkeypatch, command=command)
    asyncio.run(harness.run(steps))
    return harness, spoken[0]


def test_an_exact_remember_is_saved_with_the_fixed_line_and_no_model_call(monkeypatch):
    harness, chunks = run_turn(monkeypatch, "Remember that I prefer tea.")
    assert chunks == [SPOKEN]
    assert harness.provider.calls == 0
    body = propose_bodies(harness)[0]
    assert body["fact"] == "I prefer tea" and body["background_save"] is True
    assert "/internal/agent/command" in harness.paths  # a command could still have won
    assert ("/internal/agent/memory/save", {"token": "signed-token"}) in harness.requests
    assert harness.published == [memory_change_command(CHANGE)]


def test_a_command_still_wins_and_nothing_is_committed(monkeypatch):
    harness, chunks = run_turn(monkeypatch, "Remember that I prefer dark mode.", command=COMMAND)
    assert chunks == ["Dark mode on."]
    assert harness.provider.calls == 0
    assert not [path for path, _ in harness.requests if path.endswith("/memory/save")]


def test_free_form_requests_and_plain_statements_stay_with_the_model(monkeypatch):
    for text in ("Remember to call mom.", "I prefer tea.", "Remember this.", "Can you remember what I said?"):
        harness, _ = run_turn(monkeypatch, text)
        assert propose_bodies(harness) == [], text
        assert harness.provider.calls == 1, text


def test_without_background_saves_the_model_decides(monkeypatch):
    harness, _ = run_turn(monkeypatch, "Remember that I prefer tea.", background=False)
    assert propose_bodies(harness) == []
    assert harness.provider.calls == 1


def test_an_already_saved_fact_speaks_the_server_line_without_a_model_call(monkeypatch):
    already = {
        "status": "rejected",
        "error": "MEMORY_ALREADY_SAVED",
        "message": "That is already saved.",
        "spoken": "That's already saved.",
    }
    harness, chunks = run_turn(monkeypatch, "Remember that I prefer tea.", propose=already)
    assert chunks == ["That's already saved."]
    assert harness.provider.calls == 0


def test_anything_the_server_does_not_clear_goes_back_to_the_model(monkeypatch):
    off = {"status": "rejected", "error": "MEMORY_OFF", "message": "Memory is turned off."}
    harness, chunks = run_turn(monkeypatch, "Remember that I prefer tea.", propose=off)
    assert harness.provider.calls == 1
    assert chunks == ["model prose"]


def test_a_fact_that_needs_consent_asks_the_question(monkeypatch):
    question = "Should I remember this: I prefer tea?"
    proposed = {
        "status": "proposed",
        "proposal": {
            "token": "proposal-token",
            "text": "I prefer tea",
            "confirmation_id": "c1",
            "confirmation_revision": 1,
            "question": question,
        },
        "message": "Not saved yet.",
    }
    harness, chunks = run_turn(monkeypatch, "Remember that I prefer tea.", propose=proposed)
    assert chunks == [question]
    assert harness.provider.calls == 0
