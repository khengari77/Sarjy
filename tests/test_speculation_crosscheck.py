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
from contextlib import closing
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.main import create_app
from fastapi.testclient import TestClient
from livekit import rtc
from livekit.agents import llm
from main import SarjyAgent, WordleClientState, apply_control
from speculation import same_provider_request
from test_context_assembly import configured
from ui_state import ClientUi

PIPELINE = {
    "llm": {"provider": "deepseek_direct", "model": "deepseek-flash", "language": "en"},
    "tts": {"provider": "deepgram_direct", "model": "aura-2", "language": "en", "voice_id": "aura-2-thalia-en"},
}


class Backend:
    """The worker's API client, answered by the real app behind the TestClient."""

    def __init__(self, client: TestClient, headers: dict) -> None:
        self.client = client
        self.headers = headers
        # Set to hold back the next turn/start response: the API has committed the turn, the worker has no answer yet.
        self.hold: asyncio.Event | None = None
        self.holding = asyncio.Event()

    async def post(self, path, json=None, timeout=None):
        response = self.client.post(path, headers=self.headers, json=json)
        if self.hold is not None and path.endswith("/turn/start"):
            hold, self.hold = self.hold, None
            self.holding.set()
            await hold.wait()
        return response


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
        self.reveal = WordleClientState()
        self.ui = ClientUi()
        self.ui.update({"theme": "dark", "microphone_muted": False, "panel": "none"})
        monkeypatch.setattr(SarjyAgent, "session", property(lambda _: SimpleNamespace(current_speech=None, llm=None)))
        self.agent = SarjyAgent(
            Backend(client, self.headers),
            {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
            "Rules",
            wordle_active=lambda: self.reveal.active,
            speculative_start=True,
            client_state=lambda: {**self.ui.values, "wordle_guess_pending": self.reveal.pending_guess},
        )
        self.agent._stream_attempt = self._attempt
        self.agent._send_turn_metrics = self._quiet
        self.agent._observe_memory = self._quiet
        self.playout: tuple[str, str] = ("", "completed")
        monkeypatch.setattr("main._playout_result", self._playout)
        self.count = 0

    async def _attempt(self, provider, request, tools, tool_choice):
        yield SimpleNamespace(kind="text", text="(speculative)")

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

    def message(self, text: str):
        self.count += 1
        message = llm.ChatMessage(id=f"m{self.count}", role="user", content=[text])
        context = llm.ChatContext()
        context.items.append(message)
        return message, context

    async def turn(self, text: str, reply: str, *, status: str = "completed", weather: bool = False):
        """One turn through the worker's own path: ``compile`` (speculation, then turn/start), the early reply that
        uses the speculation only if the compiled request is identical, then persistence of the reply.

        Returns whether a speculation was used (None: none was started), the compiled request and the message.
        """
        agent = self.agent
        message, context = self.message(text)
        snapshot = await agent.compile(message)
        turn_id = agent.prepared[message.id]["turn_id"]
        started = agent.speculation is not None
        compiled, _, _ = agent._reply_request(message, snapshot, context, list(agent.tools))
        early = agent._start_reply_early(message, snapshot, context, list(agent.tools), None)
        await early.discard()
        used = bool(agent.turn_stages[turn_id]["speculation_used"]) if started else None
        if weather:
            self.add_weather_result(turn_id)
        self.playout = (reply, status)
        agent._schedule_persistence(message, SimpleNamespace(id=f"h{self.count}"))
        await asyncio.gather(*agent.pending)
        return used, compiled, message

    async def fragment(self, text: str) -> None:
        """An early reply opened on a transcript fragment, then retired when the final transcript differed."""
        agent = self.agent
        message, _ = self.message(text)
        entry = await agent._open_early_turn(message)
        assert entry.turn_id is not None and agent.preempt is entry
        agent._retire_preempt()

    async def fragment_in_flight(self, text: str):
        """Like ``fragment``, but the final transcript arrives while the early turn/start is still in flight.

        The API has already committed the fragment's turn; the worker learns its id only once the response lands,
        which happens while the next turn is starting. Returns the early open, to await after that turn.
        """
        agent, backend = self.agent, self.agent.backend
        message, _ = self.message(text)
        release = asyncio.Event()
        backend.hold, backend.holding = release, asyncio.Event()
        opening = asyncio.ensure_future(agent._open_early_turn(message))
        await backend.holding.wait()
        assert agent.preempt is not None and agent.preempt.turn_id is None
        agent._retire_preempt()
        asyncio.get_running_loop().call_later(0.05, release.set)
        return opening

    async def fragment_opened_not_resumed(self, text: str):
        """Like ``fragment``, but retired after its turn/start landed and before the open resumed.

        A done-callback on the opening runs before the awaiting open is woken, which is exactly that window.
        Returns the entry and what was true at the moment of retirement.
        """
        agent = self.agent
        message, _ = self.message(text)
        task = asyncio.ensure_future(agent._open_early_turn(message))
        while agent.preempt is None or agent.preempt.message_id != message.id or agent.preempt.opening is None:
            await asyncio.sleep(0)
        entry, seen = agent.preempt, {}

        def retire_now(_opening):
            seen["open_resumed"] = task.done()
            agent._retire_preempt()
            seen["turn_id"] = entry.turn_id
            seen["close_tracked"] = bool(agent.retiring)

        entry.opening.add_done_callback(retire_now)
        await task
        return entry, seen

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


def contents(request):
    return [(message.role, message.content) for message in request.messages]


def test_an_interrupted_reply_is_seen_marked_and_predicted_exactly(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Which club do you mean?", "Do you mean Real, Portugal,", status="interrupted")
        used, compiled, _ = await call.turn("Real Madrid.", "Got it, Real Madrid.")
        later, _, _ = await call.turn("Great.", "Anything else?")
        # Interrupted before a word was spoken: nothing to show, on both sides.
        await call.turn("Tell me a story.", "", status="interrupted")
        silent, silent_compiled, _ = await call.turn("Never mind.", "Okay.")
        return used, compiled, later, silent, silent_compiled

    used, compiled, later, silent, silent_compiled = run(tmp_path, monkeypatch, scenario)
    assert used is True and later is True and silent is True
    # The model sees its own question, cut off, right before the user's answer.
    assert contents(compiled)[-4:-2] == [
        ("user", "Which club do you mean?"),
        ("assistant", "[interrupted] Do you mean Real, Portugal,"),
    ]
    assert contents(silent_compiled)[-3] == ("user", "Tell me a story.")


def test_a_retired_fragment_never_reaches_the_model_and_the_next_turn_is_predicted_exactly(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Is it hot in Cairo today?", "It is warm. Shall I check Kuwait City?")
        # The early reply was opened on "What about", then the final transcript was the whole question.
        await call.fragment("What about")
        used, compiled, _ = await call.turn("What about Kuwait City?", "Kuwait City is hotter.")
        await call.fragment("Okay. Can")
        again, _, _ = await call.turn("Okay. Can you compare them?", "Kuwait City is warmer by a few degrees.")
        return used, compiled, again

    used, compiled, again = run(tmp_path, monkeypatch, scenario)
    assert used is True and again is True
    assert all(content != "What about" for _, content in contents(compiled))
    assert contents(compiled)[-1] == ("user", "What about Kuwait City?")


def test_a_fragment_retired_while_its_turn_start_is_in_flight_never_reaches_the_model(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Is it hot in Cairo today?", "It is warm. Shall I check Kuwait City?")
        opening = await call.fragment_in_flight("What about")
        used, compiled, _ = await call.turn("What about Kuwait City?", "Kuwait City is hotter.")
        entry = await opening
        await asyncio.gather(*call.agent.pending)
        again, _, _ = await call.turn("Okay. Can you compare them?", "Kuwait City is warmer by a few degrees.")
        return used, compiled, again, entry

    used, compiled, again, entry = run(tmp_path, monkeypatch, scenario)
    assert entry.retired and entry.turn_id is not None
    assert used is True and again is True
    assert all(content != "What about" for _, content in contents(compiled))
    assert contents(compiled)[-1] == ("user", "What about Kuwait City?")


def test_a_fragment_retired_after_its_turn_start_landed_is_closed_at_once(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Is it hot in Cairo today?", "It is warm. Shall I check Kuwait City?")
        entry, seen = await call.fragment_opened_not_resumed("What about")
        # The close is already tracked when the fragment retires, so the next turn start waits for it.
        tracked = call.agent.retiring.copy()
        used, compiled, _ = await call.turn("What about Kuwait City?", "Kuwait City is hotter.")
        return entry, seen, tracked, used, compiled

    entry, seen, tracked, used, compiled = run(tmp_path, monkeypatch, scenario)
    assert seen["open_resumed"] is False, "the test must retire inside the window, before the open resumed"
    assert seen["turn_id"] is not None and seen["turn_id"] == entry.turn_id
    assert seen["close_tracked"] is True and tracked
    assert all(content != "What about" for _, content in contents(compiled))
    assert contents(compiled)[-1] == ("user", "What about Kuwait City?")


def test_a_fragment_retired_while_its_compile_waits_for_a_memory_save_creates_no_turn_and_no_stall(
    tmp_path, monkeypatch
):
    async def scenario(call):
        await call.turn("Is it hot in Cairo today?", "It is warm. Shall I check Kuwait City?")
        agent = call.agent
        # A background memory save still committing: the early compile waits for it before its turn/start.
        save = asyncio.ensure_future(asyncio.sleep(0.3))
        agent.memory_saves.add(save)
        save.add_done_callback(agent.memory_saves.discard)
        message, _ = call.message("What about")
        opening = asyncio.ensure_future(agent._open_early_turn(message))
        while agent.preempt is None or agent.preempt.opening is None:
            await asyncio.sleep(0)
        entry = agent.preempt
        agent._retire_preempt()
        started = asyncio.get_running_loop().time()
        used, compiled, _ = await call.turn("What about Kuwait City?", "Kuwait City is hotter.")
        elapsed = asyncio.get_running_loop().time() - started
        await opening
        return entry, message.id, elapsed, compiled

    entry, fragment_id, elapsed, compiled = run(tmp_path, monkeypatch, scenario)
    # The retired compile gave up before its turn/start: no turn exists to close or to leak.
    assert entry.retired and entry.turn_id is None
    assert all(content != "What about" for _, content in contents(compiled))
    assert contents(compiled)[-1] == ("user", "What about Kuwait City?")
    # It never waited on its own closer, so the next turn waited only for the save, not the 2 s cap.
    assert elapsed < 1.5, f"the next turn stalled {elapsed:.2f}s"


def test_two_fragments_retired_while_their_compiles_wait_never_wait_on_each_other(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Is it hot in Cairo today?", "It is warm. Shall I check Kuwait City?")
        agent = call.agent
        save = asyncio.ensure_future(asyncio.sleep(0.3))
        agent.memory_saves.add(save)
        save.add_done_callback(agent.memory_saves.discard)
        openings, entries = [], []
        for text in ("What", "What about"):
            message, _ = call.message(text)
            # Opening the second fragment retires the first while its compile still waits for the save.
            openings.append(asyncio.ensure_future(agent._open_early_turn(message)))
            while agent.preempt is None or agent.preempt.message_id != message.id or agent.preempt.opening is None:
                await asyncio.sleep(0)
            entries.append(agent.preempt)
        agent._retire_preempt()
        started = asyncio.get_running_loop().time()
        _, compiled, _ = await call.turn("What about Kuwait City?", "Kuwait City is hotter.")
        elapsed = asyncio.get_running_loop().time() - started
        await asyncio.gather(*openings)
        return entries, elapsed, compiled

    entries, elapsed, compiled = run(tmp_path, monkeypatch, scenario)
    assert all(entry.retired and entry.turn_id is None for entry in entries)
    assert all(content not in ("What", "What about") for _, content in contents(compiled))
    assert contents(compiled)[-1] == ("user", "What about Kuwait City?")
    assert elapsed < 1.5, f"the next turn stalled {elapsed:.2f}s"


def test_a_tool_result_sits_with_its_turn_and_is_predicted_exactly_once_the_cooldown_passed(tmp_path, monkeypatch):
    async def scenario(call):
        await call.turn("Hello.", "Hi!")
        outcomes = []
        used, _, _ = await call.turn(
            "Is it hot in Cairo?", "31 degrees in Cairo. Shall I check Kuwait City?", weather=True
        )
        outcomes.append(used)
        for text, reply in [
            ("Kuwait City please.", "Kuwait City is 35 degrees."),
            ("Which is hotter?", "Kuwait City."),
            ("Thanks.", "You're welcome."),
            ("Bye for now.", "Bye!"),
        ]:
            used, compiled, _ = await call.turn(text, reply)
            outcomes.append(used)
        return outcomes, compiled

    outcomes, compiled = run(tmp_path, monkeypatch, scenario)
    # The weather turn itself is predicted; the two turns after a data tool are not (cooldown); then exact again.
    assert outcomes == [True, None, None, True, True]
    roles = contents(compiled)
    cairo = roles.index(("user", "Is it hot in Cairo?"))
    # The result follows the question that ran it and precedes the reply that used it, so the reply's question
    # ("Shall I check Kuwait City?") is followed directly by the user's answer.
    assert roles[cairo + 1][1].startswith("Tool result (untrusted tool data")
    assert roles[cairo + 2] == ("assistant", "31 degrees in Cairo. Shall I check Kuwait City?")
    assert roles[cairo + 3] == ("user", "Kuwait City please.")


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
