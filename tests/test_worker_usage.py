"""Worker side of the usage window: token counts per model call, the spoken refusal, and the global-limits switch."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from generation import GenerationEvent
from livekit.agents import llm
from main import SarjyAgent, UsageLimitReached, _usage_refusal, model_usage, usage_limit_line
from turn_metrics import build_payload

TURN_START = "/internal/agent/turn/start"
RESERVE = "/internal/development/reserve"


@pytest.fixture(autouse=True)
def fake_session(monkeypatch):
    monkeypatch.setattr(SarjyAgent, "session", property(lambda _: SimpleNamespace(llm=None)))


class Backend:
    def __init__(self, turn_start=None):
        self.calls: list[tuple[str, dict]] = []
        self.turn_start = turn_start

    async def post(self, path, json=None, **_kwargs):
        self.calls.append((path, dict(json or {})))
        request = httpx.Request("POST", "http://api" + path)
        if path == TURN_START and self.turn_start is not None:
            return httpx.Response(self.turn_start[0], request=request, json=self.turn_start[1])
        if path == TURN_START:
            return httpx.Response(200, request=request, json={"turn_id": "turn-1", "context": {}})
        return httpx.Response(200, request=request, json={})


@pytest.mark.parametrize(
    ("seconds", "line"),
    [
        (30, "You've reached your limit for now. You can talk again in about a minute."),
        (25 * 60, "You've reached your limit for now. You can talk again in about 25 minutes."),
        (59 * 60 + 1, "You've reached your limit for now. You can talk again in about an hour."),
        (4 * 3600 + 10, "You've reached your limit for now. You can talk again in about 5 hours."),
        (None, "You've reached your limit for now. Please try again later."),
    ],
)
def test_the_refusal_says_how_long_not_what_time(seconds, line):
    assert usage_limit_line(seconds) == line


def test_only_a_usage_or_daily_budget_refusal_becomes_the_spoken_notice():
    request = httpx.Request("POST", "http://api" + TURN_START)

    def error(status, body):
        response = httpx.Response(status, request=request, json=body)
        return httpx.HTTPStatusError("x", request=request, response=response)

    refusal = _usage_refusal(error(429, {"detail": {"code": "USAGE_LIMIT_REACHED", "resets_in_seconds": 120}}))
    assert isinstance(refusal, UsageLimitReached) and "2 minutes" in refusal.line
    assert refusal.code == "USAGE_LIMIT_REACHED"
    budget = _usage_refusal(error(429, {"detail": {"code": "DAILY_BUDGET_EXHAUSTED"}}))
    assert isinstance(budget, UsageLimitReached) and budget.code == "DAILY_BUDGET_EXHAUSTED"
    assert budget.line == "The daily voice budget is used up. Please try again later."
    assert _usage_refusal(error(429, {"detail": {"code": "SOMETHING_ELSE"}})) is None
    assert _usage_refusal(error(500, {"detail": {"code": "USAGE_LIMIT_REACHED"}})) is None


@pytest.mark.parametrize(
    ("refusal", "line"),
    [
        (
            {"code": "USAGE_LIMIT_REACHED", "resets_in_seconds": 3 * 3600},
            "You've reached your limit for now. You can talk again in about 3 hours.",
        ),
        ({"code": "DAILY_BUDGET_EXHAUSTED"}, "The daily voice budget is used up. Please try again later."),
    ],
)
def test_a_refused_turn_speaks_the_notice_without_a_model_call_and_tells_the_app(refusal, line):
    notices: list[str] = []
    backend = Backend(turn_start=(429, {"detail": refusal}))

    async def notify(code):
        notices.append(code)

    async def run():
        agent = SarjyAgent(backend, {"llm": {"provider": "deepseek_direct"}}, "Rules", notify=notify)
        agent.is_command = lambda text: False

        async def no_model(*args, **kwargs):
            raise AssertionError("no model call for a refused turn")
            yield  # pragma: no cover

        agent._stream_reply = no_model
        message = llm.ChatMessage(id="m1", role="user", content=["Tell me a story"])
        chat = llm.ChatContext()
        chat.items.append(message)
        await agent.on_user_turn_completed(chat, message)
        chunks = [chunk async for chunk in agent.llm_node(chat, [], None)]
        return "".join(chunk.delta.content or "" for chunk in chunks), agent

    spoken, agent = asyncio.run(run())
    assert spoken == line
    assert notices == [refusal["code"]]
    assert "m1" not in agent.prepared and agent.usage_refusals == {}


def test_global_limits_off_send_no_reservation_request():
    backend = Backend()

    async def run():
        agent = SarjyAgent(backend, {"llm": {"provider": "deepseek_direct"}}, "Rules", global_limits=False)
        await agent._send_reservation("deepgram_tts", 160)

    asyncio.run(run())
    assert [path for path, _ in backend.calls if path == RESERVE] == []


def test_global_limits_on_still_reserve():
    backend = Backend()

    async def run():
        agent = SarjyAgent(backend, {"llm": {"provider": "deepseek_direct"}}, "Rules")
        await agent._send_reservation("deepgram_tts", 160)

    asyncio.run(run())
    assert backend.calls == [(RESERVE, {"provider": "deepgram_tts", "characters": 160})]


def test_each_completed_model_call_is_kept_for_the_turn_metrics():
    agent = SarjyAgent(Backend(), {"llm": {"provider": "deepseek_direct"}}, "Rules")
    usage = GenerationEvent(
        "usage",
        turn_id="t1",
        attempt_id="a1",
        usage=(("prompt_tokens", 2000), ("completion_tokens", 40), ("total_tokens", 2040)),
    )
    agent._record_usage("t1", usage)
    agent._record_usage("t1", usage, 1500)
    agent._record_usage("t1", GenerationEvent("usage", turn_id="t1", attempt_id="a2", usage=()))
    # The cached count comes from the stream's DeepSeek cache-hit tokens when the plugin reports none.
    assert agent.turn_usage == {
        "t1": [{"prompt": 2000, "completion": 40, "cached": 0}, {"prompt": 2000, "completion": 40, "cached": 1500}]
    }
    reported = GenerationEvent(
        "usage",
        turn_id="t1",
        attempt_id="a3",
        usage=(("prompt_tokens", 2000), ("completion_tokens", 40), ("prompt_cached_tokens", 1800)),
    )
    assert model_usage(reported, 1500)["cached"] == 1800  # the plugin's own count wins
    assert model_usage(reported, None)["cached"] == 1800
    assert model_usage(usage, 99_999)["cached"] == 2000  # never more than the prompt
    assert model_usage(SimpleNamespace(usage=(("prompt_tokens", "x"),))) is None


def test_the_metrics_payload_carries_usage_only_when_there_is_some():
    without = build_payload("t1", user_metrics=None, assistant_metrics=None, stages={})
    assert "usage_calls" not in without
    calls = [{"prompt": 2000, "completion": 40, "extra": 1}]
    with_calls = build_payload("t1", user_metrics=None, assistant_metrics=None, stages={}, usage_calls=calls)
    assert with_calls["usage_calls"] == [{"prompt": 2000, "completion": 40, "cached": 0}]
    cached = build_payload(
        "t1",
        user_metrics=None,
        assistant_metrics=None,
        stages={},
        usage_calls=[{"prompt": 2000, "completion": 40, "cached": 1500}],
    )
    assert cached["usage_calls"] == [{"prompt": 2000, "completion": 40, "cached": 1500}]


def test_the_worker_reads_the_global_limits_switch_from_its_environment(tmp_path):
    from config import global_limits_enabled, read_worker_environment

    missing = tmp_path / "missing.env"
    assert global_limits_enabled(read_worker_environment(missing, environ={})) is True
    off = read_worker_environment(missing, environ={"GLOBAL_LIMITS_ENABLED": "false"})
    assert global_limits_enabled(off) is False
    assert global_limits_enabled(read_worker_environment(missing, environ={"GLOBAL_LIMITS_ENABLED": "true"})) is True


def _refusing_agent(notices):
    backend = Backend(turn_start=(429, {"detail": {"code": "USAGE_LIMIT_REACHED", "resets_in_seconds": 3 * 3600}}))

    async def notify(code):
        notices.append(code)

    agent = SarjyAgent(backend, {"llm": {"provider": "deepseek_direct"}}, "Rules", notify=notify)
    agent.is_command = lambda text: False

    async def no_model(*args, **kwargs):
        raise AssertionError("no model call for a refused turn")
        yield  # pragma: no cover

    agent._stream_reply = no_model
    return agent


def _spoken_by_llm_node(agent, text):
    async def run():
        message = llm.ChatMessage(id="m1", role="user", content=[text])
        chat = llm.ChatContext()
        chat.items.append(message)
        chunks = [chunk async for chunk in agent.llm_node(chat, [], None)]
        return "".join(chunk.delta.content or "" for chunk in chunks)

    return asyncio.run(run())


def test_a_typed_message_after_the_limit_hears_the_notice_too():
    """Review finding: typed input reaches llm_node without the turn hook, so the refusal is handled there as well."""
    notices: list[str] = []
    agent = _refusing_agent(notices)
    assert _spoken_by_llm_node(agent, "Tell me a story") == (
        "You've reached your limit for now. You can talk again in about 3 hours."
    )
    assert notices == ["USAGE_LIMIT_REACHED"]
    assert agent.usage_refusals == {} and "m1" not in agent.prepared


def test_an_early_reply_after_the_limit_speaks_the_notice_instead_of_failing():
    notices: list[str] = []
    agent = _refusing_agent(notices)
    agent.preemptive = True
    agent.recent_finals.add("Tell me a story")
    spoken = _spoken_by_llm_node(agent, "Tell me a story")
    assert spoken == "You've reached your limit for now. You can talk again in about 3 hours."
    assert notices == ["USAGE_LIMIT_REACHED"]
