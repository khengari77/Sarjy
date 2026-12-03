"""EARLY_MEMORY_TOOL (#264): while the end of turn is decided, peek at Jev's memory choice and hold the forced call.

The peek applies nothing; the held forced call yields nothing until the turn is adopted, and is used only when
``/command`` then forces that same tool. Everything else falls back to today's path.
"""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from livekit.agents import llm
from main import SarjyAgent
from test_worker_commands import _snapshot

FORGET = {"choice": "forget", "probability": 0.95}
FORCED_FORGET = {"type": "function", "function": {"name": "propose_forget"}}


class Backend:
    def __init__(self, *, peek=FORGET, command_op=FORGET, command=None):
        self.peek, self.command_op, self.command = peek, command_op, command
        self.paths: list[str] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.paths.append(path)
        if path.endswith("/turn/start"):
            return httpx.Response(200, json=_snapshot())
        if path.endswith("/command/peek"):
            return httpx.Response(200, json={"memory_op": self.peek})
        if path.endswith("/command"):
            return httpx.Response(200, json={"command": self.command, "memory_op": self.command_op})
        if path.endswith("/reserve"):
            return httpx.Response(200, json={})
        raise AssertionError(path)


def run(monkeypatch, backend, *, enabled=True, adopt=True):
    """Serve one early turn: the peek runs while the gate is undecided, then the gate decides."""
    monkeypatch.setattr(SarjyAgent, "session", property(lambda _: SimpleNamespace(current_speech=None, llm=None)))
    monkeypatch.setattr(
        "main.livekit_chunk", lambda event: llm.ChatChunk(id="r", delta=llm.ChoiceDelta(content=event.text))
    )
    choices: list[object] = []
    closed: list[object] = []
    heard: list[str] = []

    async def attempt(provider, kind, request, tools, tool_choice):
        choices.append(tool_choice)
        try:
            yield SimpleNamespace(kind="text", text="forced" if tool_choice else "plain")
        finally:
            closed.append(tool_choice)

    async def main():
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(
                client,
                {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
                "Rules",
                early_memory_tool=enabled,
                # No spoken filler: on a loaded machine (parallel tests) the turn can pass its 1.6 s and add one.
                reassurance_seconds=0,
            )
            agent._stream_attempt = attempt
            context = llm.ChatContext()
            context.add_message(role="user", content="Forget what I told you about tea.", id="m")
            user = context.items[-1]
            gate = SimpleNamespace(decided=asyncio.get_running_loop().create_future())
            tools = [agent.propose_memory, agent.propose_forget, agent.recall]
            serving = asyncio.create_task(_collect(agent._serve(user, context, tools, None, gate=gate), heard))
            for _ in range(50):  # let the turn compile, the early reply start and the peek answer
                await asyncio.sleep(0.01)
            snapshot_before_gate = list(choices)
            gate.decided.set_result(adopt)
            await serving
            assert agent.forced_early == {}
            return snapshot_before_gate

    before = asyncio.run(main())
    return before, choices, closed, heard


async def _collect(stream, heard):
    async for chunk in stream:
        if chunk.delta and chunk.delta.content:
            heard.append(chunk.delta.content)


def test_the_forced_call_starts_before_adoption_and_is_used_when_command_agrees(monkeypatch):
    backend = Backend()
    before, choices, closed, heard = run(monkeypatch, backend)
    assert FORCED_FORGET in before  # started during the end-of-turn wait
    assert choices.count(FORCED_FORGET) == 1  # and not asked for a second time after adoption
    assert heard == ["forced"]
    assert backend.paths.index("/internal/agent/command/peek") < backend.paths.index("/internal/agent/command")
    assert sorted(map(str, closed)) == sorted(map(str, choices))  # every held stream was closed


def test_when_command_disagrees_the_held_call_is_dropped(monkeypatch):
    backend = Backend(command_op={"choice": "none", "probability": 0.99})
    _, choices, closed, heard = run(monkeypatch, backend)
    assert heard == ["plain"]  # the unforced early reply, as before
    assert choices.count(FORCED_FORGET) == 1 and len(closed) == len(choices)


def test_a_command_still_wins(monkeypatch):
    command = {
        "request_id": "c",
        "kind": "executed",
        "action": "SetTheme",
        "settings": None,
        "navigation": None,
        "theme": "dark",
        "changed": True,
        "spoken": "Dark mode on.",
        "detail": None,
    }
    backend = Backend(command=command, command_op=None)
    _, choices, closed, heard = run(monkeypatch, backend)
    assert heard == ["Dark mode on."]
    assert len(closed) == len(choices)


@pytest.mark.parametrize(
    "peek", [None, {"choice": "forget", "probability": 0.5}, {"choice": "restore", "probability": 0.99}]
)
def test_no_confident_choice_holds_nothing(monkeypatch, peek):
    backend = Backend(peek=peek)
    before, choices, _, heard = run(monkeypatch, backend)
    assert FORCED_FORGET not in before
    assert heard == ["forced"]  # /command forces it after adoption, exactly as today
    assert choices == [None, FORCED_FORGET]


def test_switch_off_never_peeks(monkeypatch):
    backend = Backend()
    _, choices, _, _ = run(monkeypatch, backend, enabled=False)
    assert "/internal/agent/command/peek" not in backend.paths
    assert choices == [None, FORCED_FORGET]


def test_an_unadopted_turn_uses_nothing_and_closes_everything(monkeypatch):
    backend = Backend()
    _, choices, closed, heard = run(monkeypatch, backend, adopt=False)
    assert heard == []
    assert "/internal/agent/command" not in backend.paths
    assert len(closed) == len(choices)
