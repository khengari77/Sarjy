"""Teach-me mode (LESSONS_ENABLED): the lesson domain, the start tool, the turn prompt, the tracker and the stop command."""

import json
import sqlite3
from contextlib import closing

import app.services.lessons as lessons_service
import pytest
from app.domain.lessons import (
    ENDED_SPOKEN,
    LESSON_RULE,
    STARTED_NOTE,
    clean_topic,
    lesson_block,
    next_done,
    parse_lesson_map,
    parse_lesson_stop,
)
from app.domain.ui_routing import (
    LESSON_QUESTION,
    UiAnswer,
    UiClassification,
    build_ui_request,
    lesson_stop_heard,
    parse_ui_response,
)
from app.infrastructure.database import Turn
from app.services.lessons import turn_in_lesson
from fastapi.testclient import TestClient
from test_context_assembly import start_turn
from test_context_workflow import FakeEmbedder, configured, create_app, real_create_app

MAP = {
    "goal": "Understand how espresso is made",
    "steps": [
        {"title": "Fine grounds", "point": "Espresso uses finely ground coffee.", "check": "Why so fine?"},
        {"title": "Pressure", "point": "Pressure pushes water through fast.", "check": "What does pressure do?"},
        {"title": "Crema", "point": "Oils and gas form the crema.", "check": "What makes crema?"},
        {"title": "Balance", "point": "Grind, dose and time decide the taste.", "check": "What makes it sour?"},
    ],
}


# --- domain -------------------------------------------------------------------------------------------------------


def test_a_valid_map_parses_and_anything_else_is_no_map():
    plan = parse_lesson_map(json.dumps(MAP))
    assert plan is not None and [step.title for step in plan.steps] == ["Fine grounds", "Pressure", "Crema", "Balance"]
    assert plan.as_json() == MAP
    assert parse_lesson_map("not json") is None
    assert parse_lesson_map(json.dumps({**MAP, "steps": MAP["steps"][:3]})) is None
    assert parse_lesson_map(json.dumps({**MAP, "steps": MAP["steps"] * 2})) is None
    assert parse_lesson_map(json.dumps({**MAP, "steps": [{**MAP["steps"][0], "check": ""}, *MAP["steps"][1:]]})) is None
    assert parse_lesson_map(None) is None


@pytest.mark.parametrize(
    "answer,expected",
    [
        ('{"done": 2, "result": "passed"}', 2),
        ('{"done": 3, "result": "passed"}', 3),
        ('{"done": 9, "result": "passed"}', 4),
        ('{"done": 0, "result": "passed"}', 1),
        ('{"done": 3, "result": "missed"}', 1),
        ('{"done": 3, "result": "none"}', 1),
        ('{"done": true, "result": "passed"}', 1),
        ('{"result": "passed"}', 1),
        ("garbage", 1),
        (None, 1),
    ],
)
def test_the_tracker_only_moves_forward_on_a_right_answer_and_never_past_the_end(answer, expected):
    assert next_done(answer, total=4, done=1) == expected


def test_the_block_plans_teaches_and_finishes():
    plan = parse_lesson_map(json.dumps(MAP))
    assert "still being planned" in lesson_block("espresso", None, 0)
    teaching = lesson_block("espresso", plan, 1)
    assert "1. Fine grounds: Espresso uses finely ground coffee. (done)" in teaching
    assert "2. Pressure: Pressure pushes water through fast. 3." in teaching
    assert "Current step: 2 of 4" in teaching
    assert "Every step is done" in lesson_block("espresso", plan, 4)


@pytest.mark.parametrize(
    "text", ["Stop the lesson.", "Okay, can we stop the lesson please?", "let's stop here", "That's enough for now!"]
)
def test_stop_rows(text):
    assert parse_lesson_stop(text)


@pytest.mark.parametrize("text", ["stop", "stop, that's wrong", "stop talking", "what is a lesson plan"])
def test_not_stop_rows(text):
    assert not parse_lesson_stop(text)


def test_topics_are_one_bounded_line():
    assert clean_topic("  how\nespresso works. ") == "how espresso works"
    assert clean_topic("   ") is None
    assert len(clean_topic("x" * 500)) == 120


# --- Jev ----------------------------------------------------------------------------------------------------------


def test_the_jev_request_asks_the_lesson_question_only_during_a_lesson():
    assert build_ui_request("ok", lesson_active=False) == build_ui_request("ok")
    assert "lesson" not in build_ui_request("ok")["questions"]
    assert build_ui_request("ok", lesson_active=True)["questions"]["lesson"] == LESSON_QUESTION


def _answers(lesson=None):
    names = ("route", "family", "theme", "captions", "speed", "voice", "memory_op", "memory_mode", "answer")
    choices = {
        "route": "conversation",
        "family": "none",
        "theme": "none",
        "captions": "none",
        "speed": "none",
        "voice": "none",
        "memory_op": "none",
        "memory_mode": "none",
        "answer": "other",
    }
    answers = {name: {"type": "choice", "choice": choices[name], "confidence": 0.9} for name in names}
    if lesson is not None:
        answers["lesson"] = {"type": "choice", "choice": lesson[0], "confidence": lesson[1]}
    return {"model": build_ui_request("x")["model"], "answers": answers}


def test_the_lesson_answer_is_required_when_asked_and_stops_only_when_confident():
    assert parse_ui_response(_answers(), lesson_active=True) is None
    assert parse_ui_response(_answers(), lesson_active=False).lesson is None
    assert lesson_stop_heard(parse_ui_response(_answers(("stop", 0.95)), lesson_active=True))
    assert not lesson_stop_heard(parse_ui_response(_answers(("stop", 0.6)), lesson_active=True))
    assert not lesson_stop_heard(parse_ui_response(_answers(("none", 0.99)), lesson_active=True))
    assert not lesson_stop_heard(None)


# --- routes -------------------------------------------------------------------------------------------------------


def _enabled(tmp_path, **changes):
    file, settings = configured(tmp_path)
    return file, settings.model_copy(update={"lessons_enabled": True, **changes})


def _session(client, file, text="Teach me how espresso works."):
    owner = client.post("/v1/demo-session").json()["id"]
    chat = client.post("/v1/conversations").json()["id"]
    headers, turn = start_turn(client, chat, owner, file, memories=(), text=text)
    return chat, headers, turn


def _next_turn(client, headers, text, request_id, **extra):
    response = client.post(
        "/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": text, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _finalize(client, headers, turn_id, text="Great. Why do you think the grind is so fine?"):
    response = client.post(
        "/internal/agent/turn/finalize",
        headers=headers,
        json={"turn_id": turn_id, "text": text, "status": "completed"},
    )
    assert response.status_code == 200, response.text


def _lessons(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT topic, status, steps_done, plan FROM lessons ORDER BY created_at").fetchall()


def _start(client, headers, turn, request_id="turn:call-1", topic="how espresso works"):
    return client.post(
        "/internal/agent/tool/start_lesson",
        headers=headers,
        json={"turn_id": turn["turn_id"], "request_id": request_id, "topic": topic},
    )


@pytest.fixture
def deepseek(monkeypatch):
    """The writer and tracker answers, in order; records the messages each call sent."""
    answers: list[str | None] = []
    sent: list[list[dict]] = []

    async def ask(messages, **_options):
        sent.append(messages)
        return answers.pop(0) if answers else None

    monkeypatch.setattr(lessons_service, "ask_deepseek", ask)
    return answers, sent


def test_switched_off_there_is_no_route_no_flag_no_block_and_no_jev_question(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        assert _start(client, headers, turn).status_code == 404
        assert "lessons" not in client.post("/internal/agent/bootstrap", headers=headers).json()
        assert LESSON_RULE not in turn["context"]["model_request"]["instructions"]
        assert "lesson_id" not in turn["context"]


def test_switched_on_the_bootstrap_tells_the_worker(tmp_path):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        assert client.post("/internal/agent/bootstrap", headers=_session(client, file)[1]).json()["lessons"] is True


def test_the_tool_starts_one_lesson_writes_its_map_and_the_next_turn_carries_the_block(tmp_path, deepseek):
    answers, sent = deepseek
    answers.append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        assert LESSON_RULE not in turn["context"]["model_request"]["instructions"]
        first = _start(client, headers, turn)
        replay = _start(client, headers, turn)
        assert first.status_code == replay.status_code == 200
        assert (
            first.json() == replay.json() == {"status": "started", "topic": "how espresso works", "note": STARTED_NOTE}
        )
        rows = _lessons(file)
        assert len(rows) == 1 and rows[0][:3] == ("how espresso works", "active", 0)
        assert json.loads(rows[0][3]) == MAP
        assert "Topic: how espresso works" in sent[0][1]["content"]
        _finalize(client, headers, turn["turn_id"], "I'd love to. What do you know already?")

        nxt = _next_turn(client, headers, "Only that it's strong.", "request-2")
        instructions = nxt["context"]["model_request"]["instructions"]
        assert instructions.endswith("Never say the lesson is ending or give a last piece before step 4.")
        assert LESSON_RULE in instructions and "1. Fine grounds" in instructions
        assert isinstance(nxt["context"]["lesson_id"], str)


def test_the_tracker_moves_progress_after_a_lesson_turn(tmp_path, deepseek):
    answers, sent = deepseek
    answers.extend([json.dumps(MAP), '{"done": 1, "result": "passed"}'])
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        _finalize(client, headers, turn["turn_id"], "What do you know already?")
        nxt = _next_turn(client, headers, "Fine grounds extract faster.", "request-2")
        _finalize(client, headers, nxt["turn_id"], "Exactly. Now, what does the pressure do?")
        assert _lessons(file)[0][2] == 1
        tracker = sent[-1][1]["content"]
        assert "Tutor's last question: What do you know already?" in tracker
        assert "Learner's answer: Fine grounds extract faster." in tracker
        third = _next_turn(client, headers, "It pushes water through.", "request-3")
        assert "Current step: 2 of 4" in third["context"]["model_request"]["instructions"]


def test_stop_the_lesson_ends_it_and_the_next_turn_has_no_block(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        _finalize(client, headers, turn["turn_id"])
        nxt = _next_turn(client, headers, "Stop the lesson.", "request-2")
        command = client.post("/internal/agent/command", headers=headers, json={"turn_id": nxt["turn_id"]}).json()
        assert command["command"]["action"] == "EndLesson"
        assert command["command"]["kind"] == "executed"
        assert command["command"]["spoken"] == ENDED_SPOKEN
        again = client.post("/internal/agent/command", headers=headers, json={"turn_id": nxt["turn_id"]}).json()
        assert again["command"]["kind"] == "unchanged"
        assert _lessons(file)[0][1] == "ended"
        after = _next_turn(client, headers, "What's the weather like?", "request-3")
        assert LESSON_RULE not in after["context"]["model_request"]["instructions"]
        assert "lesson_id" not in after["context"]


def test_a_finished_lesson_ends_after_its_summing_up_turn(tmp_path, deepseek):
    answers, _ = deepseek
    answers.extend([json.dumps(MAP), '{"done": 4, "result": "passed"}'])
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        _finalize(client, headers, turn["turn_id"], "What do you know already?")
        nxt = _next_turn(client, headers, "I know all of it, honestly.", "request-2")
        _finalize(client, headers, nxt["turn_id"], "Impressive. So what makes a shot sour?")
        assert _lessons(file)[0][1:3] == ("active", 4)
        summing_up = _next_turn(client, headers, "It ran too fast.", "request-3")
        assert "Every step is done" in summing_up["context"]["model_request"]["instructions"]
        _finalize(client, headers, summing_up["turn_id"], "You've got it all. Want to go further?")
        assert _lessons(file)[0][1] == "ended"
        after = _next_turn(client, headers, "Nah, I'm good.", "request-4")
        assert LESSON_RULE not in after["context"]["model_request"]["instructions"]


def test_a_missing_map_is_written_again_after_a_lesson_turn(tmp_path, deepseek):
    answers, sent = deepseek
    answers.extend([None, None, json.dumps(MAP)])
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        assert _lessons(file)[0][3] is None
        _finalize(client, headers, turn["turn_id"], "What do you know already?")
        planning = _next_turn(client, headers, "Not much.", "request-2")
        assert "1. Fine grounds" not in planning["context"]["model_request"]["instructions"]
        _finalize(client, headers, planning["turn_id"], "Fair enough. Why is the coffee ground so fine?")
        assert json.loads(_lessons(file)[0][3]) == MAP
        assert len(sent) == 3
        nxt = _next_turn(client, headers, "So water flows slower?", "request-3")
        assert "1. Fine grounds" in nxt["context"]["model_request"]["instructions"]


def test_the_map_writer_gives_up_after_its_rounds(tmp_path, deepseek):
    _, sent = deepseek
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        for index in range(lessons_service.MAX_MAP_ROUNDS + 2):
            nxt = _next_turn(client, headers, f"Answer {index}.", f"request-{index + 2}")
            _finalize(client, headers, nxt["turn_id"], "What do you think?")
    assert len(sent) == lessons_service.MAX_MAP_ROUNDS * lessons_service.MAP_ATTEMPTS


def test_an_idle_lesson_is_left_behind(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        _finalize(client, headers, turn["turn_id"])
        with closing(sqlite3.connect(file)) as db:
            db.execute("UPDATE lessons SET updated_at = ?", ("2000-01-01T00:00:00+00:00",))
            db.commit()
        later = _next_turn(client, headers, "What's the weather like?", "request-2")
        assert LESSON_RULE not in later["context"]["model_request"]["instructions"]
        assert "lesson_id" not in later["context"]


class _LessonClassifier:
    """Answers every turn with a confident ``forget`` and, when asked, the lesson question's ``none``."""

    def __init__(self):
        self.calls: list[tuple[str, bool]] = []

    async def classify(self, *, request_id, instruction, lesson_active=False):
        self.calls.append((instruction, lesson_active))
        none = UiAnswer(choice="none", probability=0.97)
        return UiClassification(
            route=UiAnswer(choice="conversation", probability=0.6),
            family=none,
            theme=none,
            captions=none,
            speed=none,
            voice=none,
            memory_op=UiAnswer(choice="forget", probability=0.9),
            lesson=none if lesson_active else None,
        )


def test_the_peek_finds_a_lesson_turns_early_classification(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    fake = _LessonClassifier()
    with TestClient(real_create_app(settings, embedding_adapter=FakeEmbedder(), ui_classifier=fake)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        _finalize(client, headers, turn["turn_id"])
        nxt = _next_turn(client, headers, "Forget what I said about tea.", "request-2")
        peek = client.post("/internal/agent/command/peek", headers=headers, json={"turn_id": nxt["turn_id"]}).json()
        assert peek["memory_op"] == {"choice": "forget", "probability": 0.9}
        client.post("/internal/agent/command", headers=headers, json={"turn_id": nxt["turn_id"]})
    assert fake.calls[-1] == ("Forget what I said about tea.", True)
    assert [call for call in fake.calls if call[0] == "Forget what I said about tea."] == [fake.calls[-1]]


def test_stop_words_outside_a_lesson_are_not_a_lesson_command(tmp_path):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file, text="Stop the lesson.")
        command = client.post("/internal/agent/command", headers=headers, json={"turn_id": turn["turn_id"]}).json()
        assert (command["command"] or {}).get("action") != "EndLesson"


def test_wordle_mode_carries_no_lesson_block(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, turn = _session(client, file)
        _start(client, headers, turn)
        _finalize(client, headers, turn["turn_id"])
        wordle = _next_turn(client, headers, "crane", "request-2", wordle_open=True)
        assert LESSON_RULE not in wordle["context"]["model_request"]["instructions"]
        assert "lesson_id" not in wordle["context"]


def test_deleting_the_chat_deletes_its_lesson(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat, headers, turn = _session(client, file)
        _start(client, headers, turn)
        _finalize(client, headers, turn["turn_id"])
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE voice_sessions SET status='ended'")
        assert client.delete(f"/v1/conversations/{chat}").status_code in (200, 204)
        assert _lessons(file) == []


def test_a_lesson_turn_is_skipped_by_the_memory_passes():
    assert turn_in_lesson(Turn(snapshot={"lesson_id": "lesson-1"}))
    assert not turn_in_lesson(Turn(snapshot={"wordle_open": True}))
    assert not turn_in_lesson(Turn(snapshot=None))


def test_an_early_classification_is_reused_only_for_the_same_lesson_question():
    import asyncio

    from app.services.command_classification import ClassificationStore

    asked = []

    class Classifier:
        async def classify(self, *, request_id, instruction, wordle_open=False, lesson_active=False):
            asked.append(lesson_active)

    async def run():
        store = ClassificationStore()
        store.start("chat:1", "let's leave it there", Classifier(), lesson_active=True)
        without = store.take("chat:1", "let's leave it there")
        with_flag = store.take("chat:1", "let's leave it there", lesson_active=True)
        await with_flag
        return without, with_flag

    without, with_flag = asyncio.run(run())
    assert without is None and with_flag is not None
    assert asked == [True]


# --- the lesson card (step 2) ---------------------------------------------------------------------------------------


def test_switched_off_the_card_routes_do_not_exist_and_the_context_lists_no_lesson(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat, _, _ = _session(client, file)
        for response in (
            client.get(f"/v1/conversations/{chat}/lesson"),
            client.post(f"/v1/conversations/{chat}/lesson/end"),
        ):
            assert response.status_code == 404 and response.json()["detail"]["code"] == "LESSONS_DISABLED"
        blocks = client.get(f"/v1/conversations/{chat}/context/blocks").json()["blocks"]
        assert all(block["kind"] != "lesson" for block in blocks)


def test_the_card_shows_the_topic_and_step_titles_never_the_points_or_questions(tmp_path, deepseek):
    answers, _ = deepseek
    answers.extend([json.dumps(MAP), '{"done": 1, "result": "passed"}'])
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat, headers, turn = _session(client, file)
        assert client.get(f"/v1/conversations/{chat}/lesson").json() == {"lesson": None}
        _start(client, headers, turn)
        card = client.get(f"/v1/conversations/{chat}/lesson").json()["lesson"]
        assert card["topic"] == "how espresso works" and card["goal"] == MAP["goal"]
        assert [step["title"] for step in card["steps"]] == [step["title"] for step in MAP["steps"]]
        assert (card["steps_done"], card["total"]) == (0, 4)
        body = json.dumps(card)
        assert all(step["point"] not in body and step["check"] not in body for step in MAP["steps"])
        _finalize(client, headers, turn["turn_id"], "What do you know already?")
        nxt = _next_turn(client, headers, "Fine grounds extract faster.", "request-2")
        _finalize(client, headers, nxt["turn_id"], "Exactly. Now, what does the pressure do?")
        card = client.get(f"/v1/conversations/{chat}/lesson").json()["lesson"]
        assert [step["done"] for step in card["steps"]] == [True, False, False, False]
        assert card["steps_done"] == 1


def test_the_card_while_the_map_is_still_being_written(tmp_path, deepseek):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat, headers, turn = _session(client, file)
        _start(client, headers, turn)
        card = client.get(f"/v1/conversations/{chat}/lesson").json()["lesson"]
        assert card["steps"] == [] and card["total"] == 0 and card["topic"] == "how espresso works"


def test_the_end_button_ends_the_lesson_once(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat, headers, turn = _session(client, file)
        _start(client, headers, turn)
        assert client.post(f"/v1/conversations/{chat}/lesson/end").json() == {"ended": True}
        assert client.post(f"/v1/conversations/{chat}/lesson/end").json() == {"ended": False}
        assert client.get(f"/v1/conversations/{chat}/lesson").json() == {"lesson": None}
        assert _lessons(file)[0][1] == "ended"
        _finalize(client, headers, turn["turn_id"])
        after = _next_turn(client, headers, "What's the weather like?", "request-2")
        assert LESSON_RULE not in after["context"]["model_request"]["instructions"]


def test_another_persons_chat_is_not_found(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as owner, TestClient(create_app(settings)) as stranger:
        chat, headers, turn = _session(owner, file)
        _start(owner, headers, turn)
        stranger.post("/v1/demo-session")
        assert stranger.get(f"/v1/conversations/{chat}/lesson").status_code == 404
        assert stranger.post(f"/v1/conversations/{chat}/lesson/end").status_code == 404
        assert _lessons(file)[0][1] == "active"


def test_the_context_view_lists_the_lesson_block_the_next_turn_carries(tmp_path, deepseek):
    deepseek[0].append(json.dumps(MAP))
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat, headers, turn = _session(client, file)
        _start(client, headers, turn)
        listing = client.get(f"/v1/conversations/{chat}/context/blocks").json()
        first = listing["blocks"][0]
        assert (first["kind"], first["role"], first["state"]) == ("lesson", "system", "included")
        assert (
            first["text"].startswith("Lesson, kept by the application") and "Topic: how espresso works" in first["text"]
        )
        _finalize(client, headers, turn["turn_id"])
        nxt = _next_turn(client, headers, "Only that it's strong.", "request-2")
        # The listing shows the same text the turn's instructions carry (cut at the listing's usual 400 characters).
        assert first["text"] in nxt["context"]["model_request"]["instructions"]
        client.post(f"/v1/conversations/{chat}/lesson/end")
        blocks = client.get(f"/v1/conversations/{chat}/context/blocks").json()["blocks"]
        assert all(block["kind"] != "lesson" for block in blocks)
