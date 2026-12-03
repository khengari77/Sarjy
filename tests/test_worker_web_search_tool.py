"""The worker offers web_search only when the API's bootstrap turned it on, and hands the API's body to the model."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from main import SarjyAgent

PIPELINE = {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128}
FOUND = {"results": [{"site": "FIFA", "title": "World Cup", "summary": "Argentina won."}]}


def _names(agent, tools=None):
    return {tool.info.name for tool in agent._offered_tools(list(agent.tools if tools is None else tools))}


def test_web_search_is_offered_only_when_switched_on():
    async def run():
        async with httpx.AsyncClient(base_url="http://test") as client:
            off = SarjyAgent(client, PIPELINE, "Rules")
            on = SarjyAgent(client, PIPELINE, "Rules", web_search=True)
            return _names(off), _names(on)

    off, on = asyncio.run(run())
    assert "web_search" not in off
    assert on == off | {"web_search"}


def test_wordle_mode_never_offers_web_search():
    async def run():
        async with httpx.AsyncClient(base_url="http://test") as client:
            agent = SarjyAgent(client, PIPELINE, "Rules", web_search=True, wordle_active=lambda: True)
            return _names(agent)

    assert "web_search" not in asyncio.run(run())


@pytest.mark.parametrize("body,data_turn", [({"error": "NO_RESULTS"}, False), (FOUND, True)])
def test_the_tool_posts_the_query_and_marks_only_a_result_as_data(body, data_turn):
    sent = []

    def backend(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json=body)

    async def run():
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, PIPELINE, "Rules", web_search=True)
            agent.current_turn = "turn-1"
            ctx = SimpleNamespace(function_call=SimpleNamespace(call_id="call-1"))
            return agent, await agent.web_search._func(agent, ctx, query="World Cup winner")

    agent, answer = asyncio.run(run())
    assert answer == body
    assert ("turn-1" in agent.data_tool_turns) is data_turn
    assert sent == [
        (
            "/internal/agent/tool/web_search",
            {"query": "World Cup winner", "turn_id": "turn-1", "request_id": "turn-1:call-1"},
        )
    ]
