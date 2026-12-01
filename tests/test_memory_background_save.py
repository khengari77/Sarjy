"""Automatic saves finished after the reply: the propose tool answers ``saving`` and ``memory/save`` commits (#264)."""

from app.domain.memory_capture import parse_capture
from app.services.memory_capture import proposal_for_capture
from test_memory_auto import active_contents, operations, propose_tool, session_identity
from test_memory_capture import turn
from test_memory_mode_routes import set_mode, started

PROPOSE = "/internal/agent/tool/memory-propose"
SAVE = "/internal/agent/memory/save"


def propose_in_background(client, headers, fact, request_id, turn_id):
    return client.post(
        PROPOSE,
        headers=headers,
        json={"turn_id": turn_id, "request_id": request_id, "fact": fact, "background_save": True},
    ).json()


def save(client, headers, token):
    return client.post(SAVE, headers=headers, json={"token": token})


def test_the_tool_answers_saving_and_writes_nothing_until_the_commit(tmp_path):
    cm, client, file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
        body = propose_in_background(client, headers, "I live in Benghazi", "p1", turn_id)
        assert body["status"] == "saving" and body["token"] and body["spoken"] == "Got it, saving that now."
        assert "do not claim it was saved" in body["message"].lower()
        assert active_contents(file) == [] and operations(file) == []

        committed = save(client, headers, body["token"])
        assert committed.status_code == 200, committed.text
        result = committed.json()
        assert result["status"] == "saved" and result["change"]["label"].startswith("Remembered:")
        assert active_contents(file) == ["I live in Benghazi"]
        assert operations(file) == [("memory_auto_save", "applied")]

        # A retried commit (worker retry or replayed tool answer) returns the same change and writes once.
        again = save(client, headers, body["token"])
        assert again.status_code == 200 and again.json().get("change") == result["change"], again.json()
        assert active_contents(file) == ["I live in Benghazi"] and len(operations(file)) == 1
        # The tool call replayed by its request id is the same answer.
        assert propose_in_background(client, headers, "I live in Benghazi", "p1", turn_id) == body
    finally:
        cm.__exit__(None, None, None)


def test_without_the_flag_the_tool_still_saves_before_answering(tmp_path):
    cm, client, file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
        body = propose_tool(client, headers, "I live in Benghazi", "p1", turn_id)
        assert body["status"] == "saved" and active_contents(file) == ["I live in Benghazi"]
    finally:
        cm.__exit__(None, None, None)


def test_facts_that_need_consent_are_still_proposed_with_the_flag(tmp_path):
    # Ask mode, a health detail, and a fact that contradicts a saved one: each comes back as a proposal, unsaved.
    cases = (("ask", None, "I live in Benghazi"), ("auto", None, "I take metformin every day"))
    for mode, earlier, fact in (*cases, ("auto", "I live in Cairo", "I live in Benghazi")):
        sub = tmp_path / f"{mode}-{fact[:8]}-{bool(earlier)}"
        sub.mkdir()
        cm, client, file, headers = started(sub, mode)
        try:
            turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
            if earlier:
                first = propose_in_background(client, headers, earlier, "p0", turn_id)
                assert save(client, headers, first["token"]).json()["status"] == "saved"
            before = active_contents(file)
            body = propose_in_background(client, headers, fact, "p1", turn_id)
            assert body["status"] == "proposed" and body["proposal"]["token"], (mode, fact)
            assert "token" not in body and active_contents(file) == before
        finally:
            cm.__exit__(None, None, None)


def test_the_commit_checks_again_and_saves_nothing_once_the_mode_changed(tmp_path):
    for mode, expected in (("off", "MEMORY_OFF"), ("ask", "MEMORY_NEEDS_CONSENT")):
        sub = tmp_path / mode
        sub.mkdir()
        cm, client, file, headers = started(sub, "auto")
        try:
            turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
            body = propose_in_background(client, headers, "I live in Benghazi", "p1", turn_id)
            assert body["status"] == "saving"
            owner, _ = session_identity(file)
            set_mode(file, owner, mode)

            committed = save(client, headers, body["token"])
            assert committed.status_code == 200, committed.text
            assert committed.json()["status"] == "rejected" and committed.json()["error"] == expected
            assert active_contents(file) == [] and operations(file) == []
        finally:
            cm.__exit__(None, None, None)


def test_the_commit_refuses_a_token_it_did_not_sign_for_this_conversation(tmp_path):
    cm, client, file, headers = started(tmp_path, "auto")
    try:
        turn(client, headers, "hello there", "t1")
        refused = save(client, headers, "not-a-signed-token")
        assert 400 <= refused.status_code < 500, refused.text
        assert active_contents(file) == [] and operations(file) == []
    finally:
        cm.__exit__(None, None, None)


def test_the_commit_refuses_a_token_signed_for_another_conversation(tmp_path):
    cm, client, file, headers = started(tmp_path, "auto")
    try:
        started_turn = turn(client, headers, "hello there", "t1").json()
        owner_id, _ = session_identity(file)
        other_chat = client.post("/v1/conversations").json()["id"]
        capture = parse_capture("I live in Benghazi")
        foreign = proposal_for_capture(
            capture,
            owner_id=owner_id,
            conversation_id=other_chat,
            source_turn_id=started_turn["turn_id"],
            secret="proposal-secret",
        )
        refused = save(client, headers, foreign["token"])
        assert 400 <= refused.status_code < 500, refused.text
        assert active_contents(file) == [] and operations(file) == []
    finally:
        cm.__exit__(None, None, None)


def test_an_already_saved_fact_carries_a_fixed_line_to_speak(tmp_path):
    cm, client, file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
        first = propose_in_background(client, headers, "I live in Benghazi", "p1", turn_id)
        assert save(client, headers, first["token"]).json()["status"] == "saved"
        again = propose_in_background(client, headers, "I live in Benghazi", "p2", turn_id)
        assert again["status"] == "rejected" and again["error"] == "MEMORY_ALREADY_SAVED"
        assert again["spoken"] == "That's already saved."
        assert "already saved" in again["message"].lower()
    finally:
        cm.__exit__(None, None, None)
