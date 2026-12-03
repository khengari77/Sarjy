"""SPECULATIVE_START (#264): start the model from the predicted request while turn/start runs; use it only if identical.

The prediction is the previous compiled request plus the stored reply plus the new user message (see speculation.py).
The speculative reply yields nothing until the turn's own early-reply step finds the compiled request identical; any
difference discards it and today's path runs. Its usage is charged to the turn that used it.
"""

import asyncio
import time
from types import SimpleNamespace

import httpx
import pytest
from app.domain.context import prompt_sha256
from livekit.agents import llm
from main import SarjyAgent, UsageLimitReached, _record_value
from speculation import predict_next
from test_generation import request as base_request

FIRST_REPLY = "Sunny."


def snapshot_for(turn_id: str, messages: list[dict]) -> dict:
    payload = base_request().model_dump(mode="json")
    payload["turn_id"] = turn_id
    payload["messages"] = messages
    included = list(payload["selection"]["included"])
    for index, message in enumerate(messages[len(included) :]):
        content = message["content"]
        if message["role"] == "assistant":
            included.append({"id": f"reply-{index}", "role": "assistant", "text": content})
        elif content.startswith("Permitted memory"):
            included.append({"id": f"memory-new-{index}", "role": "memory", "text": content})
        else:
            included.append({"id": turn_id, "role": "user", "text": content})
    payload["selection"]["included"] = included
    return {
        "turn_id": turn_id,
        "context": {
            "model_request": payload,
            "revision": 7,
            "messages": messages,
            "canonical_prompt_sha256": prompt_sha256(messages),
        },
    }


def first_messages() -> list[dict]:
    return [m.model_dump() for m in base_request().messages]


class Harness:
    def __init__(
        self, monkeypatch, *, next_messages=None, turn_start_status=200, speculative=True, turn_start_delay=0.0
    ):
        self.turn_start_delay = turn_start_delay
        self.calls: list[tuple[str, object]] = []
        self.paths: list[str] = []
        self.turn_start_status = turn_start_status
        self.next_messages = next_messages
        self.speculative = speculative
        monkeypatch.setattr(SarjyAgent, "session", property(lambda _: SimpleNamespace(current_speech=None, llm=None)))
        monkeypatch.setattr(
            "main.livekit_chunk", lambda event: llm.ChatChunk(id="r", delta=llm.ChoiceDelta(content=event.text))
        )

    async def backend(self, http_request: httpx.Request) -> httpx.Response:
        path = http_request.url.path
        self.paths.append(path)
        if path.endswith("/turn/start"):
            # A real round trip: the held speculative stream gets to run before the turn exists.
            await asyncio.sleep(self.turn_start_delay)
            if self.turn_start_status != 200:
                return httpx.Response(
                    self.turn_start_status, json={"detail": {"code": "USAGE_LIMIT_REACHED", "resets_in_seconds": 60}}
                )
            return httpx.Response(200, json=snapshot_for("turn-2", self.next_messages))
        return httpx.Response(200, json={})

    async def attempt(self, provider, kind, request, tools, tool_choice):
        self.calls.append((request.turn_id, tool_choice))
        yield SimpleNamespace(kind="text", text="You're welcome.")

    def run(self, scenario):
        async def main():
            async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(self.backend)) as client:
                agent = SarjyAgent(
                    client,
                    {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
                    "Rules",
                    speculative_start=self.speculative,
                )
                agent._stream_attempt = self.attempt
                previous = base_request().model_dump(mode="json")
                agent.predicted_base = previous
                agent.predicted_request = predict_next(previous, FIRST_REPLY)
                return await scenario(agent)

        return asyncio.run(main())


def user_message(text, ident="m2"):
    message = llm.ChatMessage(id=ident, role="user", content=[text])
    context = llm.ChatContext()
    context.items.append(message)
    return message, context


async def drain(early):
    return [chunk.delta.content async for chunk in early.released(lambda error: None) if chunk.delta]


def matching_messages(text="Thanks!"):
    return [*first_messages(), {"role": "assistant", "content": FIRST_REPLY}, {"role": "user", "content": text}]


def test_an_identical_compiled_request_uses_the_speculative_reply(monkeypatch):
    harness = Harness(monkeypatch, next_messages=matching_messages())

    async def scenario(agent):
        message, context = user_message("Thanks!")
        await agent.compile(message)
        spec_early = None if agent.speculation is None else agent.speculation.early
        assert spec_early is not None
        agent.turn_usage["spec:m2"] = [{"prompt": 10, "completion": 3}]
        _record_value(agent, "spec:m2", "provider_first_token_ms", 5)  # before the turn adopts it
        early = agent._start_reply_early(message, agent.prepared["m2"]["context"], context, list(agent.tools), None)
        assert early is spec_early and "spec:m2" not in agent.turn_stages
        heard = await drain(early)
        await early.discard()
        # Timings and usage recorded under the placeholder now belong to the turn.
        _record_value(agent, "spec:m2", "provider_headers_ms", 7)
        return heard, agent.turn_stages["turn-2"], agent.turn_usage

    heard, stages, usage = harness.run(scenario)
    assert heard == ["You're welcome."]
    assert harness.calls == [("spec:m2", harness.calls[0][1])]  # one model call: the speculative one
    assert stages["speculation_used"] == 1 and stages["provider_headers_ms"] == 7
    assert stages["provider_first_token_ms"] == 5
    assert usage["turn-2"] == [{"prompt": 10, "completion": 3}] and "spec:m2" not in usage


def test_a_different_compiled_request_discards_it_and_today_s_path_runs(monkeypatch):
    # The reply the API stored differs from the one the worker predicted from, so the compiled request differs.
    changed = [
        *first_messages(),
        {"role": "assistant", "content": "Sunny today."},
        {"role": "user", "content": "Thanks!"},
    ]
    harness = Harness(monkeypatch, next_messages=changed)

    async def scenario(agent):
        message, context = user_message("Thanks!")
        await agent.compile(message)
        spec_early = agent.speculation.early
        agent.turn_usage["spec:m2"] = [{"prompt": 10, "completion": 3}]
        _record_value(agent, "spec:m2", "provider_first_token_ms", 5)
        early = agent._start_reply_early(message, agent.prepared["m2"]["context"], context, list(agent.tools), None)
        assert early is not spec_early
        await drain(early)
        await early.discard()
        await spec_early.discard()
        return agent.turn_stages["turn-2"], agent.turn_usage

    stages, usage = harness.run(scenario)
    # The answer came from a fresh call for the real turn (the speculative one may be stopped before it even starts).
    assert harness.calls[-1][0] == "turn-2" and {turn for turn, _ in harness.calls} <= {"spec:m2", "turn-2"}
    assert stages["speculation_used"] == 0
    assert "spec:m2" not in usage  # a thrown-away speculative call is never charged to the user
    assert "provider_first_token_ms" not in stages


def test_switch_off_never_speculates(monkeypatch):
    harness = Harness(monkeypatch, next_messages=matching_messages(), speculative=False)

    async def scenario(agent):
        message, _ = user_message("Thanks!")
        await agent.compile(message)
        return agent.speculation

    assert harness.run(scenario) is None
    assert harness.calls == []


@pytest.mark.parametrize("text", ["yes", "Remember that I prefer tea."])
def test_turns_another_path_owns_do_not_speculate(monkeypatch, text):
    harness = Harness(monkeypatch, next_messages=matching_messages(text))

    async def scenario(agent):
        agent.background_save = True
        message, _ = user_message(text)
        agent._start_speculation(message)
        return agent.speculation

    assert harness.run(scenario) is None


def test_a_save_in_flight_or_an_outside_change_stops_speculation(monkeypatch):
    harness = Harness(monkeypatch, next_messages=matching_messages())

    async def scenario(agent):
        message, _ = user_message("Thanks!")
        agent.memory_saves.add(asyncio.get_running_loop().create_future())
        agent._start_speculation(message)
        first = agent.speculation
        agent.memory_saves.clear()
        agent.note_context_changed()
        agent._start_speculation(message)
        return first, agent.speculation

    assert harness.run(scenario) == (None, None)


def test_a_refused_turn_start_stops_the_speculative_call(monkeypatch):
    harness = Harness(monkeypatch, next_messages=matching_messages(), turn_start_status=429)

    async def scenario(agent):
        message, _ = user_message("Thanks!")
        with pytest.raises(UsageLimitReached):
            await agent.compile(message)
        return agent.speculation

    assert harness.run(scenario) is None


def test_after_a_completed_data_tool_the_next_two_turns_are_not_predicted(monkeypatch):
    async def scenario(agent):
        async def finalize(turn_id, text, status):
            return True

        async def quiet(*_args):
            return None

        async def playout(handle):
            return "Reply.", "completed"

        monkeypatch.setattr("main._playout_result", playout)
        agent._finalize_turn, agent._send_turn_metrics, agent._observe_memory = finalize, quiet, quiet
        seen = []
        for index in range(4):
            turn = f"t{index}"
            agent.prepared[f"u{index}"] = {"turn_id": turn}
            agent.compiled_at[turn] = time.perf_counter()
            agent.compiled_requests[turn] = base_request().model_dump(mode="json")
            if index == 0:
                agent.data_tool_turns.add(turn)  # the weather answered on turn 0
            agent._schedule_persistence(SimpleNamespace(id=f"u{index}"), SimpleNamespace(id=f"h{index}"))
            await asyncio.gather(*agent.pending)
            seen.append(agent.predicted_request is not None)
        return seen

    harness = Harness(monkeypatch, next_messages=matching_messages())
    # Predictions made after turns 0 and 1 are skipped; from turn 2 on they resume.
    assert harness.run(scenario) == [False, False, True, True]


def reserves(harness):
    return harness.paths.count("/internal/development/reserve")


def test_a_used_speculation_sends_no_reservation(monkeypatch):
    # The model's daily budget is counted by the API from the turn's reported usage, so nothing is reserved here.
    harness = Harness(monkeypatch, next_messages=matching_messages(), turn_start_delay=0.05)

    async def scenario(agent):
        agent.global_limits = True
        message, context = user_message("Thanks!")
        await agent.compile(message)
        early = agent._start_reply_early(message, agent.prepared["m2"]["context"], context, list(agent.tools), None)
        await drain(early)
        await early.discard()
        return agent.turn_stages["turn-2"]

    stages = harness.run(scenario)
    assert stages["speculation_used"] == 1
    assert reserves(harness) == 0 and "llm_reserve_ms" not in stages


def test_the_answer_to_a_call_question_is_owned_and_never_speculated(monkeypatch):
    # "Yes please." is not a memory answer, so only the open call question ("End the call?") keeps the model out.
    harness = Harness(monkeypatch, next_messages=matching_messages("Yes please."))

    async def scenario(agent):
        agent.call_question_open = True
        message, context = user_message("Yes please.")
        await agent.compile(message)
        early = agent._start_reply_early(message, agent.prepared["m2"]["context"], context, list(agent.tools), None)
        return agent.speculation, early, agent.call_question_open, agent.call_answer

    assert harness.run(scenario) == (None, None, False, "m2")
    assert harness.calls == []


def test_any_other_reply_closes_the_call_question_and_speculates_as_usual(monkeypatch):
    # Jev may still hear "yeah sure" as a yes at /command (R2); an early reply started for it is dropped then, so a
    # reply that misses the exact words keeps its early start (review of #437: no added wait before the first audio).
    harness = Harness(monkeypatch, next_messages=matching_messages())

    async def scenario(agent):
        agent.call_question_open = True
        message, _ = user_message("Thanks!")
        await agent.compile(message)
        spec = agent.speculation
        if spec is not None:
            await spec.early.discard()
        return spec is not None, agent.call_question_open, agent.call_answer

    assert harness.run(scenario) == (True, False, None)


def test_the_reply_after_a_closed_call_question_speculates_as_usual(monkeypatch):
    harness = Harness(monkeypatch, next_messages=matching_messages())

    async def scenario(agent):
        message, _ = user_message("Thanks!")
        await agent.compile(message)
        spec = agent.speculation
        if spec is not None:
            await spec.early.discard()
        return spec is not None, agent.call_answer

    assert harness.run(scenario) == (True, None)
