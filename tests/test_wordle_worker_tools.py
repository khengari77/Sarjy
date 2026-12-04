"""Worker Wordle function tools: backend call, popup sync and failure honesty."""

import asyncio
import json
from types import SimpleNamespace

import httpx
from livekit.agents import llm
from main import SarjyAgent
from wordle_commands import is_close_request
from wordle_tools import (
    NO_GUESS_WAITING,
    POPUP_FAILED,
    WORDLE_ALREADY_OPEN,
    WORDLE_FAILED,
    WORDLE_FINISHED_NUDGE,
    WORDLE_GAME_ACTIONS,
    WORDLE_GAME_TOOLS,
    WORDLE_MODE_NUDGE,
    WORDLE_OPEN_DETAIL,
    claims_game_state,
    counts_at_once,
    extract_guess,
    has_guess_candidate,
    publish_wordle,
    read_back_letters,
    reads_back_guess,
    said_word,
    spelling_miscount,
)


def build(handler, published, active=False, finished=False):
    async def publish(action, word=None):
        published.append(action if word is None else (action, word))

    client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handler))
    agent = SarjyAgent(
        client,
        {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128},
        instructions="Authoritative instructions.",
        publish_wordle=publish,
        wordle_active=lambda: active,
        wordle_finished=lambda: finished,
    )
    return client, agent


def ctx(call_id="call-1"):
    return SimpleNamespace(function_call=SimpleNamespace(call_id=call_id))


def test_tools_are_registered_on_the_agent():
    _, agent = build(lambda request: httpx.Response(200, json={}), [])
    names = {tool.info.name for tool in agent.tools}
    assert {"play_wordle", "submit_wordle_guess", "wordle_status", "close_wordle"} <= names


def test_play_posts_the_tool_route_and_opens_the_popup():
    seen: list[tuple[str, dict]] = []
    published: list[str] = []

    def handler(request):
        if request.url.path == "/internal/agent/turn/start":
            return httpx.Response(200, json={"turn_id": "turn-1", "context": {}})
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"status": "in_progress", "ui": "open", "message": "Ready, 6 guesses left."})

    async def run():
        client, agent = build(handler, published)
        async with client:
            message = llm.ChatMessage(id="m1", role="user", content=["Can we play the daily Wordle?"])
            await agent.on_user_turn_completed(None, message)
            reply = await agent.play_wordle._func(agent, ctx())
            assert reply == "Ready, 6 guesses left."
            assert "did not say" in await agent.submit_wordle_guess._func(agent, ctx("call-2"), word="crane")
            agent.current_text = "Crane."
            await agent.submit_wordle_guess._func(agent, ctx("call-3"), word="crane")

    asyncio.run(run())
    assert [path for path, _ in seen] == ["/internal/agent/tool/wordle-play", "/internal/agent/tool/wordle-guess"]
    assert seen[1][1]["word"] == "crane" and seen[1][1]["turn_id"] == "turn-1"
    assert seen[0][1]["request_id"] != seen[1][1]["request_id"]
    assert published == ["open", "open"]


def test_backend_failure_is_reported_honestly_and_never_opens_the_popup():
    published: list[str] = []

    def handler(request):
        if request.url.path == "/internal/agent/turn/start":
            return httpx.Response(200, json={"turn_id": "turn-1", "context": {}})
        return httpx.Response(503, json={})

    async def run():
        client, agent = build(handler, published)
        async with client:
            message = llm.ChatMessage(id="m1", role="user", content=["play wordle please"])
            await agent.on_user_turn_completed(None, message)
            assert await agent.wordle_status._func(agent, ctx()) == WORDLE_FAILED

    asyncio.run(run())
    assert published == []


def test_disabled_result_does_not_touch_the_popup():
    published: list[str] = []

    def handler(request):
        if request.url.path == "/internal/agent/turn/start":
            return httpx.Response(200, json={"turn_id": "turn-1", "context": {}})
        return httpx.Response(200, json={"status": "disabled", "message": "Wordle is switched off."})

    async def run():
        client, agent = build(handler, published)
        async with client:
            await agent.on_user_turn_completed(
                None, llm.ChatMessage(id="m1", role="user", content=["let's play wordle"])
            )
            assert await agent.play_wordle._func(agent, ctx()) == "Wordle is switched off."

    asyncio.run(run())
    assert published == []


def test_publish_wordle_uses_the_sarjy_wordle_topic():
    calls: list[tuple] = []

    class Participant:
        async def publish_data(self, payload, *, reliable, topic):
            calls.append((json.loads(payload), reliable, topic))

    asyncio.run(publish_wordle(SimpleNamespace(local_participant=Participant()), "open"))
    assert calls == [({"action": "open"}, True, "sarjy.wordle")]


def test_only_whole_utterance_guesses_are_extracted():
    for text, word in (
        ("Snake.", "SNAKE"),
        ("No. My word my word is false.", "FALSE"),
        ("S N A K E.", "SNAKE"),
        ("Uh... crane.", "CRANE"),
        ("Crane. Crane.", "CRANE"),
        ("I think it's c-r-a-n-e", "CRANE"),
        # The owner's call (1 Dec): speech-to-text heard "Sauce, S A U C E" with the word as "source".
        ("Source, s a u c e.", "SAUCE"),
        ("Source. Source. S a u c e.", "SAUCE"),
        ("No, not crane, c r a n e.", "CRANE"),
        ("No, s a u c e", "SAUCE"),
        ("Is it s a u c e", "SAUCE"),
    ):
        assert extract_guess(text) == word, text
    for text in (
        "Be quick.",
        "Be quick.",
        "Is there a vowel in it?",
        "R.",
        "Fals.",
        "Where am I at in this game?",
        "Make your voice a lady",
        "",
        # Spelled letters with more than two other words, two runs, or a stray letter stay with the model.
        "I was thinking about q u i e t but not sure",
        "c r a n e c r a n e",
        "x then s a u c e",
        # Review of 052ab61: a negated or questioned spelling, or letters that are not a word, is never a guess.
        "No, not S A U C E. Source.",
        "No, that's not s a u c e",
        "Wrong, not s a u c e",
        "S a u c e is wrong.",
        "Don't use s a u c e",
        "I don't think it's s a u c e",
        "Is s a u c e valid?",
        "Is it s a u c e?",
        "my initials are j r r t k",
        "is it s a u c e or s a u t e",
    ):
        assert extract_guess(text) is None, text


def test_only_a_clean_spelling_counts_without_a_read_back():
    for text in (
        "S N A K E.",
        "uh, C R A N E",
        "I think it's c-r-a-n-e",
        "Source, s a u c e.",
        "Source. Source. S a u c e.",
    ):
        assert counts_at_once(text), text
    # A negation or a question opening around the letters is read back for a yes, and so is any spoken word.
    for text in (
        "No, not crane, c r a n e.",
        "No, s a u c e",
        "Is it s a u c e",
        "crane",
        "No, not S A U C E. Source.",
    ):
        assert not counts_at_once(text), text


def test_state_claims_are_detected():
    for text in ("N is yellow and A is green.", "You have three guesses left.", "You won!", "Out of attempts."):
        assert claims_game_state(text), text
    for text in ("Sure, give me a five-letter word.", "Tell me a joke."):
        assert not claims_game_state(text), text


def test_open_game_withdraws_play_unless_it_was_called_this_turn():
    _, agent = build(lambda request: httpx.Response(200, json={}), [], active=True)
    agent.current_turn = "t1"
    agent.current_text = "Crane."
    names = {tool.info.name for tool in agent._wordle_tools(agent.tools)}
    assert "play_wordle" not in names and "submit_wordle_guess" in names
    agent.wordle_calls.add("t1")
    assert "play_wordle" in {tool.info.name for tool in agent._wordle_tools(agent.tools)}


def test_bare_guess_is_recorded_and_spoken_without_the_model():
    seen: list[str] = []

    def handler(request):
        if request.url.path == "/internal/agent/turn/start":
            return httpx.Response(200, json={"turn_id": "turn-1", "context": {}})
        seen.append(request.url.path)
        return httpx.Response(
            200, json={"status": "in_progress", "ui": "open", "spoken": "CRANE: C gray. 5 guesses left."}
        )

    async def run():
        client, agent = build(handler, [], active=True)
        async with client:
            message = llm.ChatMessage(id="m1", role="user", content=["Crane."])
            await agent.on_user_turn_completed(None, message)
            agent.prepared["m1"] = {"turn_id": "turn-1", "context": {}}
            agent.current_turn = "turn-1"
            assert await agent._wordle_turn_speech(message) == "CRANE: C gray. 5 guesses left."
            other = llm.ChatMessage(id="m2", role="user", content=["Be quick."])
            assert await agent._wordle_turn_speech(other) is None

    asyncio.run(run())
    assert seen == ["/internal/agent/tool/wordle-guess"]


def test_closed_popup_offers_no_wordle_tool_and_never_records_a_bare_word():
    _, agent = build(lambda request: httpx.Response(200, json={}), [], active=False)
    agent.current_turn = "t1"
    names = {tool.info.name for tool in agent._wordle_tools(agent.tools)}
    assert names.isdisjoint(WORDLE_GAME_TOOLS)
    # Non-Wordle tools are untouched.
    assert {"propose_memory", "recall"} <= names
    assert {tool.info.name for tool in agent.tools} >= WORDLE_GAME_TOOLS
    message = llm.ChatMessage(id="m1", role="user", content=["false"])
    assert asyncio.run(agent._wordle_turn_speech(message)) is None


def test_close_requests_and_guess_candidates():
    for text in (
        "Close the popup.",
        "back to chat please",
        "Please close the game",
        "Hide the board.",
        # The owner's call: speech-to-text for "close Wordle".
        "Close word.",
        "Close word on",
        "close world",
        "Can you close Wordle please?",
        "I want to stop playing.",
        "I'm done.",
        "End the game.",
        "Quit.",
    ):
        assert is_close_request(text), text
    for text in ("Close the door", "I closed the popup", "Tell me a joke", "I want to stop", "Can we end the call?"):
        assert not is_close_request(text), text
    assert has_guess_candidate("I think it might be crane") and has_guess_candidate("s n a k e")
    assert not has_guess_candidate("How are you?")


def test_submit_tool_is_offered_for_every_turn_while_a_game_is_open():
    _, agent = build(lambda request: httpx.Response(200, json={}), [], active=True)
    agent.current_turn = "t9"
    agent.current_text = "Tell me a joke."
    names = {tool.info.name for tool in agent._wordle_tools(agent.tools)}
    assert "submit_wordle_guess" in names and "play_wordle" not in names
    agent.current_text = "maybe the word is crane"
    assert {tool.info.name for tool in agent._wordle_tools(agent.tools)} == names
    agent.wordle_active = lambda: False
    assert "submit_wordle_guess" not in {tool.info.name for tool in agent._wordle_tools(agent.tools)}


def test_submit_without_a_guess_in_the_utterance_is_refused():
    """A refused submit touches nothing: no backend call, no popup, no attempt, and the turn is not marked called."""
    paths: list[str] = []
    published: list[str] = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={})

    _, agent = build(handler, published, active=True)
    agent.current_turn = "t1"
    for text, word in (("Tell me a joke.", "joke"), ("I will close this later", "crane"), ("Tell me a joke.", "crane")):
        agent.current_text = text
        assert "did not say" in asyncio.run(agent.submit_wordle_guess._func(agent, ctx(), word=word))
    assert paths == [] and published == []
    assert "t1" not in agent.wordle_calls


def _guard(active: bool, reply: str, *, said: str = "", finished: bool = False, seen: list | None = None):
    """Run the prose guard over a model reply with no tool call; ``said`` is the user's utterance."""
    from livekit.agents import llm as _llm

    async def stream():
        yield _llm.ChatChunk(id="c", delta=_llm.ChoiceDelta(content=reply))

    def handler(request):
        if seen is not None:
            seen.append((request.url.path, json.loads(request.content)))
        if request.url.path.endswith("wordle-guess"):
            word = json.loads(request.content)["word"]
            if json.loads(request.content)["confirm"]:
                spoken = f"{', '.join(word)}. Is that your guess?"
                return httpx.Response(
                    200, json={"status": "confirm", "ui": "confirm_guess", "word": word, "spoken": spoken}
                )
            return httpx.Response(200, json={"status": "in_progress", "ui": "open", "spoken": f"{word}: S green."})
        return httpx.Response(200, json={"spoken": "Real board."})

    async def run():
        _, agent = build(handler, [], active=active, finished=finished)
        agent.current_turn = "turn-1"
        agent.current_text = said
        return "".join([c.delta.content or "" async for c in agent._guard_wordle_prose(stream())])

    return asyncio.run(run())


def test_prose_guard_only_applies_while_a_game_is_open():
    # Open game: a claimed state is replaced by the server's real status.
    assert _guard(True, "You got it in three tries, the tiles are green.") == "Real board."
    # Game closed (even though Wordle was used earlier in the call): ordinary replies pass through untouched.
    assert _guard(False, "Grass is green, and it took me three tries.") == "Grass is green, and it took me three tries."


def test_read_back_prose_becomes_the_real_submit_or_the_nudge():
    """The owner's call: the model wrote "S, A, U, C, E. Is that your guess?" itself, so the next yes had nothing."""
    read_back = "S, A, U, C, E. Is that your guess?"
    assert reads_back_guess(read_back) and read_back_letters(read_back) == "SAUCE"
    assert reads_back_guess("Is SAUCE your guess?") and not reads_back_guess("I can't give hints about letters.")
    # The letters the model read back go to the real submit, always for a yes: the model only asked, so nothing is
    # recorded until the user confirms (the server speaks the same read-back and the client arms it).
    seen: list = []
    said = "Sauce, I mean the sauce you eat, s a u c e"
    assert _guard(True, read_back, said=said, seen=seen) == read_back
    assert [(path, body["word"], body["confirm"]) for path, body in seen] == [
        ("/internal/agent/tool/wordle-guess", "SAUCE", True)
    ]
    # Review of 052ab61: the user asked between two spellings; the model's pick is only read back, never recorded.
    seen.clear()
    saute = "S, A, U, T, E. Is that your guess?"
    assert _guard(True, saute, said="is it s a u c e or s a u t e", seen=seen) == saute
    assert [(body["word"], body["confirm"]) for _, body in seen] == [("SAUTE", True)]
    # Letters the user never said are refused by the submit guard: nothing is recorded and the nudge is spoken.
    seen.clear()
    assert _guard(True, read_back, said="Is there an S in it?", seen=seen) == WORDLE_MODE_NUDGE
    assert seen == []
    # A bare confirmation question with no letters is never spoken either.
    assert _guard(True, "Is that your guess?", said="Hmm.") == WORDLE_MODE_NUDGE
    assert _guard(True, read_back, said="Hmm.", finished=True) == WORDLE_FINISHED_NUDGE


def test_a_finished_game_never_asks_for_another_guess():
    assert _guard(True, WORDLE_MODE_NUDGE, said="What now?", finished=True) == WORDLE_FINISHED_NUDGE
    assert _guard(True, WORDLE_MODE_NUDGE, said="What now?") == WORDLE_MODE_NUDGE
    assert _guard(True, "I can't give hints.", said="Any hint?", finished=True) == "I can't give hints."


def test_reset_tool_asks_for_confirmation_through_the_client_and_never_resets():
    seen: list[str] = []
    published: list[str] = []

    def handler(request):
        if request.url.path == "/internal/agent/turn/start":
            return httpx.Response(200, json={"turn_id": "turn-1", "context": {}})
        seen.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "status": "confirm_required",
                "ui": "confirm_reset",
                "spoken": "Reset today's game? Say yes to confirm.",
                "message": "Nothing was reset.",
            },
        )

    async def run():
        client, agent = build(handler, published)
        async with client:
            await agent.on_user_turn_completed(
                None, llm.ChatMessage(id="m1", role="user", content=["Can we start Wordle over?"])
            )
            assert "reset_wordle" in {tool.info.name for tool in agent.tools}
            reply = await agent.reset_wordle._func(agent, ctx())
            assert reply == "Nothing was reset."
            assert agent.wordle_spoken["turn-1"] == ["Reset today's game? Say yes to confirm."]

    asyncio.run(run())
    assert seen == ["/internal/agent/tool/wordle-reset"] and published == ["confirm_reset"]


def test_turn_start_reports_the_popup_state():
    bodies: list[dict] = []

    def handler(request):
        if request.url.path == "/internal/agent/turn/start":
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"turn_id": f"turn-{len(bodies)}", "context": {}})
        return httpx.Response(200, json={})

    async def run():
        state = {"open": False}
        client, agent = build(handler, [])
        agent.wordle_active = lambda: state["open"]
        async with client:
            await agent.on_user_turn_completed(None, llm.ChatMessage(id="m1", role="user", content=["Hi there."]))
            state["open"] = True
            await agent.on_user_turn_completed(None, llm.ChatMessage(id="m2", role="user", content=["Crane."]))

    asyncio.run(run())
    assert [body["wordle_open"] for body in bodies] == [False, True]


def test_jev_wordle_open_command_runs_the_real_play_for_the_answered_turn():
    seen: list[tuple[str, dict]] = []
    published: list[str] = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        if request.url.path.endswith("wordle-status"):
            return httpx.Response(200, json={"status": "in_progress", "spoken": "Two guesses so far, four left."})
        return httpx.Response(200, json={"status": "in_progress", "ui": "open", "spoken": "Today's Wordle is open."})

    command = {"detail": WORDLE_OPEN_DETAIL, "kind": "unsupported", "spoken": 'Say "play Wordle".'}

    async def run():
        client, agent = build(handler, published)
        async with client:
            # A later utterance has already moved current_turn; the play belongs to turn A.
            agent.current_turn = "turn-B"
            assert await agent._command_speech(command, "turn-A") == "Today's Wordle is open."
            assert "turn-B" not in agent.wordle_spoken
            # Already open: the board is read back instead of telling the user to open it.
            agent.wordle_active = lambda: True
            assert await agent._command_speech(command, "turn-C") == "Two guesses so far, four left."

    asyncio.run(run())
    assert [path for path, _ in seen] == ["/internal/agent/tool/wordle-play", "/internal/agent/tool/wordle-status"]
    assert seen[0][1]["turn_id"] == "turn-A" and seen[1][1]["turn_id"] == "turn-C"
    assert published == ["open"]


def test_already_open_falls_back_to_an_honest_line_when_the_board_cannot_be_read():
    def handler(request):
        return httpx.Response(503)

    command = {"detail": WORDLE_OPEN_DETAIL, "kind": "unsupported", "spoken": 'Say "play Wordle".'}

    async def run():
        client, agent = build(handler, [], active=True)
        async with client:
            return await agent._command_speech(command, "turn-1")

    assert asyncio.run(run()) == WORDLE_ALREADY_OPEN


def test_a_failed_popup_update_is_spoken_not_hidden():
    async def failing_publish(_action):
        raise RuntimeError("data channel closed")

    def handler(request):
        return httpx.Response(200, json={"status": "in_progress", "ui": "open", "spoken": "Today's Wordle is open."})

    async def run():
        client, agent = build(handler, [])
        agent.publish_wordle = failing_publish
        async with client:
            return await agent._wordle_direct("wordle-play", turn="turn-1")

    assert asyncio.run(run()) == f"Today's Wordle is open. {POPUP_FAILED}"


def test_worker_and_api_agree_on_the_wordle_open_detail():
    from app.domain.ui_routing import WORDLE_OPEN_DETAIL as API_DETAIL

    assert WORDLE_OPEN_DETAIL == API_DETAIL


def test_spoken_words_are_read_back_but_spelled_letters_count_at_once():
    bodies: list[dict] = []
    published: list = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if body.get("confirm"):
            return httpx.Response(
                200,
                json={
                    "status": "confirm",
                    "ui": "confirm_guess",
                    "word": body["word"],
                    "spoken": "C, R, A, N, E. Is that your guess?",
                },
            )
        return httpx.Response(200, json={"status": "in_progress", "ui": "refresh", "spoken": "CRANE: C gray. 5 left."})

    async def run():
        client, agent = build(handler, published, active=True)
        async with client:
            agent.current_turn, agent.current_text = "turn-1", "crane"
            spoken = await agent._wordle_turn_speech(llm.ChatMessage(id="m1", role="user", content=["crane"]))
            assert spoken == "C, R, A, N, E. Is that your guess?"
            agent.current_turn, agent.current_text = "turn-2", "C R A N E"
            spoken = await agent._wordle_turn_speech(llm.ChatMessage(id="m2", role="user", content=["C R A N E"]))
            assert spoken == "CRANE: C gray. 5 left."

    asyncio.run(run())
    assert [body["confirm"] for body in bodies] == [True, False]
    # The popup is asked to await a yes for exactly that word; a recorded guess just refreshes it.
    assert published == [("confirm_guess", "CRANE"), "refresh"]


def test_a_letter_heard_twice_is_read_back_and_a_miscount_is_named_never_silent():
    # Owner, 3 Dec: spelling "g r e a t" continuously was transcribed "G g r e a t." and nothing answered.
    bodies: list[dict] = []
    published: list = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(
            200,
            json={
                "status": "confirm",
                "ui": "confirm_guess",
                "word": body["word"],
                "spoken": "G, R, E, A, T. Is that your guess?",
            },
        )

    async def say(agent, turn, text):
        agent.current_turn, agent.current_text = turn, text
        return await agent._wordle_turn_speech(llm.ChatMessage(id=turn, role="user", content=[text]))

    async def run():
        client, agent = build(handler, published, active=True)
        async with client:
            assert await say(agent, "t1", "G g r e a t.") == "G, R, E, A, T. Is that your guess?"
            # Ambiguous (SPEED either way round) or the wrong count: say what was heard, record nothing.
            assert await say(agent, "t2", "s s p e e d") == (
                "I heard 6 letters: S, S, P, E, E, D. Please spell five letters."
            )
            assert await say(agent, "t3", "g r e a") == "I heard 4 letters: G, R, E, A. Please spell five letters."

    asyncio.run(run())
    # The repaired spelling is only read back (confirm), never counted at once; the miscounts send nothing.
    assert [(body["word"], body["confirm"]) for body in bodies] == [("GREAT", True)]
    assert published == [("confirm_guess", "GREAT")]


def test_an_everyday_word_is_read_back_and_spelled_counts_at_once():
    # Owner, 3 Dec: no list of "everyday words that are never guesses". A spoken word is always read back for a
    # yes, so "Great." when it was not a guess is simply answered "no"; GREAT spelled counts at once.
    bodies: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if body.get("confirm"):
            return httpx.Response(
                200,
                json={
                    "status": "confirm",
                    "ui": "confirm_guess",
                    "word": "GREAT",
                    "spoken": "G, R, E, A, T. Is that your guess?",
                },
            )
        return httpx.Response(200, json={"status": "in_progress", "ui": "refresh", "spoken": "GREAT: G gray. 5 left."})

    async def run():
        client, agent = build(handler, [], active=True)
        async with client:
            agent.current_turn, agent.current_text = "t1", "g r e a t"
            spelled = await agent._wordle_turn_speech(llm.ChatMessage(id="t1", role="user", content=["g r e a t"]))
            agent.current_turn, agent.current_text = "t2", "Great."
            said = await agent._wordle_turn_speech(llm.ChatMessage(id="t2", role="user", content=["Great."]))
            return spelled, said

    spelled, said = asyncio.run(run())
    assert spelled == "GREAT: G gray. 5 left."
    assert said == "G, R, E, A, T. Is that your guess?"
    assert [(body["word"], body["confirm"]) for body in bodies] == [("GREAT", False), ("GREAT", True)]


def test_spelling_parser_repairs_only_one_unambiguous_doubled_letter():
    assert extract_guess("G g r e a t.") == "GREAT" and not counts_at_once("G g r e a t.")
    assert extract_guess("c r r a n e") == "CRANE"
    assert extract_guess("s s p e e d") is None  # SPEED or SSPED? not guessed at
    assert extract_guess("g r e a t s") is None  # six different letters: no repair
    assert spelling_miscount("c r a n e") is None and spelling_miscount("I owe you a tea") is None
    assert spelling_miscount("g r e a t s") == ["G", "R", "E", "A", "T", "S"]


def test_embedded_guess_tool_confirms_unless_the_user_spelled_it():
    bodies: list[dict] = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200, json={"status": "confirm", "word": "CRANE", "spoken": "C, R, A, N, E. Is that your guess?"}
        )

    async def run():
        client, agent = build(handler, [], active=True)
        async with client:
            agent.current_turn = "t1"
            agent.current_text = "I think it might be crane"
            await agent.submit_wordle_guess._func(agent, ctx("c1"), word="crane")
            agent.current_text = "I think it's c r a n e"
            await agent.submit_wordle_guess._func(agent, ctx("c2"), word="crane")

    asyncio.run(run())
    assert [body["confirm"] for body in bodies] == [True, False]


def test_wordle_mode_offers_only_the_game_tools():
    _, agent = build(lambda request: httpx.Response(200, json={}), [], active=True)
    agent.current_turn = "t1"
    names = {tool.info.name for tool in agent._wordle_tools(agent.tools)}
    assert names == WORDLE_GAME_TOOLS - {"play_wordle"}


def test_wordle_mode_answers_a_stray_yes_and_leaves_the_rest_to_the_model():
    _, agent = build(lambda request: httpx.Response(200, json={}), [], active=True)
    # The owner's call: "Yes." after a read-back the model made up got the generic nudge.
    yes = llm.ChatMessage(id="m0", role="user", content=["Yes."])
    assert agent._fixed_reply(yes, "t0") == NO_GUESS_WAITING
    assert agent._fixed_reply(llm.ChatMessage(id="m9", role="user", content=["No."]), "t9") == NO_GUESS_WAITING
    # Questions and other requests reach the model in Wordle mode (it has close_wordle), not a fixed line.
    for index, text in enumerate(
        ("What's the weather in Tripoli?", "Is there a vowel in it?", "I want to stop", "Can we end the call?", "Stop.")
    ):
        assert agent._fixed_reply(llm.ChatMessage(id=f"q{index}", role="user", content=[text]), f"q{index}") is None
    embedded = llm.ChatMessage(id="m2", role="user", content=["I think the word might be crane"])
    assert agent._fixed_reply(embedded, "t2") is None
    # The answer to a consent question asked before the game is spoken, not answered with a game line.
    agent.memory_outcome = "save"
    assert agent._fixed_reply(yes, "t3") is None
    agent.memory_outcome = None
    agent.wordle_active = lambda: False
    assert agent._fixed_reply(yes, "t4") is None


def test_a_finished_game_offers_to_close_instead_of_asking_for_a_guess():
    _, agent = build(lambda request: httpx.Response(200, json={}), [], active=True, finished=True)
    assert agent._fixed_reply(llm.ChatMessage(id="m1", role="user", content=["Yes."]), "t1") == WORDLE_FINISHED_NUDGE
    assert "guess" not in WORDLE_FINISHED_NUDGE and "close Wordle" in WORDLE_FINISHED_NUDGE


def test_wordle_mode_closes_on_the_owner_close_phrases_without_the_model():
    paths: list[str] = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"status": "closed", "ui": "close", "spoken": "Closing Wordle."})

    async def run():
        client, agent = build(handler, [], active=True)
        async with client:
            for index, text in enumerate(("Close word.", "Close word on")):
                agent.current_turn = f"t{index}"
                message = llm.ChatMessage(id=f"m{index}", role="user", content=[text])
                assert await agent._wordle_turn_speech(message) == "Closing Wordle."

    asyncio.run(run())
    assert paths == ["/internal/agent/tool/wordle-close"] * 2


def test_wordle_mode_submits_the_owner_spelled_guess_without_the_model():
    bodies: list[dict] = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "won", "ui": "open", "spoken": "You got it in 3 guesses."})

    async def run():
        client, agent = build(handler, [], active=True)
        async with client:
            agent.current_turn = "t1"
            agent.current_text = "Source, s a u c e."  # set by the turn start in a live call
            message = llm.ChatMessage(id="m1", role="user", content=[agent.current_text])
            assert await agent._wordle_turn_speech(message) == "You got it in 3 guesses."

    asyncio.run(run())
    assert [(body["word"], body["confirm"]) for body in bodies] == [("SAUCE", False)]


def test_worker_and_api_agree_on_the_wordle_mode_nudge():
    from app.domain.policy import WORDLE_MODE_NUDGE as API_NUDGE

    assert API_NUDGE["en"] == WORDLE_MODE_NUDGE


def test_a_spelled_rejection_or_question_is_never_recorded_without_a_yes():
    """Review of 052ab61: correcting a read-back echoes the letters ("No, not S A U C E, source")."""
    bodies: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        status = "confirm" if body["confirm"] else "in_progress"
        return httpx.Response(200, json={"status": status, "ui": "refresh", "spoken": f"{body['word']} {status}."})

    async def run():
        client, agent = build(handler, [], active=True)
        async with client:
            for index, text in enumerate(
                ("No, not S A U C E. Source.", "Wrong, not s a u c e", "my initials are j r r t k", "No, s a u c e")
            ):
                agent.current_turn, agent.current_text = f"t{index}", text
                await agent._wordle_turn_speech(llm.ChatMessage(id=f"m{index}", role="user", content=[text]))
            # The model may still submit letters from a question; the tool then reads them back for a yes.
            agent.current_turn, agent.current_text = "t9", "is it s a u c e or s a u t e"
            await agent.submit_wordle_guess._func(agent, ctx("c9"), word="saute")

    asyncio.run(run())
    assert [(body["word"], body["confirm"]) for body in bodies] == [("SAUCE", True), ("saute", True)]


def test_jev_game_details_run_the_matching_direct_action_only_while_the_popup_is_open():
    seen: list[str] = []

    def handler(request):
        seen.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json={"status": "in_progress", "spoken": "Two guesses so far, four left."})

    async def run(detail, active):
        published: list = []
        client, agent = build(handler, published, active=active)
        async with client:
            command = {"detail": detail, "kind": "unsupported", "spoken": "exact-phrase hint"}
            return await agent._command_speech(command, "turn-1"), published

    for detail, path in (
        ("WORDLE_STATUS", "wordle-status"),
        ("WORDLE_HISTORY", "wordle-status"),
        ("WORDLE_RESET", "wordle-reset"),
        ("WORDLE_CLOSE", "wordle-close"),
    ):
        seen.clear()
        assert asyncio.run(run(detail, True))[0] == "Two guesses so far, four left."
        assert seen == [path] and WORDLE_GAME_ACTIONS[detail] == path
        # The popup closed before the answer came back: nothing runs, the hint is spoken.
        seen.clear()
        assert asyncio.run(run(detail, False))[0] == "exact-phrase hint"
        assert seen == []


def test_jev_give_up_speaks_the_servers_hint_and_never_the_answer():
    # Owner, 3 Dec: "I give up" mid-game gets a hint ("You haven't tried A. How about Aster?"), not a reveal.
    seen: list[str] = []
    hint = "Don't give up yet. You haven't tried A. How about Aster?"

    def handler(request):
        seen.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json={"status": "hint", "ui": "open", "spoken": hint})

    async def run():
        published: list = []
        client, agent = build(handler, published, active=True)
        async with client:
            command = {"detail": "WORDLE_REVEAL", "kind": "unsupported", "spoken": "exact-phrase hint"}
            return await agent._command_speech(command, "turn-1"), published

    spoken, published = asyncio.run(run())
    assert spoken == hint
    assert seen == ["wordle-hint"]
    assert "confirm_reveal" not in published


def test_jev_reveal_falls_back_to_the_hint_when_the_question_cannot_be_armed():
    async def failing(_action, word=None):
        raise RuntimeError("data channel closed")

    async def run():
        client, agent = build(lambda request: httpx.Response(200, json={}), [], active=True)
        agent.publish_wordle = failing
        async with client:
            return await agent._command_speech(
                {"detail": "WORDLE_REVEAL", "kind": "unsupported", "spoken": "hint"}, "t"
            )

    assert asyncio.run(run()) == "hint"


def test_spoken_letters_spell_a_guess():
    # Deepgram, smart_format off: letters said one by one arrive as words.
    assert extract_guess("see are a en ee") == "CRANE" and counts_at_once("see are a en ee")
    assert extract_guess("double you a tea ee are") == "WATER"
    assert extract_guess("ess ay you see ee") == "SAUCE"
    assert extract_guess("pee el a en tea") == "PLANT"
    assert extract_guess("i see are a en ee") == "CRANE"  # the leading pronoun still drops
    assert extract_guess("Crane, see are a en ee") == "CRANE"
    # A question still asks for a read-back first.
    assert extract_guess("is it see are a en ee") == "CRANE" and not counts_at_once("is it see are a en ee")
    assert has_guess_candidate("see are a en ee") and said_word("see are a en ee", "CRANE")


def test_spoken_letter_words_outside_a_run_stay_words():
    for text in ("are you there", "why are you here", "oh I see", "you are why I play", "not see are a en ee"):
        assert extract_guess(text) is None, text
    assert not said_word("are you there", "CRANE")


def test_random_rounds_open_the_daily_by_name_and_another_word_in_the_game():
    from wordle_tools import WORDLE_FINISHED_ROUNDS_NUDGE, WORDLE_OPEN_DAILY_DETAIL

    seen: list[dict] = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "in_progress", "ui": "open", "spoken": "Here's a random Wordle."})

    async def run(detail, active):
        client, agent = build(handler, [], active=active)
        async with client:
            command = {"detail": detail, "kind": "unsupported", "spoken": "exact-phrase hint"}
            return await agent._command_speech(command, "turn-1")

    # Today's puzzle by name is played even with a game already open (it may be a random round).
    assert asyncio.run(run(WORDLE_OPEN_DAILY_DETAIL, True)) == "Here's a random Wordle."
    assert asyncio.run(run("WORDLE_ANOTHER", True)) == "Here's a random Wordle."
    assert [body["mode"] for body in seen] == ["daily", "new"]
    seen.clear()
    assert asyncio.run(run("WORDLE_ANOTHER", False)) == "exact-phrase hint" and seen == []

    _, agent = build(lambda request: httpx.Response(200, json={}), [], active=True, finished=True)
    agent.wordle_rounds = True
    assert agent._fixed_reply(llm.ChatMessage(id="m1", role="user", content=["Yes."]), "t1") == (
        WORDLE_FINISHED_ROUNDS_NUDGE
    )


def test_worker_and_api_agree_on_the_round_details():
    from app.domain.ui_routing import WORDLE_GAME_DETAILS
    from app.domain.ui_routing import WORDLE_OPEN_DAILY_DETAIL as API_DAILY
    from wordle_tools import WORDLE_OPEN_DAILY_DETAIL

    assert WORDLE_OPEN_DAILY_DETAIL == API_DAILY
    assert set(WORDLE_GAME_DETAILS.values()) <= set(WORDLE_GAME_ACTIONS)
