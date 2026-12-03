"""Context assembly fixes (#264): retired fragments leave the history, tool results sit with their own turn, and the
model sees the spoken part of a reply the user cut off."""

import sqlite3
from contextlib import closing

from app.domain.context import ContextCandidate, compile_turn_context
from app.main import create_app
from fastapi.testclient import TestClient
from test_context_assembly import configured, seed_memories, start_turn


def history(*turns):
    return tuple(ContextCandidate(id=i, role=role, text=text, origin="history") for i, role, text in turns)


def weather(record_id, anchor, created_at):
    return ContextCandidate(
        id=record_id,
        role="tool",
        text='{"city":"Cairo"}',
        origin="tool",
        source="get_current_weather",
        created_at=created_at,
        anchor=anchor,
    )


def ids(compiled):
    return list(compiled.included_ids)


def test_a_tool_result_follows_its_own_user_message_and_keeps_its_place():
    turns = history(
        ("u1", "user", "Is it hot in Cairo?"),
        ("a1", "assistant", "31 degrees. Shall I check Kuwait City?"),
        ("u2", "user", "Kuwait City please."),
        ("a2", "assistant", "35 degrees."),
    )
    tools = (weather("t2", "u2", "2026-12-01T00:00:03"), weather("t1", "u1", "2026-12-01T00:00:01"))
    current = ContextCandidate(id="now", role="user", text="Thanks", origin="history")
    compiled = compile_turn_context(
        revision=1, instructions="Rules", history=turns, tool_results=tools, current_turn=current
    )
    assert ids(compiled) == ["system", "u1", "t1", "a1", "u2", "t2", "a2", "now"]
    # One more exchange later, everything before it is byte-identical: nothing moved.
    later = compile_turn_context(
        revision=1,
        instructions="Rules",
        history=(*turns, *history(("now", "user", "Thanks"), ("a3", "assistant", "Welcome."))),
        tool_results=tools,
        current_turn=ContextCandidate(id="next", role="user", text="Bye", origin="history"),
    )
    assert list(later.messages[: len(compiled.messages) - 1]) == list(compiled.messages[:-1])


def test_a_tool_result_whose_turn_left_the_window_leads_the_history_in_order():
    turns = history(("u3", "user", "Hello"), ("a3", "assistant", "Hi"))
    tools = (
        weather("t2", "u2", "2026-12-01T00:00:02"),
        weather("t1", "u1", "2026-12-01T00:00:01"),
        weather("t0", None, "2026-12-01T00:00:00"),
    )
    memory = (ContextCandidate(id="m1", role="memory", text="I like tea", origin="memory"),)
    compiled = compile_turn_context(
        revision=1, instructions="Rules", history=turns, memories=memory, tool_results=tools
    )
    # A result with no known turn (a caller that does not say) follows the history, as before.
    assert ids(compiled) == ["system", "m1", "t1", "t2", "u3", "a3", "t0"]


def setup(client):
    owner = client.post("/v1/demo-session").json()["id"]
    chat = client.post("/v1/conversations").json()["id"]
    return owner, chat


def turn_start(client, headers, request_id, text):
    response = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": text})
    assert response.status_code == 200, response.text
    return response.json()


def finalize(client, headers, turn_id, text, status, **flags):
    response = client.post(
        "/internal/agent/turn/finalize",
        headers=headers,
        json={"turn_id": turn_id, "text": text, "status": status, **flags},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def status_of(file, turn_id):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT status FROM turns WHERE id=?", (turn_id,)).fetchone()[0]


def history_texts(context):
    messages = context["messages"]
    return [message["content"] for message in messages[1:-2]]


def test_a_retired_fragment_is_superseded_and_never_history_again(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        owner, chat = setup(client)
        headers, first = start_turn(client, chat, owner, file, memories=(), text="Shall we talk football?")
        finalize(client, headers, first["turn_id"], "Sure. Which club?", "completed")
        fragment = turn_start(client, headers, "fragment", "What about")
        finalize(client, headers, fragment["turn_id"], "", "failed", superseded=True)
        assert status_of(file, fragment["turn_id"]) == "superseded"
        # A plain failed reply (not a retired early turn) keeps its user turn; and the flag means nothing without
        # ``failed``.
        failed = turn_start(client, headers, "failed", "And Real Madrid?")
        finalize(client, headers, failed["turn_id"], "", "failed")
        flagged = turn_start(client, headers, "flagged", "Or Benfica?")
        finalize(client, headers, flagged["turn_id"], "Benfica is in Lisbon.", "completed", superseded=True)
        assert status_of(file, failed["turn_id"]) == "completed"
        assert status_of(file, flagged["turn_id"]) == "completed"
        current = turn_start(client, headers, "next", "What about Kuwait City?")
        texts = history_texts(current["context"])
        assert "What about" not in texts and fragment["turn_id"] not in current["context"]["included_record_ids"]
        assert texts == [
            "Shall we talk football?",
            "Sure. Which club?",
            "And Real Madrid?",
            "Or Benfica?",
            "Benfica is in Lisbon.",
        ]


def test_an_interrupted_reply_is_seen_marked_a_failed_one_is_not(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        owner, chat = setup(client)
        headers, first = start_turn(client, chat, owner, file, memories=(), text="Which club?")
        finalize(client, headers, first["turn_id"], "Do you mean Real, Portugal,", "interrupted")
        second = turn_start(client, headers, "r2", "Real Madrid.")
        finalize(client, headers, second["turn_id"], "Never spoken", "failed")
        third = turn_start(client, headers, "r3", "Hello?")
        finalize(client, headers, third["turn_id"], "", "interrupted")
        current = turn_start(client, headers, "r4", "Still there?")
        assert history_texts(current["context"]) == [
            "Which club?",
            "[interrupted] Do you mean Real, Portugal,",
            "Real Madrid.",
            "Hello?",
        ]


def test_an_interrupted_reply_is_blocked_like_any_reply_when_its_source_is_hidden(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        owner, chat = setup(client)
        headers, first = start_turn(
            client, chat, owner, file, memories=(("m-city", "I live in Paris", "active"),), text="Where do I live?"
        )
        assert "m-city" in first["context"]["included_record_ids"]
        finalize(client, headers, first["turn_id"], "You live in Par", "interrupted")
        visible = turn_start(client, headers, "r2", "Okay.")
        assert "[interrupted] You live in Par" in history_texts(visible["context"])
        seed_memories(file, chat, (), exclusions=("m-city",))
        hidden = turn_start(client, headers, "r3", "Anything else?")
        assert not any("Par" in text for text in history_texts(hidden["context"]))


def test_a_snapshot_that_named_a_fragment_before_it_was_superseded_does_not_fail_closed(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        owner, chat = setup(client)
        headers, first = start_turn(
            client, chat, owner, file, memories=(("m-tea", "I like tea", "active"),), text="Hello."
        )
        finalize(client, headers, first["turn_id"], "Hi!", "completed")
        fragment = turn_start(client, headers, "fragment", "What about")
        # The full utterance started before the fragment's close landed, so its snapshot names the fragment.
        full = turn_start(client, headers, "full", "What about the weather?")
        assert fragment["turn_id"] in full["context"]["included_record_ids"]
        finalize(client, headers, full["turn_id"], "It is sunny.", "completed")
        finalize(client, headers, fragment["turn_id"], "", "failed", superseded=True)
        # An exclusion makes provenance matter; the reply that named the fragment is still known and kept.
        seed_memories(file, chat, (("m-other", "I work at night", "active"),), exclusions=("m-other",))
        current = turn_start(client, headers, "r4", "Thanks.")
        texts = history_texts(current["context"])
        assert "It is sunny." in texts and "What about" not in texts
