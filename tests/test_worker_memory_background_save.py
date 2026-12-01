"""The worker side of background memory saves (#264): fixed line now, commit after the reply, then show or report.

The propose tool answers ``saving`` only when the worker asks for it (``MEMORY_BACKGROUND_SAVE``). The turn then
speaks the server's fixed line with no second model call, the commit goes to ``memory/save`` in the background, and
whatever reads memory next (the next turn, a memory tool, the observer) waits for it.
"""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from config import background_memory_save
from livekit.agents import llm
from main import SarjyAgent, memory_change_command
from test_worker_memory_changes import CHANGE
from test_worker_memory_tools import Harness

SPOKEN = "Got it, saving that now."
SAVING = {"status": "saving", "token": "signed-token", "spoken": SPOKEN, "message": "Saving now."}


class SavingHarness(Harness):
    """The tool harness with a ``memory/save`` route that answers ``save_body`` after ``delay`` seconds."""

    def __init__(self, monkeypatch, *, save_responses=None, delay=0.0, **kwargs):
        super().__init__(monkeypatch, tool_bodies={"memory-propose": SAVING}, **kwargs)
        self.save_responses = list(save_responses or [(200, {"status": "saved", "change": CHANGE})])
        self.delay = delay
        self.events: list[tuple[str, str]] = []
        self.requests: list[tuple[str, dict]] = []
        self.published: list[dict] = []
        self.notified: list[str] = []

    async def handle_async(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((path, json.loads(request.content) if request.content else {}))
        self.events.append(("start", path))
        if path.endswith("/memory/save"):
            await asyncio.sleep(self.delay)
            status, body = self.save_responses.pop(0) if len(self.save_responses) > 1 else self.save_responses[0]
            self.events.append(("end", path))
            return httpx.Response(status, json=body)
        response = self.backend(request)
        self.events.append(("end", path))
        return response

    async def run(self, steps):
        transport = Transport(self)
        async with httpx.AsyncClient(base_url="http://test", transport=transport) as client:

            async def publish(command):
                self.published.append(command)

            async def notify(code):
                self.notified.append(code)

            agent = SarjyAgent(
                client,
                {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
                "Rules",
                publish=publish,
                notify=notify,
                background_save=True,
            )
            self.agent = agent
            return await steps(self, agent)


class Transport(httpx.AsyncBaseTransport):
    def __init__(self, harness: SavingHarness):
        self.harness = harness

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        return await self.harness.handle_async(request)


def drive(monkeypatch, steps, **kwargs) -> SavingHarness:
    harness = SavingHarness(monkeypatch, **kwargs)
    asyncio.run(harness.run(steps))
    return harness


def propose_bodies(harness):
    return [body for path, body in harness.requests if path.endswith("/tool/memory-propose")]


def test_the_switch_is_off_unless_set():
    assert background_memory_save({}) is False
    assert background_memory_save({"MEMORY_BACKGROUND_SAVE": "true"}) is True
    assert background_memory_save({"MEMORY_BACKGROUND_SAVE": "1"}) is True
    assert background_memory_save({"MEMORY_BACKGROUND_SAVE": "yes"}) is False


def test_saving_speaks_the_fixed_line_without_a_model_call_then_commits_and_shows_it(monkeypatch):
    async def steps(h, agent):
        result, chunks = await h.say(agent, "Remember that I prefer tea", "propose_memory", fact="I prefer tea")
        assert result == "Saving now."
        assert chunks == [SPOKEN]
        assert h.provider.calls == 0

    harness = drive(monkeypatch, steps)
    assert propose_bodies(harness)[0]["background_save"] is True
    assert ("/internal/agent/memory/save", {"token": "signed-token"}) in harness.requests
    assert harness.published == [memory_change_command(CHANGE)]
    assert harness.notified == []


def test_without_the_switch_the_tool_is_not_asked_for_a_background_save(monkeypatch):
    async def steps(h, agent):
        agent.background_save = False
        await h.say(agent, "Remember that I prefer tea", "propose_memory", fact="I prefer tea")

    harness = drive(monkeypatch, steps)
    assert "background_save" not in propose_bodies(harness)[0]


@pytest.mark.parametrize(
    ("responses", "attempts", "notified"),
    [
        ([(500, {"detail": "boom"}), (200, {"status": "saved", "change": CHANGE})], 2, []),
        ([(500, {"detail": "boom"}), (500, {"detail": "boom"})], 2, ["MEMORY_SAVE_FAILED"]),
        ([(404, {"detail": "gone"})], 1, ["MEMORY_SAVE_FAILED"]),
        ([(200, {"status": "rejected", "error": "MEMORY_NEEDS_CONSENT"})], 1, ["MEMORY_SAVE_FAILED"]),
        ([(200, {"status": "rejected", "error": "MEMORY_OFF"})], 1, ["MEMORY_SAVE_FAILED"]),
        ([(200, {"status": "rejected", "error": "MEMORY_ALREADY_SAVED"})], 1, []),
    ],
)
def test_a_commit_that_does_not_save_is_reported_never_shown(monkeypatch, responses, attempts, notified):
    async def steps(h, agent):
        await h.say(agent, "Remember that I prefer tea", "propose_memory", fact="I prefer tea")

    harness = drive(monkeypatch, steps, save_responses=responses)
    saves = [path for path, _ in harness.requests if path.endswith("/memory/save")]
    assert len(saves) == attempts
    assert harness.notified == notified
    saved = responses[-1][1].get("status") == "saved"
    assert harness.published == ([memory_change_command(CHANGE)] if saved else [])


def test_the_next_turn_and_the_next_memory_tool_wait_for_the_commit(monkeypatch):
    async def steps(h, agent):
        h.tool_bodies["memory-recall"] = {"facts": []}
        await h.say(agent, "Remember that I prefer tea", "propose_memory", fact="I prefer tea")
        # say() gathered pending work; start a new save that is still committing when the next turn begins.
        agent._start_memory_save("second-token")
        await h.say(agent, "What do you remember about my drink?", "recall", query="drink")

    harness = drive(monkeypatch, steps, delay=0.05)
    events = harness.events
    second_save_end = max(i for i, event in enumerate(events) if event == ("end", "/internal/agent/memory/save"))
    second_turn_start = [i for i, event in enumerate(events) if event == ("start", "/internal/agent/turn/start")][1]
    recall_start = events.index(("start", "/internal/agent/tool/memory-recall"))
    assert second_save_end < second_turn_start < recall_start


def test_the_observer_waits_for_the_turns_own_save(monkeypatch):
    order: list[str] = []

    async def steps(h, agent):
        async def fake_observe(turn_id):
            order.append("observe")

        original = agent._finish_memory_save

        async def finish(token):
            await original(token)
            order.append("saved")

        agent._observe_memory = fake_observe
        agent._finish_memory_save = finish

        async def finalize(turn_id, text, status):
            return True

        async def playout(handle):
            return SPOKEN, "completed"

        agent._finalize_turn = finalize
        monkeypatch.setattr("main._playout_result", playout)
        await h.say(agent, "Remember that I prefer tea", "propose_memory", fact="I prefer tea")

    drive(monkeypatch, steps, delay=0.05)
    assert order == ["saved", "observe"]


def test_a_second_memory_tool_in_the_same_turn_waits_for_the_first_save(monkeypatch):
    # Two facts in one utterance: the second proposal would retire the first before its commit if it did not wait.
    async def steps(h, agent):
        message = llm.ChatMessage(id="m1", role="user", content=["My name is Sam and I prefer tea"])
        ctx = llm.ChatContext()
        ctx.items.append(message)
        await agent.on_user_turn_completed(ctx, message)
        first = SimpleNamespace(function_call=SimpleNamespace(call_id="call-a"))
        second = SimpleNamespace(function_call=SimpleNamespace(call_id="call-b"))
        await agent.propose_memory._func(agent, first, fact="My name is Sam")
        await agent.propose_memory._func(agent, second, fact="I prefer tea")
        await asyncio.gather(*agent.pending)

    harness = drive(monkeypatch, steps, delay=0.05)
    events = harness.events
    first_save_end = events.index(("end", "/internal/agent/memory/save"))
    propose_starts = [i for i, event in enumerate(events) if event == ("start", "/internal/agent/tool/memory-propose")]
    assert first_save_end < propose_starts[1]


def test_a_slow_save_holds_the_next_turn_only_up_to_the_settle_limit_and_still_lands(monkeypatch):
    monkeypatch.setattr("main.MEMORY_SETTLE_SECONDS", 0.05)

    async def steps(h, agent):
        h.tool_bodies["memory-recall"] = {"facts": []}
        await h.say(agent, "Remember that I prefer tea", "propose_memory", fact="I prefer tea")
        agent._start_memory_save("slow-token")
        await h.say(agent, "What do you remember about my drink?", "recall", query="drink")

    harness = drive(monkeypatch, steps, delay=0.3)
    events = harness.events
    saves_started = [i for i, event in enumerate(events) if event == ("start", "/internal/agent/memory/save")]
    second_turn_start = [i for i, event in enumerate(events) if event == ("start", "/internal/agent/turn/start")][1]
    slow_save_end = max(i for i, event in enumerate(events) if event == ("end", "/internal/agent/memory/save"))
    # The next turn did not wait for the slow save, and the save still finished and was shown.
    assert saves_started[-1] < second_turn_start < slow_save_end
    assert harness.published == [memory_change_command(CHANGE)] * 2


def test_a_consent_question_due_in_the_same_turn_is_spoken_instead_of_the_saving_line(monkeypatch):
    question = "Should I remember this: my sister hates captions?"
    proposal = {
        "token": "proposal-token",
        "text": "My sister hates captions",
        "confirmation_id": "c1",
        "confirmation_revision": 1,
        "question": question,
    }

    async def steps(h, agent):
        message = llm.ChatMessage(id="m1", role="user", content=["I prefer tea and my sister hates captions"])
        ctx = llm.ChatContext()
        ctx.items.append(message)
        await agent.on_user_turn_completed(ctx, message)
        h.tool_bodies["memory-propose"] = {"status": "proposed", "proposal": proposal, "message": "Not saved yet."}
        await agent.propose_memory._func(agent, SimpleNamespace(function_call=SimpleNamespace(call_id="a")), fact="x")
        h.tool_bodies["memory-propose"] = SAVING
        await agent.propose_memory._func(agent, SimpleNamespace(function_call=SimpleNamespace(call_id="b")), fact="y")
        h.handle = None
        chunks = [chunk.delta.content async for chunk in agent.llm_node(ctx, [], None) if chunk.delta]
        assert chunks == [question]
        await asyncio.gather(*agent.pending)

    harness = drive(monkeypatch, steps)
    assert harness.published == [memory_change_command(CHANGE)]
