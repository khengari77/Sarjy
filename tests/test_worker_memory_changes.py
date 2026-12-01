"""The worker publishes saved memory changes so the app shows "Remembered: ... · Undo".

Two sources: the reply's memory tool when auto mode saves at once, and the background observer the worker calls after
a completed finalize. The backend is an in-memory ``httpx.MockTransport``.
"""

import asyncio
import json

import httpx
import pytest
from main import SarjyAgent, memory_change_command
from test_worker_memory_tools import run

CHANGE = {
    "id": "change-1",
    "kind": "memory_saved",
    "label": "Remembered: I like green tea",
    "undoable": True,
    "memory_id": "memory-1",
}


def test_the_command_matches_the_web_contract():
    command = memory_change_command(CHANGE)
    assert command == {
        "request_id": "memchange:change-1",
        "kind": "executed",
        "action": "MemoryChange",
        "settings": None,
        "navigation": None,
        "theme": None,
        "changed": True,
        "spoken": "Remembered: I like green tea",
        "detail": None,
        "change": CHANGE,
    }


@pytest.mark.parametrize(
    "change",
    [
        None,
        "change-1",
        {**CHANGE, "id": ""},
        {**CHANGE, "kind": "memory_deleted"},
        {**CHANGE, "label": ""},
        {**CHANGE, "undoable": "yes"},
        {**CHANGE, "memory_id": 7},
    ],
)
def test_a_malformed_change_publishes_nothing(change):
    assert memory_change_command(change) is None


class Backend:
    def __init__(self, observe_status=200, observe_body=None):
        self.observe_status = observe_status
        self.observe_body = {"change": CHANGE} if observe_body is None else observe_body
        self.paths: list[str] = []
        self.bodies: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        self.bodies.append(json.loads(request.content) if request.content else {})
        if request.url.path.endswith("/memory/observe"):
            return httpx.Response(self.observe_status, json=self.observe_body)
        return httpx.Response(200, json={})


def observe_with(backend: Backend) -> list[dict]:
    published: list[dict] = []

    async def publish(command):
        published.append(command)

    async def go():
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules", publish=publish)
            await agent._observe_memory("turn-1")

    asyncio.run(go())
    return published


def test_the_observer_change_is_published_once():
    backend = Backend()
    published = observe_with(backend)
    assert backend.paths == ["/internal/agent/memory/observe"]
    assert backend.bodies == [{"turn_id": "turn-1"}]
    assert published == [memory_change_command(CHANGE)]


@pytest.mark.parametrize(
    ("status", "body"),
    [(200, {"change": None}), (500, {"detail": "boom"}), (404, {}), (200, {"change": {"id": "x"}})],
)
def test_no_change_or_a_failed_observer_publishes_nothing(status, body):
    assert observe_with(Backend(observe_status=status, observe_body=body)) == []


def test_only_a_completed_or_interrupted_and_persisted_reply_is_observed(monkeypatch):
    """A failed reply (also how a retired early turn is closed) is never observed; the API decides for interrupted."""
    calls: list[tuple[str, str]] = []

    async def go(status, finalized):
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(Backend())) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")

            async def fake_finalize(turn_id, text, playout_status):
                return finalized

            async def fake_metrics(*args):
                return None

            async def fake_observe(turn_id):
                calls.append((status, turn_id))

            async def fake_playout(handle):
                return "Nice.", status

            monkeypatch.setattr("main._playout_result", fake_playout)
            agent._finalize_turn = fake_finalize
            agent._send_turn_metrics = fake_metrics
            agent._observe_memory = fake_observe
            agent.prepared["u1"] = {"turn_id": "turn-1"}
            user = type("User", (), {"id": "u1"})()
            handle = type("Handle", (), {"id": f"h-{status}-{finalized}"})()
            agent._schedule_persistence(user, handle)
            await asyncio.gather(*agent.pending)

    for status, finalized in [("completed", True), ("interrupted", True), ("failed", True), ("completed", False)]:
        asyncio.run(go(status, finalized))
    assert calls == [("completed", "turn-1"), ("interrupted", "turn-1")]


def test_an_auto_save_from_the_reply_tool_is_published(monkeypatch):
    published: list[dict] = []
    body = {"memory-propose": {"status": "saved", "change_id": "change-1", "change": CHANGE, "message": "Saved."}}

    async def steps(h, agent):
        async def publish(command):
            published.append(command)

        agent.publish = publish
        result, _ = await h.say(agent, "I like green tea", "propose_memory", fact="I like green tea")
        assert result == "Saved."
        assert agent.memory_proposal is None

    run(monkeypatch, steps, tool_bodies=body)
    assert published == [memory_change_command(CHANGE)]
