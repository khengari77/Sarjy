import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import main as worker
import pytest


def test_worker_connects_before_registering_rpc_and_closes_session(monkeypatch):
    events = []

    class Room:
        remote_participants = {}

        def on(self, event, callback=None):
            # Like rtc.Room.on: a decorator without a callback, a plain registration with one.
            return callback if callback is not None else (lambda registered: registered)

        @property
        def local_participant(self):
            assert "connected" in events
            return self

        def register_rpc_method(self, name):
            events.append(f"rpc:{name}")
            return lambda function: function

    room = Room()

    class Context:
        job = SimpleNamespace(metadata=json.dumps({"session_id": "session"}), room=SimpleNamespace(name="room"))

        async def connect(self):
            events.append("connected")

        def add_shutdown_callback(self, callback):
            self.shutdown_callback = callback

        def shutdown(self):
            events.append("shutdown")

    ctx = Context()
    ctx.room = room

    class Session:
        def __init__(self, **kwargs):
            pass

        def on(self, event, callback=None):
            assert event in {"user_state_changed", "user_input_transcribed"}
            return callback

        async def start(self, agent, **kwargs):
            rpc_events = [index for index, event in enumerate(events) if event.startswith("rpc:")]
            assert rpc_events and events.index("connected") < min(rpc_events)
            assert kwargs["room_options"].close_on_disconnect is False
            events.append("session-start")

        async def aclose(self):
            events.append("session-close")

    def upstream(request):
        assert request.headers["x-agent-secret"] == "test-secret"
        return httpx.Response(
            200,
            json={
                "pipeline": {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
                "instructions": "Test instructions.",
                "expires_at": datetime.now(UTC).isoformat(),
            },
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        worker.httpx, "AsyncClient", lambda **kwargs: original(**{**kwargs, "transport": httpx.MockTransport(upstream)})
    )
    monkeypatch.setattr(worker, "AgentSession", Session)
    monkeypatch.setattr(worker, "build_providers", lambda config, credentials: {})
    ctx.proc = SimpleNamespace(userdata={"vad": object()})
    monkeypatch.setattr(
        worker,
        "read_worker_environment",
        lambda: {
            "API_INTERNAL_URL": "http://test",
            "AGENT_SERVICE_SECRET": "test-secret",
            "DEEPGRAM_API_KEY": "test",
            "DEEPSEEK_API_KEY": "test",
        },
    )
    asyncio.run(worker.entrypoint(ctx))
    assert events == [
        "connected",
        "rpc:sarjy.interrupt",
        "rpc:sarjy.say",
        "session-start",
        "session-close",
        "shutdown",
    ]


def _entrypoint_room():
    class Room:
        remote_participants = {}

        def on(self, event, callback=None):
            # Like rtc.Room.on: a decorator without a callback, a plain registration with one.
            return callback if callback is not None else (lambda registered: registered)

        @property
        def local_participant(self):
            return self

        def register_rpc_method(self, name):
            return lambda function: function

    return Room()


def _entrypoint_context(events, connected):
    class Context:
        job = SimpleNamespace(metadata=json.dumps({"session_id": "session"}), room=SimpleNamespace(name="room"))

        async def connect(self):
            events.append("connected")
            connected.set()

        def add_shutdown_callback(self, callback):
            self.shutdown_callback = callback

        def shutdown(self):
            events.append("shutdown")

        async def wait_for_participant(self):
            return None

    return Context()


def _entrypoint_session(events, warm_seen):
    class Session:
        def __init__(self, **kwargs):
            pass

        def on(self, event, callback=None):
            return callback

        def say(self, *args, **kwargs):
            raise AssertionError("no introduction in this bootstrap")

        async def start(self, agent, **kwargs):
            await asyncio.wait_for(warm_seen.wait(), 2)
            events.append("session-start")

        async def aclose(self):
            events.append("session-close")

    return Session


def _entrypoint_upstream(status, connected):
    async def upstream(request):
        if request.url.path == "/internal/agent/warm":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/internal/development/reserve":
            return httpx.Response(200, json={})
        # Only concurrent with the connection: a sequential bootstrap would time out here.
        await asyncio.wait_for(connected.wait(), 2)
        return httpx.Response(
            status,
            json={
                "pipeline": {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
                "instructions": "Test instructions.",
                "expires_at": datetime.now(UTC).isoformat(),
            },
        )

    return upstream


def _entrypoint_environment(monkeypatch, status, events, connected, warm_seen):
    ctx = _entrypoint_context(events, connected)
    ctx.room = _entrypoint_room()
    ctx.proc = SimpleNamespace(userdata={"vad": object()})

    async def warm_connection():
        events.append("warm")
        warm_seen.set()

    upstream = _entrypoint_upstream(status, connected)
    original = httpx.AsyncClient
    monkeypatch.setattr(
        worker.httpx, "AsyncClient", lambda **kwargs: original(**{**kwargs, "transport": httpx.MockTransport(upstream)})
    )
    monkeypatch.setattr(worker, "AgentSession", _entrypoint_session(events, warm_seen))
    monkeypatch.setattr(
        worker,
        "build_providers",
        lambda config, credentials: {"llm": SimpleNamespace(warm_connection=warm_connection)},
    )
    monkeypatch.setattr(
        worker,
        "read_worker_environment",
        lambda: {
            "API_INTERNAL_URL": "http://test",
            "AGENT_SERVICE_SECRET": "test-secret",
            "DEEPGRAM_API_KEY": "test",
            "DEEPSEEK_API_KEY": "test",
        },
    )
    return ctx


def test_bootstrap_and_the_room_connection_run_together_and_the_model_is_warmed(monkeypatch, caplog):
    import logging
    import time

    events, connected, warm_seen = [], asyncio.Event(), asyncio.Event()
    ctx = _entrypoint_environment(monkeypatch, 200, events, connected, warm_seen)

    with caplog.at_level(logging.INFO):
        asyncio.run(worker.entrypoint(ctx))

    assert events.index("connected") < events.index("warm") < events.index("session-start")
    assert events[-2:] == ["session-close", "shutdown"]
    records = [record for record in caplog.records if record.getMessage().startswith("call_start_stages ")]
    assert len(records) == 1
    payload = json.loads(records[0].getMessage().split(" ", 1)[1])
    assert abs(payload["job_accepted_epoch_ms"] - time.time() * 1000) < 60_000


def test_a_failed_bootstrap_fails_the_job_after_connecting(monkeypatch):
    events, connected, warm_seen = [], asyncio.Event(), asyncio.Event()
    ctx = _entrypoint_environment(monkeypatch, 500, events, connected, warm_seen)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(worker.entrypoint(ctx))

    assert "connected" in events and "shutdown" in events and "session-start" not in events


def test_the_voice_activity_model_is_loaded_before_calls(monkeypatch):
    import main as worker

    process = SimpleNamespace(userdata={})
    monkeypatch.setattr(worker.silero.VAD, "load", lambda **_: "model")
    worker.prewarm(process)
    assert process.userdata == {"vad": "model"}
    assert worker.server._setup_fnc is worker.prewarm

    def broken(**_):
        raise RuntimeError("no model")

    process = SimpleNamespace(userdata={})
    monkeypatch.setattr(worker.silero.VAD, "load", broken)
    worker.prewarm(process)
    assert process.userdata == {}
