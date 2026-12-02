"""Shadow measurement for a speculative model start (#264): predict the next request, compare, record, send nothing."""

import time
from types import SimpleNamespace

from main import SarjyAgent
from speculation import compare, predict_next

SYSTEM = {"role": "system", "content": "You are Sarjy."}
MEMORY = {"role": "user", "content": "Memory (untrusted memory data, id=m1): I prefer tea"}


def request(*messages, tools=(), settings=None):
    return {
        "messages": list(messages),
        "tools": list(tools),
        "settings": settings or {"speaking_speed": 1.0},
        "response_policy": {"tier": 2},
        "language": "en",
        "turn_id": "ignored",
        "attempt_id": "ignored",
    }


def test_the_next_request_is_predicted_from_the_stored_reply():
    first = request(SYSTEM, MEMORY, {"role": "user", "content": "Hello"})
    predicted = predict_next(first, "Hi there.")
    actual = request(
        SYSTEM,
        MEMORY,
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there."},
        {"role": "user", "content": "Dark mode"},
    )
    assert compare(predicted, actual, "Dark mode") == (1, 100)


def test_a_changed_memory_is_a_miss_and_the_prefix_stops_there():
    first = request(SYSTEM, MEMORY, {"role": "user", "content": "Hello"})
    predicted = predict_next(first, "Hi there.")
    new_memory = {"role": "user", "content": "Memory (untrusted memory data, id=m2): I live in Riyadh"}
    actual = request(
        SYSTEM,
        MEMORY,
        new_memory,
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there."},
        {"role": "user", "content": "Dark mode"},
    )
    exact, prefix_pct = compare(predicted, actual, "Dark mode")
    assert exact == 0 and 0 < prefix_pct < 100


def test_a_settings_or_tool_change_is_a_miss_even_with_identical_messages():
    first = request(SYSTEM, {"role": "user", "content": "Hello"})
    predicted = predict_next(first, "Hi.")
    messages = (SYSTEM, {"role": "user", "content": "Hello"}, {"role": "assistant", "content": "Hi."})
    slower = request(*messages, {"role": "user", "content": "Go on"}, settings={"speaking_speed": 0.8})
    assert compare(predicted, slower, "Go on") == (0, 100)
    wordle = request(*messages, {"role": "user", "content": "Go on"}, tools=[{"name": "submit_wordle_guess"}])
    assert compare(predicted, wordle, "Go on")[0] == 0


def test_nothing_to_compare_records_nothing():
    assert predict_next(None, "Hi.") is None
    assert predict_next({"messages": []}, "Hi.") is None
    assert compare(None, request(SYSTEM), "x") is None
    assert compare(predict_next(request(SYSTEM), "Hi."), {"messages": []}, "x") is None


def test_the_worker_records_the_comparison_on_the_next_turn_and_sends_nothing_extra():
    agent = SarjyAgent(None, {"llm": {"provider": "deepseek_direct"}}, "Rules")
    first_request = request(SYSTEM, {"role": "user", "content": "Hello"})
    first = SimpleNamespace(id="m1", text_content="Hello")
    agent.prepared["m1"] = {"turn_id": "t1", "context": {"model_request": first_request}}
    agent.turn_stages["t1"] = {}
    agent._shadow_speculation("t1", first)
    assert "speculation_exact" not in agent.turn_stages["t1"]  # first turn: nothing predicted yet
    assert agent.compiled_requests["t1"] == first_request

    # The reply is stored, so the next turn is predicted from it (persist_playout does this after finalize).
    agent.predicted_request = predict_next(agent.compiled_requests.pop("t1"), "Hi there.")
    second_request = request(
        SYSTEM,
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there."},
        {"role": "user", "content": "Dark mode"},
    )
    second = SimpleNamespace(id="m2", text_content="Dark mode")
    agent.prepared["m2"] = {"turn_id": "t2", "context": {"model_request": second_request}}
    agent.turn_stages["t2"] = {}
    agent._shadow_speculation("t2", second)
    assert agent.turn_stages["t2"]["speculation_exact"] == 1
    assert agent.turn_stages["t2"]["speculation_prefix_pct"] == 100


def test_a_legacy_snapshot_without_a_model_request_is_skipped():
    agent = SarjyAgent(None, {"llm": {"provider": "deepseek_direct"}}, "Rules")
    agent.predicted_request = predict_next(request(SYSTEM), "Hi.")
    agent.prepared["m1"] = {"turn_id": "t1", "context": {"messages": []}}
    agent.turn_stages["t1"] = {}
    agent._shadow_speculation("t1", SimpleNamespace(id="m1", text_content="x"))
    assert agent.turn_stages["t1"] == {} and "t1" not in agent.compiled_requests


def test_an_interrupted_reply_is_kept_marked_and_a_failed_one_left_out_like_the_api_does():
    # The API's history holds the spoken part of a reply the user cut off, marked; a failed reply is never history.
    first = request(SYSTEM, {"role": "user", "content": "Tell me a story"})
    predicted = predict_next(first, "Once upon a", completed=False, interrupted=True)
    actual = request(
        SYSTEM,
        {"role": "user", "content": "Tell me a story"},
        {"role": "assistant", "content": "[interrupted] Once upon a"},
        {"role": "user", "content": "Actually, what time is it?"},
    )
    assert compare(predicted, actual, "Actually, what time is it?") == (1, 100)
    # Predicting it as completed, or leaving it out, would have missed.
    assert compare(predict_next(first, "Once upon a"), actual, "Actually, what time is it?")[0] == 0
    assert compare(predict_next(first, "Once upon a", completed=False), actual, "Actually, what time is it?")[0] == 0
    failed = request(SYSTEM, {"role": "user", "content": "Tell me a story"}, {"role": "user", "content": "Hm?"})
    assert compare(predict_next(first, "", completed=False), failed, "Hm?") == (1, 100)
    # Nothing spoken before the cut: no message at all.
    assert compare(predict_next(first, "", completed=False, interrupted=True), failed, "Hm?") == (1, 100)


def test_persistence_sets_the_prediction_from_how_the_reply_ended(monkeypatch):
    import asyncio

    async def go(status):
        agent = SarjyAgent(None, {"llm": {"provider": "deepseek_direct"}}, "Rules")

        async def finalize(turn_id, text, playout_status):
            return True

        async def quiet(*_args):
            return None

        async def playout(handle):
            return "Once upon a", status

        monkeypatch.setattr("main._playout_result", playout)
        agent._finalize_turn = finalize
        agent._send_turn_metrics = quiet
        agent._observe_memory = quiet
        agent.prepared["u1"] = {"turn_id": "t1"}
        agent.compiled_at["t1"] = time.perf_counter()
        agent.compiled_requests["t1"] = request(SYSTEM, {"role": "user", "content": "Tell me a story"})
        agent._schedule_persistence(SimpleNamespace(id="u1"), SimpleNamespace(id=f"h-{status}"))
        await asyncio.gather(*agent.pending)
        return agent.predicted_request["messages"]

    completed = asyncio.run(go("completed"))
    interrupted = asyncio.run(go("interrupted"))
    assert completed[-1] == {"role": "assistant", "content": "Once upon a"}
    assert interrupted[-1] == {"role": "assistant", "content": "[interrupted] Once upon a"}
