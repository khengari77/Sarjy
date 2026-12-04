"""The worker offers start_lesson only when the API's bootstrap turned lessons on, and hands the API's body back."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from lessons import LESSON_FAILED
from main import SarjyAgent

PIPELINE = {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128}
STARTED = {"status": "started", "topic": "espresso", "note": "Ask what they know."}


def _names(agent):
    return {tool.info.name for tool in agent._offered_tools(list(agent.tools))}


def test_start_lesson_is_offered_only_when_switched_on():
    async def run():
        async with httpx.AsyncClient(base_url="http://test") as client:
            off = SarjyAgent(client, PIPELINE, "Rules")
            on = SarjyAgent(client, PIPELINE, "Rules", lessons=True)
            return _names(off), _names(on)

    off, on = asyncio.run(run())
    assert "start_lesson" not in off
    assert on == off | {"start_lesson"}


def test_wordle_mode_never_offers_start_lesson():
    async def run():
        async with httpx.AsyncClient(base_url="http://test") as client:
            return _names(SarjyAgent(client, PIPELINE, "Rules", lessons=True, wordle_active=lambda: True))

    assert "start_lesson" not in asyncio.run(run())


@pytest.mark.parametrize(
    "status,body,expected,data_turn",
    [
        (200, STARTED, STARTED, True),
        (200, {"error": "TOPIC_REQUIRED"}, {"error": "TOPIC_REQUIRED"}, False),
        (503, {"detail": "down"}, LESSON_FAILED, False),
    ],
)
def test_the_tool_posts_the_topic_and_marks_only_a_started_lesson_as_data(status, body, expected, data_turn):
    sent = []

    def backend(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(status, json=body)

    async def run():
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, PIPELINE, "Rules", lessons=True)
            agent.current_turn = "turn-1"
            ctx = SimpleNamespace(function_call=SimpleNamespace(call_id="call-1"))
            return agent, await agent.start_lesson._func(agent, ctx, topic="espresso")

    agent, answer = asyncio.run(run())
    assert answer == expected
    assert ("turn-1" in agent.data_tool_turns) is data_turn
    assert sent == [
        (
            "/internal/agent/tool/start_lesson",
            {"topic": "espresso", "goal": None, "turn_id": "turn-1", "request_id": "turn-1:call-1"},
        )
    ]
