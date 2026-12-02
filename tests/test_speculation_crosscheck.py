"""Cross-check (#264): the worker's predicted request equals what the real API compiler builds, turn after turn.

SPECULATIVE_START starts the model from "previous compiled request + stored reply (only if completed) + the app-state
block + the new user message" and uses that call only if the compiled request is identical. Each scripted turn here
goes through the real ``turn/start`` and ``turn/finalize`` routes (context_assembly + domain/context.py) and through
the worker's own speculation, persistence and control-message code, so any change to context assembly that the
prediction does not mirror fails here.
"""

import asyncio
import json
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.main import create_app
from fastapi.testclient import TestClient
from livekit import rtc
from livekit.agents import llm
from main import RevealState, SarjyAgent, apply_control
from speculation import same_provider_request
from test_context_assembly import configured
from ui_state import ClientUi

PIPELINE = {
    "llm": {"provider": "deepseek_direct", "model": "deepseek-flash", "language": "en"},
    "tts": {"provider": "deepgram_direct", "model": "aura-2", "language": "en", "voice_id": "aura-2-thalia-en"},
}


def human_control(message: dict) -> SimpleNamespace:
    participant = SimpleNamespace(kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD)
    return SimpleNamespace(topic="sarjy.control", participant=participant, data=json.dumps(message).encode())


class Conversation:
    """One voice call: the real API behind a TestClient, and a worker agent wired the way ``entrypoint`` wires it."""

    def __init__(self, client: TestClient, file, monkeypatch) -> None:
        self.client = client
        self.file = file
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "INSERT INTO voice_sessions (id,conversation_id,owner_id,room_name,status,expires_at,pipeline) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    "session",
                    chat,
                    owner,
                    "room",
                    "active",
                    (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                    json.dumps(PIPELINE),
                ),
            )
        self.headers = {"x-agent-secret": "test-service-secret", "x-session-id": "session", "x-room-name": "room"}
        self.reveal = RevealState()
        self.ui = ClientUi()
        self.ui.update({"theme": "dark", "microphone_muted": False, "panel": "none"})
        monkeypatch.setattr(SarjyAgent, "session", property(lambda _: SimpleNamespace(current_speech=None, llm=None)))
        self.agent = SarjyAgent(
            None,
            {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
            "Rules",
            wordle_active=lambda: self.reveal.active,
            speculative_start=True,
            client_state=lambda: {**self.ui.values, "wordle_guess_pending": self.reveal.pending_guess},
        )
        self.agent._stream_attempt = self._attempt
        self.agent._finalize_turn = self._finalize
        self.agent._send_turn_metrics = self._quiet
        self.agent._observe_memory = self._quiet
        self.playout: tuple[str, str] = ("", "completed")
        monkeypatch.setattr("main._playout_result", self._playout)
        self.count = 0

    async def _attempt(self, provider, kind, request, tools, tool_choice):
        yield SimpleNamespace(kind="text", text="(speculative)")

    async def _finalize(self, turn_id, text, status, **flags):
        response = self.client.post(
            "/internal/agent/turn/finalize",
            headers=self.headers,
            json={"turn_id": turn_id, "text": text, "status": status, **flags},
        )
        assert response.status_code == 200, response.text
        return True

    async def _quiet(self, *_args):
        return None

    async def _playout(self, handle):
        return self.playout

    def control(self, message: dict) -> None:
        """A control message from the browser, through the same handler the room uses."""
        apply_control(human_control(message), self.reveal, self.ui, self.agent.note_context_changed)

    def add_weather_result(self, turn_id: str) -> None:
        """The weather tool completed in this turn (as the tool route records it)."""
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute(
                "INSERT INTO tool_calls (id,turn_id,request_id,name,state,result) VALUES (?,?,?,?,?,?)",
                (
                    f"tool-{turn_id}"[:36],
                    turn_id,
                    f"op-{turn_id}",
                    "get_current_weather",
                    "completed",
                    json.dumps({"city": "Cairo", "temperature_c": 31}),
                ),
            )
        self.agent.data_tool_turns.add(turn_id)

    async def turn(self, text: str, reply: str, *, status: str = "completed", weather: bool = False):
        """One turn as the worker runs it. Returns whether a speculation was used (None: none was started)."""
        self.count += 1
        message = llm.ChatMessage(id=f"m{self.count}", role="user", content=[text])
        context = llm.ChatContext()
        context.items.append(message)
        agent = self.agent
        agent._start_speculation(message)
        spec = agent.speculation
        started = time.perf_counter()
        response = self.client.post(
            "/internal/agent/turn/start",
            headers=self.headers,
            json={
                "request_id": message.id,
                "text": text,
                "wordle_open": agent.wordle_active(),
                "ui_state": agent.client_app_state(),
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        turn_id = body["turn_id"]
        agent.prepared[message.id] = body
        agent.turn_stages[turn_id] = {}
        agent.compiled_at[turn_id] = started
        agent._shadow_speculation(turn_id, message)
        compiled, _, _ = agent._reply_request(message, body["context"], context, list(agent.tools))
        used = None if spec is None else same_provider_request(spec.request, compiled)
        agent._drop_speculation()
        if weather:
            self.add_weather_result(turn_id)
        self.playout = (reply, status)
        agent._schedule_persistence(SimpleNamespace(id=message.id), SimpleNamespace(id=f"h{self.count}"))
        await asyncio.gather(*agent.pending)
        return used, compiled, message

    def speculate_from(self, prediction, message):
        """The request a speculation started from ``prediction`` would have sent."""
        agent = self.agent
        saved = (agent.predicted_request, agent.predicted_base)
        agent.predicted_request, agent.predicted_base = prediction
        agent._start_speculation(message)
        spec = agent.speculation
        agent._drop_speculation()
        agent.predicted_request, agent.predicted_base = saved
        return spec.request


def run(tmp_path, monkeypatch, scenario):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        conversation = Conversation(client, file, monkeypatch)
        return asyncio.run(scenario(conversation))


def test_every_covered_turn_with_an_unchanged_app_state_is_predicted_exactly(tmp_path, monkeypatch):
    async def scenario(call):
        outcomes = []
        for text, reply in [
            ("Hello there.", "Hi! What can I do for you?"),
            ("Tell me a fun fact about owls.", "Owls can turn their heads about 270 degrees."),
            ("And about cats?", "Cats sleep for most of the day."),
            ("Thanks, that is lovely.", "You're welcome."),
        ]:
            used, compiled, _ = await call.turn(text, reply)
            outcomes.append(used)
            block = [m for m in compiled.messages if m.content.startswith("Current app state")]
            # The block is there every turn, exactly once, right before the latest user message.
            assert len(block) == 1 and compiled.messages[-2] == block[0] and block[0].role == "system"
            assert "- Theme: dark" in block[0].content and "- Voice: Thalia (female)" in block[0].content
        return outcomes

    # The first turn has nothing to predict from; every later one is predicted exactly.
    assert run(tmp_path, monkeypatch, scenario) == [None, True, True, True]


def test_an_interrupted_reply_is_left_out_of_the_prediction_like_the_api_does(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Tell me a story.", "Once upon a time there was", status="interrupted")
        used, _, _ = await call.turn("Actually, what is two plus two?", "Four.")
        later, _, _ = await call.turn("Great.", "Anything else?")
        return used, later

    assert run(tmp_path, monkeypatch, scenario) == (True, True)


def test_a_ui_state_change_starts_no_speculation_and_the_old_prediction_would_have_missed(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Hello there.", "Hi!")
        stale = (call.agent.predicted_request, call.agent.predicted_base)
        assert stale[0] is not None
        # The browser switches to light mode between turns: the worker drops its prediction at once.
        call.control({"type": "ui.state", "theme": "light", "microphone_muted": False, "panel": "none"})
        assert call.agent.predicted_request is None
        used, compiled, message = await call.turn("What else can you do?", "I can tell the weather.")
        assert used is None  # no speculation was started
        assert "- Theme: light" in compiled.messages[-2].content
        # Had it speculated from the prediction made before the change, the request would not have been identical.
        assert not same_provider_request(call.speculate_from(stale, message), compiled)
        # The turn after is compiled after the change, so it is predicted again, exactly.
        after, _, _ = await call.turn("Nice.", "Glad to help.")
        # An unchanged report (sent again on reconnect) changes nothing and keeps the prediction.
        call.control({"type": "ui.state", "theme": "light", "microphone_muted": False, "panel": "none"})
        kept = call.agent.predicted_request is not None
        # Muting the microphone and opening the Memories panel are changes too.
        call.control({"type": "ui.state", "theme": "light", "microphone_muted": True, "panel": "memories"})
        muted = call.agent.predicted_request
        used_after_mute, compiled_after_mute, _ = await call.turn("Still there?", "Yes, I'm here.")
        block = compiled_after_mute.messages[-2].content
        return after, kept, muted, used_after_mute, block

    after, kept, muted, used_after_mute, block = run(tmp_path, monkeypatch, scenario)
    assert after is True and kept is True and muted is None and used_after_mute is None
    assert "- Microphone: muted" in block and "- Open panel: Memories" in block


def test_closing_the_wordle_popup_is_a_change_too(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Hello.", "Hi!")
        call.control({"type": "wordle.active", "value": True})
        assert call.agent.predicted_request is None
        call.control({"type": "wordle.active", "value": False})
        used, compiled, _ = await call.turn("Back to chatting.", "Sure.")
        next_used, _, _ = await call.turn("How are you?", "Very well.")
        return used, next_used, compiled.messages[-2].content

    used, next_used, block = run(tmp_path, monkeypatch, scenario)
    assert used is None and next_used is True and "- Wordle: closed" in block
