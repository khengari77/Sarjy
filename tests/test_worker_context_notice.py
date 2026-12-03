"""The worker predicts nothing from a context compiled before an outside change (#264)."""

import asyncio
import time
from types import SimpleNamespace

from main import CONTEXT_TOPIC, SarjyAgent

SYSTEM = {"role": "system", "content": "You are Sarjy."}


def request(*messages):
    return {"messages": list(messages), "tools": [], "settings": {}, "response_policy": {}, "language": "en"}


def agent():
    return SarjyAgent(None, {"llm": {"provider": "deepseek_direct"}}, "Rules")


def persisted(monkeypatch, worker, *, change_between=False, change_before=False):
    """One turn compiled, optionally an outside change, then its reply persisted."""

    async def finalize(turn_id, text, status):
        return True

    async def quiet(*_args):
        return None

    async def playout(handle):
        if change_between:
            worker.note_context_changed()
        return "Hi there.", "completed"

    monkeypatch.setattr("main._playout_result", playout)
    worker._finalize_turn, worker._send_turn_metrics, worker._observe_memory = finalize, quiet, quiet
    if change_before:
        worker.note_context_changed()
    worker.prepared["u1"] = {"turn_id": "t1"}
    worker.compiled_at["t1"] = time.perf_counter()
    worker.compiled_requests["t1"] = request(SYSTEM, {"role": "user", "content": "Hello"})

    async def go():
        worker._schedule_persistence(SimpleNamespace(id="u1"), SimpleNamespace(id="h1"))
        await asyncio.gather(*worker.pending)

    asyncio.run(go())
    return worker.predicted_request


def test_a_quiet_turn_is_predicted(monkeypatch):
    assert persisted(monkeypatch, agent())["messages"][-1] == {"role": "assistant", "content": "Hi there."}


def test_a_change_after_the_turn_started_compiling_stops_the_prediction(monkeypatch):
    assert persisted(monkeypatch, agent(), change_between=True) is None


def test_a_change_before_the_turn_compiled_is_already_in_it(monkeypatch):
    assert persisted(monkeypatch, agent(), change_before=True) is not None


def test_only_the_server_can_announce_a_change():
    worker = agent()
    worker.predicted_request = request(SYSTEM)
    human = SimpleNamespace(topic=CONTEXT_TOPIC, participant=SimpleNamespace(identity="user"), data=b"{}")
    worker.apply_context_notice(human)
    assert worker.predicted_request is not None and worker.context_changed_at is None
    other_topic = SimpleNamespace(topic="sarjy.control", participant=None, data=b"{}")
    worker.apply_context_notice(other_topic)
    assert worker.predicted_request is not None
    server = SimpleNamespace(topic=CONTEXT_TOPIC, participant=None, data=b'{"type":"context_changed"}')
    worker.apply_context_notice(server)
    assert worker.predicted_request is None and worker.context_changed_at is not None


def test_a_command_or_memory_change_this_worker_publishes_counts_as_a_change():
    worker = agent()
    worker.predicted_request = request(SYSTEM)

    async def go():
        await worker._publish_command({"request_id": "c", "kind": "executed", "spoken": "Captions hidden."})

    asyncio.run(go())
    assert worker.predicted_request is None and worker.context_changed_at is not None


def test_an_unfinalized_turn_leaves_no_entry_behind(monkeypatch):
    worker = agent()

    async def not_finalized(turn_id, text, status):
        return False

    async def quiet(*_args):
        return None

    async def playout(handle):
        return "", "failed"

    monkeypatch.setattr("main._playout_result", playout)
    worker._finalize_turn, worker._send_turn_metrics, worker._observe_memory = not_finalized, quiet, quiet
    worker.prepared["u1"] = {"turn_id": "t1"}
    worker.compiled_at["t1"] = time.perf_counter()
    worker.compiled_requests["t1"] = request(SYSTEM)

    async def go():
        worker._schedule_persistence(SimpleNamespace(id="u1"), SimpleNamespace(id="h1"))
        await asyncio.gather(*worker.pending)

    asyncio.run(go())
    assert worker.compiled_at == {} and worker.compiled_requests == {}


def test_a_ui_state_report_from_the_browser_is_a_change_only_when_it_changes_anything():
    import json

    from livekit import rtc
    from main import WordleClientState, apply_control
    from ui_state import ClientUi

    worker, reveal, ui = agent(), WordleClientState(), ClientUi()
    changes = []

    def send(message, kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD):
        packet = SimpleNamespace(
            topic="sarjy.control", participant=SimpleNamespace(kind=kind), data=json.dumps(message).encode()
        )
        apply_control(packet, reveal, ui, lambda: changes.append(message.get("type")))

    send({"type": "ui.state", "theme": "dark", "microphone_muted": False, "panel": "none", "note": "free text"})
    assert ui.values == {"theme": "dark", "microphone_muted": False, "panel": "none"} and len(changes) == 1
    send({"type": "ui.state", "theme": "dark", "microphone_muted": False, "panel": "none"})
    assert len(changes) == 1  # re-sent unchanged on reconnect: nothing changed
    send(
        {"type": "ui.state", "theme": "light", "microphone_muted": False, "panel": "none"},
        kind=rtc.ParticipantKind.PARTICIPANT_KIND_AGENT,
    )
    assert ui.values["theme"] == "dark" and len(changes) == 1  # never from an agent
    send({"type": "ui.state", "theme": "purple", "microphone_muted": "no", "panel": "help"})
    assert ui.values == {"panel": "help"} and len(changes) == 2  # invalid values are dropped
    send({"type": "wordle.active", "value": True})
    send({"type": "wordle.pending", "value": "guess"})
    assert reveal.pending_guess and changes[-2:] == ["wordle.active", "wordle.pending"]
    send({"type": "wordle.pending", "value": "reset"})
    send({"type": "wordle.active", "value": False})
    assert not reveal.pending_guess and changes[-2:] == ["wordle.pending", "wordle.active"]
    assert worker.predicted_request is None
