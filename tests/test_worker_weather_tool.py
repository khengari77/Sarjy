"""The worker's weather tool hands the API's body to the model as is; only a real result is a data-tool turn."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from main import SarjyAgent

REFUSAL = {"error": "LOCATION_EXCLUDED", "message": "Ask the user which city they want the weather for."}
RESULT = {"city": "Riyadh", "country": "Saudi Arabia", "current": {"temperature_2m": 30}}


def _call(body):
    sent = []

    def backend(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=body)

    async def run():
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128}, "Rules")
            agent.current_turn = "turn-1"
            ctx = SimpleNamespace(function_call=SimpleNamespace(call_id="call-1"))
            answer = await agent.get_current_weather._func(agent, ctx, city="Riyadh", country="SA")
            return agent, answer

    agent, answer = asyncio.run(run())
    return agent, answer, sent


@pytest.mark.parametrize("body,data_turn", [(REFUSAL, False), (RESULT, True)])
def test_weather_tool_returns_the_body_and_marks_only_a_result_as_data(body, data_turn):
    agent, answer, sent = _call(body)
    assert answer == body
    assert ("turn-1" in agent.data_tool_turns) is data_turn
    assert sent == [{"city": "Riyadh", "country": "SA", "turn_id": "turn-1", "request_id": "turn-1:call-1"}]


def test_weather_tool_description_asks_for_the_country_and_to_follow_error_messages():
    description = SarjyAgent.get_current_weather.__doc__ or ""
    assert "country" in description and '"SA"' in description
    assert "follow its message" in description
