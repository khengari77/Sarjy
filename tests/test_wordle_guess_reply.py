"""The reply to a recorded Wordle guess: worded by the model from the stored result, spoken or typed on the board."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from app.domain.context import prompt_sha256
from app.services.wordle_tools import spoken_for
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from livekit.agents import llm
from main import RevealState, SarjyAgent, apply_control
from test_generation import request as model_request
from test_wordle_tool_routes import begin, build
from wordle_reply import application_note, guess_result, reply_contradicts, reply_note

SAUCE = {
    "game_id": "game-1",
    "word": "SAUCE",
    "marks": ["green", "yellow", "gray", "gray", "green"],
    "guesses": 3,
    "attempts_remaining": 3,
    "answer": None,
    "status": "in_progress",
    "spoken": "SAUCE: S green, A yellow, U gray, C gray, E green. 3 guesses left.",
}
WON = {**SAUCE, "marks": ["green"] * 5, "answer": "SAUCE", "status": "won", "spoken": "You got it in 3 guesses."}
LOST = {**SAUCE, "guesses": 6, "attempts_remaining": 0, "answer": "CRANE", "status": "lost", "spoken": "Out."}
WORDED = "Ooh, close! SAUCE has S and E green and A yellow. 3 guesses left."


def result(body=SAUCE):
    parsed = guess_result(body)
    assert parsed is not None
    return parsed


# --- the check that keeps a worded reply honest ---------------------------------------------------------------


def test_a_faithful_reply_passes_and_every_contradiction_is_caught():
    assert not reply_contradicts(WORDED, result())
    assert not reply_contradicts("Nice, S, A, U, C, E: two greens and one yellow, three guesses left.", result())
    for wrong in (
        "",
        "Close! Two greens and a yellow. 3 guesses left.",  # drops the guess
        "SAUCE! You got it!",  # a win that did not happen
        "SAUCE: out of guesses.",  # a loss that did not happen
        "SAUCE: S green. 4 guesses left.",  # wrong count
        "SAUCE: U is green, 3 guesses left.",  # wrong mark
        "SAUCE: three greens so far.",  # wrong mark count
        "SAUCE is close to the answer.",  # talk of the answer mid-game
    ):
        assert reply_contradicts(wrong, result()), wrong
    assert not reply_contradicts("Brilliant, SAUCE! You got it in 3 guesses.", result(WON))
    assert reply_contradicts("SAUCE: nice try, 3 guesses left.", result(WON))  # no win
    assert not reply_contradicts("So close with SAUCE. Out of guesses, the answer was CRANE.", result(LOST))
    assert reply_contradicts("So close with SAUCE. Out of guesses.", result(LOST))  # no answer


def test_only_a_recorded_guess_with_every_fact_is_worded():
    for body in (
        {"status": "confirm", "ui": "confirm_guess", "word": "SAUCE", "spoken": "S, A, U, C, E. Is that your guess?"},
        {"status": "repeat", "spoken": "You already tried SAUCE."},
        {"status": "error", "code": "WORDLE_NOT_IN_LIST"},
        {key: value for key, value in SAUCE.items() if key != "marks"},
        {**SAUCE, "word": "sauce"},
        {**LOST, "answer": None},
    ):
        assert guess_result(body) is None, body
    note = application_note(result(), "typed")
    assert note.startswith("(typed on the Wordle board) SAUCE. Result: S green, A yellow")
    assert "3 guesses left" in note
    assert application_note(result(), "forged").startswith("(typed on the Wordle board)")
    assert "CRANE" not in reply_note(result()) and "never hint" in reply_note(result())
    assert "CRANE" in reply_note(result(LOST))


LETTERS = st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=5, max_size=5)
MARK_LISTS = st.lists(st.sampled_from(["green", "yellow", "gray"]), min_size=5, max_size=5)


@given(word=LETTERS, marks=MARK_LISTS, used=st.integers(min_value=1, max_value=5))
def test_the_servers_own_line_never_counts_as_a_contradiction(word, marks, used):
    """The fallback is the server's line; the check must accept it for any in-progress guess."""
    if marks == ["green"] * 5:
        marks = ["gray", *marks[1:]]
    view = SimpleNamespace(
        status="in_progress", guesses=[SimpleNamespace(word=word, marks=marks)], attempts_remaining=6 - used
    )
    body = {**SAUCE, "word": word, "marks": marks, "guesses": used, "attempts_remaining": 6 - used}
    assert not reply_contradicts(spoken_for(view), result({**body, "spoken": spoken_for(view)}))


# --- the worker ----------------------------------------------------------------------------------------------------


class Provider:
    """The model: records each request and answers with ``reply`` (or raises ``error``)."""

    def __init__(self, reply=WORDED, error=None):
        self.reply, self.error = reply, error
        self.requests: list[dict] = []

    @asynccontextmanager
    async def chat(self, *, chat_ctx, **kwargs):
        self.requests.append({"texts": [item.text_content for item in chat_ctx.items], **kwargs})
        if self.error is not None:
            raise self.error

        async def chunks():
            from stream_completion import completion_state

            state = completion_state.get()
            if state is not None:
                state.done, state.reason = True, "stop"
            yield llm.ChatChunk(id="r", delta=llm.ChoiceDelta(content=self.reply))

        yield chunks()


def snapshot():
    messages = [item.model_dump() for item in model_request().messages]
    return {
        "model_request": model_request().model_dump(mode="json"),
        "revision": 7,
        "messages": messages,
        "canonical_prompt_sha256": prompt_sha256(messages),
    }


class Backend:
    def __init__(self, guess=SAUCE, latest=SAUCE):
        self.guess, self.latest = guess, latest
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, request):
        body = json.loads(request.content) if request.content else {}
        self.calls.append((request.url.path, body))
        if request.url.path == "/internal/agent/turn/start":
            return httpx.Response(200, json={"turn_id": "turn", "context": snapshot()})
        if request.url.path == "/internal/agent/wordle/latest":
            return httpx.Response(200, json=self.latest)
        if request.url.path.endswith("wordle-guess"):
            if body["confirm"]:
                spoken = f"{', '.join(body['word'])}. Is that your guess?"
                return httpx.Response(
                    200, json={"status": "confirm", "ui": "confirm_guess", "word": body["word"], "spoken": spoken}
                )
            return httpx.Response(200, json={**self.guess, "ui": "open"})
        return httpx.Response(200, json={})

    def paths(self):
        return [path for path, _ in self.calls]


def agent_with(monkeypatch, backend, provider, *, active=True, session=None):
    fake = session or SimpleNamespace(current_speech=None, llm=provider, user_state="listening")
    monkeypatch.setattr(SarjyAgent, "session", property(lambda self: fake))
    client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend))

    async def publish(action, word=None):
        return None

    agent = SarjyAgent(
        client,
        {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
        instructions="Rules",
        publish_wordle=publish,
        wordle_active=lambda: active,
    )
    return client, agent


async def speak(agent, text, message_id="m1"):
    message = llm.ChatMessage(id=message_id, role="user", content=[text])
    chunks = [chunk async for chunk in agent.llm_node(llm.ChatContext(items=[message]), [], None)]
    return "".join(chunk.delta.content or "" for chunk in chunks if chunk.delta)


def test_a_recorded_spoken_guess_is_worded_by_the_model_from_the_stored_result(monkeypatch):
    backend, provider = Backend(), Provider()

    async def run():
        client, agent = agent_with(monkeypatch, backend, provider)
        async with client:
            return await speak(agent, "Source, s a u c e.")

    assert asyncio.run(run()) == WORDED
    assert [(path, body.get("confirm")) for path, body in backend.calls][1] == (
        "/internal/agent/tool/wordle-guess",
        False,
    )
    (sent,) = provider.requests
    assert sent["tool_choice"] == "none"
    assert "Stored result: S green, A yellow, U gray, C gray, E green" in sent["texts"][-1]


@pytest.mark.parametrize(
    "provider",
    [
        Provider(reply="SAUCE! You got it!"),
        Provider(reply="Nice one, three guesses left."),
        Provider(error=TimeoutError()),
    ],
    ids=["claims-a-win", "drops-the-word", "model-fails"],
)
def test_a_failed_or_contradicting_reply_speaks_the_stored_line(monkeypatch, provider):
    async def run():
        client, agent = agent_with(monkeypatch, Backend(), provider)
        async with client:
            return await speak(agent, "Source, s a u c e.")

    assert asyncio.run(run()) == SAUCE["spoken"]


def test_a_read_back_stays_deterministic_and_never_calls_the_model(monkeypatch):
    provider = Provider()

    async def run():
        client, agent = agent_with(monkeypatch, Backend(), provider)
        async with client:
            return await speak(agent, "Crane.")

    assert asyncio.run(run()) == "C, R, A, N, E. Is that your guess?"
    assert provider.requests == []


class Session:
    """A live call: ``generate_reply`` runs the agent's reply path for the application turn, as the SDK does."""

    def __init__(self, provider):
        self.llm, self.current_speech, self.user_state = provider, None, "listening"
        self.agent = None
        self.inputs: list[str] = []
        self.spoken: list[str] = []

    def generate_reply(self, *, user_input):
        self.inputs.append(user_input.text_content)

        async def run():
            chunks = [c async for c in self.agent.llm_node(llm.ChatContext(items=[user_input]), [], None)]
            self.spoken.append("".join(chunk.delta.content or "" for chunk in chunks if chunk.delta))

        task = asyncio.ensure_future(run())
        return SimpleNamespace(wait_for_playout=lambda: task)


def notice(via="typed"):
    return SimpleNamespace(
        topic="sarjy.control",
        participant=SimpleNamespace(kind=1),
        data=json.dumps({"type": "wordle.guessed", "via": via}).encode(),
    )


def test_a_board_guess_notice_reads_the_game_once_and_gets_one_worded_reply(monkeypatch):
    backend, provider = Backend(), Provider()
    session = Session(provider)

    async def run():
        client, agent = agent_with(monkeypatch, backend, provider, session=session)
        session.agent = agent
        async with client:
            apply_control(notice(), RevealState(), agent.wordle_guessed)
            await agent.wordle_reaction
            assert backend.paths().count("/internal/agent/wordle/latest") == 1
            # Duplicates (a repeated notice, or one for the same stored guess) are not answered again.
            agent.wordle_guessed("typed")
            agent.wordle_guessed("typed")
            await agent.wordle_reaction

    asyncio.run(run())
    assert session.spoken == [WORDED]
    assert session.inputs == [application_note(result(), "typed")]
    starts = [body for path, body in backend.calls if path == "/internal/agent/turn/start"]
    assert [body["text"] for body in starts] == [application_note(result(), "typed")]
    assert starts[0]["wordle_open"] is True
    assert "Stored result" in provider.requests[0]["texts"][-1]


def test_no_reply_for_a_notice_while_the_popup_is_closed(monkeypatch):
    backend, provider = Backend(), Provider()
    session = Session(provider)

    async def run():
        client, agent = agent_with(monkeypatch, backend, provider, active=False, session=session)
        session.agent = agent
        async with client:
            agent.wordle_guessed("typed")
            assert agent.wordle_reaction is None

    asyncio.run(run())
    assert backend.calls == [] and session.spoken == []


def test_a_board_guess_already_answered_by_voice_is_not_answered_again(monkeypatch):
    backend, provider = Backend(), Provider()
    session = Session(provider)

    async def run():
        client, agent = agent_with(monkeypatch, backend, provider, session=session)
        session.agent = agent
        async with client:
            await speak(agent, "Source, s a u c e.")
            agent.wordle_guessed("voice")
            await agent.wordle_reaction

    asyncio.run(run())
    assert session.spoken == []


# --- the conversation after a board guess --------------------------------------------------------------------------

TURN = "/internal/agent/turn/start"


def test_the_next_turn_knows_a_guess_typed_on_the_board(tmp_path):
    file, app = build(tmp_path)
    with TestClient(app) as client:
        headers, first = begin(client, file)
        client.post(
            "/internal/agent/turn/finalize",
            headers=headers,
            json={"turn_id": first, "text": "Ready.", "status": "completed"},
        )
        client.post("/v1/wordle/guesses", json={"guess": "slate", "request_id": "typed-1"})
        stored = guess_result(client.post("/internal/agent/wordle/latest", headers=headers).json())
        assert stored is not None
        note = application_note(stored, "typed")
        typed = client.post(TURN, headers=headers, json={"request_id": "note-1", "text": note, "wordle_open": True})
        reply = "Nice start with SLATE: A and E green. 5 guesses left."
        client.post(
            "/internal/agent/turn/finalize",
            headers=headers,
            json={"turn_id": typed.json()["turn_id"], "text": reply, "status": "completed"},
        )
        later = client.post(
            TURN, headers=headers, json={"request_id": "m-2", "text": "How am I doing?", "wordle_open": True}
        )
        texts = [message["content"] for message in later.json()["context"]["messages"]]
    assert note in texts and reply in texts
    assert "SLATE" in note and "S gray, L gray, A green, T gray, E green" in note and "5 guesses left" in note
