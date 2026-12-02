"""Call controls: "we" / "let's" / "can we" exact phrases act at once; a Jev-heard one asks first (owner, 1 Dec).

On a real call "Can we end the call here?" reached the model, which said "we can wrap up here" and left the call
running. Exact phrasings now end it immediately. When only Jev hears the request, the application asks ("End the
call?") and acts only on the very next "yes"; anything else drops the question.
"""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import app.services.call_confirmations as call_confirmations
import pytest
from app.config import Settings
from app.domain.commands import parse_call_confirmation, parse_exact_command
from app.domain.contracts import EndCall, MuteMicrophone, NewConversation
from app.domain.ui_routing import UiAnswer, UiClassification
from app.main import create_app
from fastapi.testclient import TestClient

# Exact grammar --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("Can we end the call here?", EndCall()),  # the owner's own words
        ("we end the call now", EndCall()),
        ("Let's end the call.", EndCall()),
        ("Let’s end the call.", EndCall()),
        ("lets end this call", EndCall()),
        ("let us end the call", EndCall()),
        ("Could we end the call?", EndCall()),
        ("let's wrap up the call", EndCall()),
        ("Okay, let's just hang up.", EndCall()),
        ("end the call here", EndCall()),
        ("let's start a new chat", NewConversation()),
        ("can we start a new conversation now?", NewConversation()),
        ("we mute the mic", MuteMicrophone()),
    ],
)
def test_call_controls_accept_we_and_lets_lead_ins_as_exact_phrases(text, action):
    assert parse_exact_command(text) == action


@pytest.mark.parametrize(
    "text",
    [
        "goodbye",
        "bye",
        "end",
        "stop",
        "end the conversation",
        "let's end the conversation",
        "can we end",
        "let's stop",
        "let's say goodbye",
        "we can't end the call",
        "how can we end the call",
        "can we end the call with the client",
        "let's start over",
        "can we talk about a new chat app",
        # Lead-ins are for call controls only.
        "let's switch to dark mode",
        "can we hide captions",
        "let's show my memories",
    ],
)
def test_lead_ins_never_turn_other_speech_into_a_command(text):
    assert parse_exact_command(text) is None


@pytest.mark.parametrize(
    ("text", "asked", "expected"),
    [
        ("Yes.", None, True),
        ("yeah", EndCall(), True),
        ("Yes please!", EndCall(), True),
        ("go ahead", MuteMicrophone(), True),
        ("Yes, end the call.", EndCall(), True),
        ("yes start a new chat", NewConversation(), True),
        ("No.", EndCall(), False),
        ("never mind", EndCall(), False),
        # A different control named in the answer never confirms the one asked about.
        ("Yes, mute.", EndCall(), None),
        ("Yes, mute.", None, True),
        # "exclude it" answers a memory question only.
        ("exclude it", EndCall(), None),
        ("yes I think so but tell me a joke first", EndCall(), None),
        ("tell me a joke", EndCall(), None),
    ],
)
def test_call_confirmation_words(text, asked, expected):
    assert parse_call_confirmation(text, asked=asked) is expected


# The ask-first flow through the worker's /command ----------------------------------------------------------------


def classified(family, route="ui_command"):
    def answer(choice):
        return UiAnswer(choice=choice, probability=0.97)

    return UiClassification(
        route=answer(route),
        family=answer(family),
        theme=answer("none"),
        captions=answer("none"),
        speed=answer("none"),
        voice=answer("none"),
        memory_op=answer("none"),
        memory_mode=answer("none"),
    )


class ScriptedClassifier:
    """Jev's answer per utterance; anything unscripted is conversation."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    async def classify(self, *, request_id, instruction):
        self.calls.append(instruction)
        return self.answers.get(instruction, classified("none", route="conversation"))


ASKS = {
    "I think we're done, you can hang up now": ("end_call", "EndCall", "CONFIRM_END_CALL", "End the call?"),
    "could you give me a clean slate chat": (
        "new_conversation",
        "NewConversation",
        "CONFIRM_NEW_CONVERSATION",
        "Start a new chat?",
    ),
    "stop listening to me for a second": (
        "mute",
        "MuteMicrophone",
        "CONFIRM_MUTE",
        "Mute your microphone? You'll need to tap to unmute.",
    ),
}
EXECUTED = {
    "EndCall": "Ending the call.",
    "NewConversation": "Starting a new conversation.",
    "MuteMicrophone": "Muted. Tap the microphone to unmute.",
}
END = "I think we're done, you can hang up now"


class Call:
    """One voice session: every utterance is a stored turn, then (unless skipped) the worker's /command."""

    def __init__(self, client, file, classifier):
        self.client, self.file, self.classifier = client, file, classifier
        client.post("/v1/demo-session")
        self.conversation = client.post("/v1/conversations").json()["id"]
        with closing(sqlite3.connect(file)) as db, db:
            owner = db.execute("SELECT owner_id FROM conversations WHERE id=?", (self.conversation,)).fetchone()[0]
            db.execute(
                "INSERT INTO voice_sessions (id,conversation_id,owner_id,room_name,status,expires_at,pipeline) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    "session",
                    self.conversation,
                    owner,
                    "room",
                    "active",
                    (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                    "{}",
                ),
            )
        self.owner = owner
        self.headers = {"x-agent-secret": "test-service-secret", "x-session-id": "session", "x-room-name": "room"}
        self.count = 0

    def start(self, text):
        self.count += 1
        response = self.client.post(
            "/internal/agent/turn/start", headers=self.headers, json={"request_id": f"src-{self.count}", "text": text}
        )
        assert response.status_code == 200, response.text
        return response.json()["turn_id"]

    def command(self, turn_id):
        response = self.client.post("/internal/agent/command", headers=self.headers, json={"turn_id": turn_id})
        assert response.status_code == 200, response.text
        return response.json()["command"]

    def say(self, text):
        return self.command(self.start(text))

    def questions(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            return db.execute(
                "SELECT outcome FROM context_operations WHERE command_type='call_control_proposal' ORDER BY created_at"
            ).fetchall()


@pytest.fixture
def call(tmp_path):
    file = tmp_path / "call.db"
    classifier = ScriptedClassifier({text: classified(family) for text, (family, *_rest) in ASKS.items()})
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{file}",
        agent_service_secret="test-service-secret",
        context_proposal_secret="proposal-secret",
        _env_file=None,
    )
    with TestClient(create_app(settings, ui_classifier=classifier)) as client:
        yield Call(client, file, classifier)


def dispatched_kinds(call):
    """Call-control actions the dispatcher committed, in commit order (as ``handler_trace`` in the seam tests)."""
    with closing(sqlite3.connect(call.file)) as db, db:
        payloads = [row[0] for row in db.execute("SELECT payload FROM context_operations ORDER BY created_at")]
    kinds = [(json.loads(payload or "{}").get("result") or {}).get("kind") for payload in payloads]
    return [kind for kind in kinds if kind in EXECUTED]


@pytest.mark.parametrize("text", sorted(ASKS))
def test_a_jev_routed_call_control_asks_first_and_runs_only_on_yes(call, text):
    _family, kind, detail, question = ASKS[text]
    asked = call.say(text)
    assert asked["kind"] == "needs_confirmation"
    assert asked["detail"] == detail and asked["spoken"] == question
    # No client effect: the web runs an effect only for an executed call-control action.
    assert asked["action"] is None and asked["changed"] is False
    assert dispatched_kinds(call) == []

    confirmed = call.say("Yes.")
    assert confirmed["kind"] == "executed"
    assert confirmed["action"] == kind and confirmed["spoken"] == EXECUTED[kind]
    assert dispatched_kinds(call) == [kind]
    assert call.questions() == [("applied",)]
    # The question is spent: a later "yes" is ordinary speech again.
    assert call.say("yes") is None
    assert dispatched_kinds(call) == [kind]


def test_an_exact_phrase_still_acts_at_once_without_jev(call):
    ended = call.say("Can we end the call here?")
    assert ended["kind"] == "executed" and ended["action"] == "EndCall" and ended["spoken"] == "Ending the call."
    assert call.classifier.calls == []
    assert call.questions() == []


def test_any_other_reply_drops_the_question(call):
    assert call.say(END)["detail"] == "CONFIRM_END_CALL"
    assert call.say("Actually, tell me a joke first") is None
    assert call.questions() == [("superseded",)]
    assert call.say("Yes.") is None
    assert dispatched_kinds(call) == []


def test_no_keeps_the_call_going(call):
    call.say(END)
    declined = call.say("No.")
    assert declined["kind"] == "unchanged" and declined["detail"] == "CONFIRM_DECLINED"
    assert declined["spoken"] == "Okay, the call continues."
    assert call.say("Yes.") is None
    assert dispatched_kinds(call) == []


def test_yes_naming_another_control_does_not_confirm(call):
    call.say(END)
    # "Yes, mute" is not a yes to "End the call?": the question is dropped and the exact grammar does not match.
    assert call.say("Yes, mute.") is None
    assert dispatched_kinds(call) == []


def test_a_timed_out_question_never_fires(call, monkeypatch):
    monkeypatch.setattr(call_confirmations, "CONFIRM_TTL_SECONDS", -1)
    call.say(END)
    expired = call.say("Yes.")
    assert expired["kind"] == "unchanged" and expired["detail"] == "CONFIRM_EXPIRED"
    assert "end the call" in expired["spoken"]
    assert dispatched_kinds(call) == []


def test_only_the_very_next_user_turn_can_answer(call):
    call.say(END)
    # A Wordle guess the worker records and answers itself reaches turn/start but never /command; its stored turn
    # still moves past the question. (A client-owned exact Wordle command stores no turn; the TTL bounds that case.)
    call.start("crane")
    assert call.say("Yes.") is None
    assert dispatched_kinds(call) == []


def test_a_question_stored_after_the_user_moved_on_never_answers_a_later_yes(call):
    # Jev was slow: the user's next turn was stored before the ask turn's /command recorded "End the call?". The
    # question was never heard in time, so a "yes" two turns after the ask turn must not end the call.
    ask_turn = call.start(END)
    call.start("what's the weather in Rome")
    assert call.command(ask_turn)["detail"] == "CONFIRM_END_CALL"
    assert call.say("Yes.") is None
    assert dispatched_kinds(call) == []


def test_replays_are_idempotent(call):
    ask_turn = call.start(END)
    first = call.command(ask_turn)
    # The worker retries /command for the same turn: the same question, still armed, one row.
    assert call.command(ask_turn) == first
    assert call.questions() == [("proposed",)]
    yes_turn = call.start("Yes.")
    confirmed = call.command(yes_turn)
    assert confirmed["action"] == "EndCall"
    assert call.command(yes_turn) == confirmed
    assert dispatched_kinds(call) == ["EndCall"]


@pytest.mark.parametrize("jev_now", [None, classified("theme"), classified("none", route="conversation")])
def test_a_replayed_ask_turn_repeats_its_question_even_when_jev_would_now_answer_differently(call, jev_now):
    ask_turn = call.start(END)
    first = call.command(ask_turn)
    assert first["detail"] == "CONFIRM_END_CALL"
    # The retry lands where the early classification is gone (restart, another instance, eviction) and a fresh
    # Jev answer differs or fails. The user heard "End the call?" only if the retry repeats it.
    call.client.app.state.classification_store._entries.clear()
    if jev_now is None:

        async def failing(*, request_id, instruction):
            raise RuntimeError("jev down")

        call.classifier.classify = failing
    else:
        call.classifier.answers[END] = jev_now
    assert call.command(ask_turn) == first
    assert call.questions() == [("proposed",)]
    confirmed = call.say("Yes.")
    assert confirmed["kind"] == "executed" and confirmed["action"] == "EndCall"
    assert dispatched_kinds(call) == ["EndCall"]
    assert call.say("Yes.") is None


def test_a_replay_after_the_question_was_dropped_does_not_rearm_it(call):
    ask_turn = call.start(END)
    call.command(ask_turn)
    call.say("Actually, tell me a joke first")
    call.client.app.state.classification_store._entries.clear()
    call.classifier.answers.pop(END)
    assert call.command(ask_turn) is None
    assert call.questions() == [("superseded",)]
    assert call.say("Yes.") is None
    assert dispatched_kinds(call) == []


def seed_memory_proposal(call, op_id="op-memory"):
    with closing(sqlite3.connect(call.file)) as db, db:
        db.execute(
            "INSERT INTO context_operations (id,owner_id,conversation_id,command_type,payload,idempotency_key,"
            "outcome,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (op_id, call.owner, call.conversation, "exclude_proposal", "{}", f"key-{op_id}", "proposed", "2026-01-01"),
        )


def outcome(call, op_id):
    with closing(sqlite3.connect(call.file)) as db, db:
        return db.execute("SELECT outcome FROM context_operations WHERE id=?", (op_id,)).fetchone()[0]


def test_a_call_question_retires_a_pending_memory_proposal_so_yes_ends_the_call(call):
    seed_memory_proposal(call)
    call.say(END)
    assert outcome(call, "op-memory") == "superseded"
    confirmed = call.say("Yes.")
    assert confirmed["action"] == "EndCall"
    assert outcome(call, "op-memory") == "superseded", "the yes never reached the memory proposal"


def test_a_memory_proposal_asked_after_the_call_question_owns_the_next_yes(call):
    call.say(END)
    call.say("Actually, tell me a joke first")  # retires the call question
    seed_memory_proposal(call)
    answered = call.say("Yes.")
    # The memory consent path answered (this seeded proposal has no token, so it is refused as stale).
    assert answered["detail"] == "PROPOSAL_INVALID"
    assert dispatched_kinds(call) == []


def test_the_transcript_adapter_asks_first_too(tmp_path):
    classifier = ScriptedClassifier({END: classified("end_call")})
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/adapter.db", _env_file=None)
    with TestClient(create_app(settings, ui_classifier=classifier)) as client:
        client.post("/v1/demo-session")
        conversation = client.post("/v1/conversations").json()["id"]

        def say(text, request):
            body = {
                "conversation_id": conversation,
                "request_id": request,
                "expected_revision": 0,
                "source": "transcript",
                "transcript": text,
            }
            return client.post("/v1/actions", json=body).json()

        assert say(END, "r1")["result"]["detail"] == "CONFIRM_END_CALL"
        assert say("yes", "r2")["result"]["action"] == "EndCall"
