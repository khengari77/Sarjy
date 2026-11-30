"""With no second model, a failed reply is spoken honestly, and streams close in the task that opened them (#236)."""

import asyncio
import contextvars
from types import SimpleNamespace

import pytest
from generation import GenerationEvent, GenerationFailure
from livekit.agents import llm
from main import GENERATION_FAILED_LINE, SarjyAgent


@pytest.fixture(autouse=True)
def fake_session(monkeypatch):
    monkeypatch.setattr(SarjyAgent, "session", property(lambda _: SimpleNamespace(llm=None)))


def agent_with(notices):
    async def notify(code):
        notices.append(code)

    return SarjyAgent(None, {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128}, "Rules", notify=notify)


def failure():
    return GenerationFailure(GenerationEvent("error", turn_id="t1", attempt_id="a1", error_code="invalid_response"))


def text_chunk(text):
    return llm.ChatChunk(id="c", delta=llm.ChoiceDelta(content=text))


async def collect(stream):
    return [chunk.delta.content async for chunk in stream if chunk.delta]


def test_a_failure_before_any_word_speaks_the_honest_line_and_tells_the_app():
    notices: list[str] = []

    async def failing():
        raise failure()
        yield  # pragma: no cover - makes this an async generator

    async def run():
        agent = agent_with(notices)
        return await collect(agent._or_failure_line(failing()))

    assert asyncio.run(run()) == [GENERATION_FAILED_LINE]
    assert notices == ["GENERATION_FAILED"]


def test_a_failure_after_the_reply_started_adds_no_second_voice():
    notices: list[str] = []

    async def half():
        yield text_chunk("It is sunny")
        raise failure()

    async def run():
        agent = agent_with(notices)
        return await collect(agent._or_failure_line(half()))

    assert asyncio.run(run()) == ["It is sunny"]
    assert notices == ["GENERATION_FAILED"]


def test_a_successful_reply_passes_through_untouched():
    notices: list[str] = []

    async def fine():
        yield text_chunk("Hello")
        yield text_chunk(" there")

    async def run():
        return await collect(agent_with(notices)._or_failure_line(fine()))

    assert asyncio.run(run()) == ["Hello", " there"]
    assert notices == []


def test_closing_a_reply_mid_stream_closes_the_attempt_in_the_same_context():
    """#236: the attempt resets a context variable in its ``finally``; it must run now, in this task."""
    state: contextvars.ContextVar[str] = contextvars.ContextVar("state", default="idle")
    events: list[str] = []

    async def attempt(provider, provider_kind, request, tools, tool_choice):
        token = state.set("streaming")
        try:
            yield GenerationEvent("text", turn_id="t1", attempt_id="a1", text="Hel")
            yield GenerationEvent("text", turn_id="t1", attempt_id="a1", text="lo")
        finally:
            state.reset(token)  # raises "created in a different Context" if closed elsewhere
            events.append("closed")

    async def run():
        agent = agent_with([])

        async def reserve(provider, report=None):
            events.append(f"reserved:{provider}")

        agent.reserve = reserve
        agent._require_deepseek_bounds = lambda request: None
        agent._stream_attempt = attempt
        reply = agent._stream_reply(SimpleNamespace(turn_id="t1"), [], None)
        first = await anext(reply)
        assert first.delta.content == "Hel"
        await reply.aclose()
        assert events[-1] == "closed", "the attempt must close with the reply, not later at garbage collection"
        assert state.get() == "idle"

    asyncio.run(run())
    assert events == ["reserved:deepseek", "closed"]
