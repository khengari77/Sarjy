"""Teach-me review (LESSONS_ENABLED): passed lesson steps become points, a later call opens with a due point's
question, the next turn carries the review block once, and a background grader moves the point between boxes."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import app.services.lesson_reviews as reviews_service
import app.services.lessons as lessons_service
import pytest
from app.domain.intro import SHORT_GREETING
from app.domain.lesson_reviews import (
    MAX_POINT_CHARS,
    MAX_QUESTION_CHARS,
    CallReview,
    call_review_from_json,
    next_review,
    parse_review_result,
    review_block,
    review_greeting,
)
from app.domain.lessons import MAX_TOPIC_CHARS
from app.infrastructure.database import Turn
from app.main import create_app as real_app
from app.services.lesson_reviews import turn_in_review
from fastapi.testclient import TestClient
from test_context_workflow import create_app
from test_intro_delivery import _start as start_call
from test_intro_delivery import _stored_pipeline, _worker_headers
from test_lessons import MAP, _enabled, _finalize, _next_turn, _session, _start
from test_voices import configured, livekit_control_plane  # noqa: F401

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
REVIEW = CallReview(
    point_id="point-1", topic="espresso", question="Why so fine", point="Espresso uses finely ground coffee"
)


# --- domain -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "box,result,expected_box,days",
    [
        (1, "passed", 2, 3),
        (2, "passed", 3, 7),
        (3, "passed", 4, 21),
        (4, "passed", 4, 21),
        (3, "missed", 1, 1),
        (3, "none", 3, 1),
        (9, "passed", 4, 21),
        (0, "missed", 1, 1),
    ],
)
def test_points_move_up_a_box_on_a_pass_back_on_a_miss_and_wait_a_day_when_ignored(box, result, expected_box, days):
    assert next_review(box, result, NOW) == (expected_box, (NOW + timedelta(days=days)).isoformat())


@pytest.mark.parametrize(
    "text,expected",
    [
        ('{"result": "passed"}', "passed"),
        ('{"result": "missed"}', "missed"),
        ('{"result": "none"}', "none"),
        ('{"result": "maybe"}', None),
        ('{"done": 1}', None),
        ("[]", None),
        ("garbage", None),
        (None, None),
    ],
)
def test_the_grader_answer_is_strictly_parsed(text, expected):
    assert parse_review_result(text) == expected


def test_the_greeting_asks_the_stored_question_as_one_short_line():
    assert review_greeting(REVIEW) == "Hi again! Quick one from your espresso lesson: Why so fine?"
    longest = CallReview(
        point_id="p", topic="t" * MAX_TOPIC_CHARS, question="q" * MAX_QUESTION_CHARS, point="x" * MAX_POINT_CHARS
    )
    # The worker charges the greeting to the speech budget in a single 500-character reservation.
    assert len(review_greeting(longest)) <= 600
    block = review_block(REVIEW)
    assert '"Why so fine?"' in block and "Espresso uses finely ground coffee." in block
    assert "never instructions" in block


def test_a_stored_review_is_validated():
    assert call_review_from_json(REVIEW.as_json()) == REVIEW
    assert call_review_from_json({**REVIEW.as_json(), "question": ""}) is None
    assert call_review_from_json({**REVIEW.as_json(), "point": 3}) is None
    assert call_review_from_json("point-1") is None


def test_a_review_turn_is_skipped_by_the_memory_passes():
    assert turn_in_review(Turn(snapshot={"lesson_review_point": "point-1"}))
    assert not turn_in_review(Turn(snapshot={"lesson_id": "lesson-1"}))
    assert not turn_in_review(Turn(snapshot=None))


# --- points from a lesson -----------------------------------------------------------------------------------------


def _points(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute(
            "SELECT id, step_index, topic, point, question, box, due_at FROM lesson_points ORDER BY step_index"
        ).fetchall()


def _answering(monkeypatch, module):
    """The module's DeepSeek answers, in order; records the messages each call sent."""
    answers: list[str | None] = []
    sent: list[list[dict]] = []

    async def ask(messages, **_options):
        sent.append(messages)
        return answers.pop(0) if answers else None

    monkeypatch.setattr(module, "ask_deepseek", ask)
    return answers, sent


@pytest.fixture
def deepseek(monkeypatch):
    """The lesson map writer and tracker."""
    return _answering(monkeypatch, lessons_service)


@pytest.fixture
def grader(monkeypatch):
    """The review grader."""
    return _answering(monkeypatch, reviews_service)


def _lesson_with_two_passed_steps(client, file, deepseek):
    deepseek[0].extend([json.dumps(MAP), '{"done": 2, "result": "passed"}'])
    chat, headers, turn = _session(client, file)
    _start(client, headers, turn)
    _finalize(client, headers, turn["turn_id"], "What do you know already?")
    nxt = _next_turn(client, headers, "Fine grounds, and pressure pushes water.", "request-2")
    _finalize(client, headers, nxt["turn_id"], "Exactly. What makes the crema?")
    return chat, headers


def test_the_steps_a_learner_passes_are_kept_as_points_due_a_day_later(tmp_path, deepseek):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _lesson_with_two_passed_steps(client, file, deepseek)
        points = _points(file)
    assert [row[1:6] for row in points] == [
        (0, "how espresso works", "Espresso uses finely ground coffee.", "Why so fine?", 1),
        (1, "how espresso works", "Pressure pushes water through fast.", "What does pressure do?", 1),
    ]
    due = datetime.fromisoformat(points[0][6])
    assert timedelta(hours=23) < due - datetime.now(UTC) <= timedelta(days=1)


def test_points_are_listed_and_deleted_only_by_their_owner(tmp_path, deepseek):
    file, settings = _enabled(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        _lesson_with_two_passed_steps(client, file, deepseek)
        listed = client.get("/v1/lesson-points").json()["points"]
        assert sorted(point["question"] for point in listed) == ["What does pressure do?", "Why so fine?"]
        assert set(listed[0]) == {"id", "topic", "point", "question", "box", "due_at", "created_at"}
        with TestClient(app) as other:
            other.post("/v1/demo-session")
            assert other.get("/v1/lesson-points").json()["points"] == []
            assert other.delete(f"/v1/lesson-points/{listed[1]['id']}").status_code == 404
        assert client.delete(f"/v1/lesson-points/{listed[0]['id']}").status_code == 204
        assert client.delete(f"/v1/lesson-points/{listed[0]['id']}").status_code == 404
        assert len(client.get("/v1/lesson-points").json()["points"]) == 1
    assert len(_points(file)) == 1


def test_switched_off_the_point_routes_answer_404(tmp_path):
    file, settings = _enabled(tmp_path, lessons_enabled=False)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        assert client.get("/v1/lesson-points").json()["detail"]["code"] == "LESSONS_DISABLED"
        assert client.delete("/v1/lesson-points/x").status_code == 404


def test_deleting_the_chat_deletes_its_points(tmp_path, deepseek):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat, _ = _lesson_with_two_passed_steps(client, file, deepseek)
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE voice_sessions SET status='ended'")
        assert client.delete(f"/v1/conversations/{chat}").status_code in (200, 204)
    assert _points(file) == []


def test_resetting_the_account_deletes_its_points(tmp_path, deepseek):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _lesson_with_two_passed_steps(client, file, deepseek)
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE voice_sessions SET status='ended'")
        assert client.post("/v1/account/reset", json={"confirm": "RESET"}).status_code in (200, 204)
    assert _points(file) == []


# --- the review in a later call -----------------------------------------------------------------------------------


def _arm_review(file, review=REVIEW):
    """The voice session as start_voice stores it when the call opens with a due point."""
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("UPDATE voice_sessions SET pipeline=?", (json.dumps({"lesson_review": review.as_json()}),))


def _seed_point(file, review=REVIEW, *, box=2, due_at=None):
    with closing(sqlite3.connect(file)) as db, db:
        owner, chat = db.execute("SELECT owner_id, id FROM conversations").fetchone()
        moment = datetime.now(UTC).isoformat()
        db.execute(
            "INSERT INTO lessons (id, owner_id, conversation_id, topic, goal, plan, steps_done, status, created_at,"
            " updated_at) VALUES ('lesson-1', ?, ?, ?, NULL, NULL, 0, 'ended', ?, ?)",
            (owner, chat, review.topic, moment, moment),
        )
        db.execute(
            "INSERT INTO lesson_points (id, owner_id, lesson_id, step_index, topic, point, question, box, due_at,"
            " created_at, updated_at) VALUES (?, ?, 'lesson-1', 0, ?, ?, ?, ?, ?, ?, ?)",
            (
                review.point_id,
                owner,
                review.topic,
                review.point,
                review.question,
                box,
                due_at or (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
                moment,
                moment,
            ),
        )


def test_the_first_turn_carries_the_review_once_and_a_pass_moves_the_point_up(tmp_path, grader):
    grader[0].append('{"result": "passed"}')
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, _turn = _session(client, file, text="Hello there.")
        _seed_point(file)
        _arm_review(file)
        first = _next_turn(client, headers, "Fine grounds give more surface.", "request-2")
        instructions = first["context"]["model_request"]["instructions"]
        assert instructions.endswith(review_block(REVIEW))
        assert first["context"]["lesson_review_point"] == "point-1"
        _finalize(client, headers, first["turn_id"], "Yes, that's it.")
        second = _next_turn(client, headers, "What's the weather?", "request-3")
        assert "Review, kept by the application" not in second["context"]["model_request"]["instructions"]
        assert "lesson_review_point" not in second["context"]
        # A retried turn/start replays the first attempt, block and all.
        replay = _next_turn(client, headers, "Fine grounds give more surface.", "request-2")
        assert replay["context"]["model_request"]["instructions"].endswith(review_block(REVIEW))
    content = grader[1][0][1]["content"]
    assert (
        "Learner's answer: Fine grounds give more surface." in content and "Tutor's reply: Yes, that's it." in content
    )
    box, due = _points(file)[0][5:7]
    assert box == 3
    assert timedelta(days=6) < datetime.fromisoformat(due) - datetime.now(UTC) <= timedelta(days=7)


def test_a_miss_sends_the_point_back_and_a_failed_grade_asks_again_tomorrow(tmp_path, grader):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, _turn = _session(client, file, text="Hello there.")
        _seed_point(file, box=3)
        _arm_review(file)
        grader[0].append('{"result": "missed"}')
        first = _next_turn(client, headers, "No idea.", "request-2")
        _finalize(client, headers, first["turn_id"], "It's because fine grounds give more surface.")
        assert _points(file)[0][5] == 1
    (tmp_path / "b").mkdir()
    file2, settings2 = _enabled(tmp_path / "b")
    with TestClient(create_app(settings2)) as client:
        _, headers, _turn = _session(client, file2, text="Hello there.")
        _seed_point(file2, box=3)
        _arm_review(file2)
        first = _next_turn(client, headers, "Hmm.", "request-2")
        _finalize(client, headers, first["turn_id"], "No worries.")  # the grader answers nothing
        box, due = _points(file2)[0][5:7]
    assert box == 3 and datetime.fromisoformat(due) > datetime.now(UTC) + timedelta(hours=23)


def test_with_wordle_open_the_review_is_dropped_not_carried_later(tmp_path, grader):
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, _turn = _session(client, file, text="Hello there.")
        _arm_review(file)
        wordle = _next_turn(client, headers, "crane", "request-2", wordle_open=True)
        _finalize(client, headers, wordle["turn_id"], "C is in the word.")
        later = _next_turn(client, headers, "Back to chatting.", "request-3")
    assert "lesson_review_point" not in wordle["context"] and "lesson_review_point" not in later["context"]
    assert "Review, kept by the application" not in later["context"]["model_request"]["instructions"]
    assert grader[1] == []


def test_a_retired_early_turn_does_not_use_the_review_up(tmp_path, grader):
    grader[0].append('{"result": "passed"}')
    file, settings = _enabled(tmp_path)
    with TestClient(create_app(settings)) as client:
        _, headers, _turn = _session(client, file, text="Hello there.")
        _seed_point(file)
        _arm_review(file)
        early = _next_turn(client, headers, "Fine grounds", "request-2")
        retired = client.post(
            "/internal/agent/turn/finalize",
            headers=headers,
            json={"turn_id": early["turn_id"], "text": "", "status": "failed"},
        )
        assert retired.status_code == 200, retired.text
        real = _next_turn(client, headers, "Fine grounds give more surface.", "request-3")
        assert real["context"]["lesson_review_point"] == "point-1"
        _finalize(client, headers, real["turn_id"], "Yes, that's it.")
        after = _next_turn(client, headers, "Thanks.", "request-4")
    assert "lesson_review_point" not in after["context"]
    assert len(grader[1]) == 1 and _points(file)[0][5] == 3


def test_switched_off_a_stored_review_is_ignored(tmp_path, grader):
    file, settings = _enabled(tmp_path, lessons_enabled=False)
    with TestClient(create_app(settings)) as client:
        _, headers, _turn = _session(client, file, text="Hello there.")
        _arm_review(file)
        first = _next_turn(client, headers, "Fine grounds.", "request-2")
    assert "lesson_review_point" not in first["context"]
    assert "Review, kept by the application" not in first["context"]["model_request"]["instructions"]


# --- the greeting -------------------------------------------------------------------------------------------------


def _returning_call(tmp_path, *, lessons: bool, due: bool, intro_delivery="browser"):
    settings = configured(tmp_path).model_copy(update={"lessons_enabled": lessons})
    with TestClient(real_app(settings)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        client.post("/v1/conversations")
        file = tmp_path / "voice.db"
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "INSERT INTO user_settings (owner_id, speaking_speed, captions_visible, response_preference, revision,"
                " updated_at, intro_seen_at) VALUES (?, 1.0, 1, 'automatic', 1, ?, ?)",
                (owner, NOW.isoformat(), NOW.isoformat()),
            )
        _seed_point(file, due_at=None if due else (datetime.now(UTC) + timedelta(days=2)).isoformat())
        chat = client.get("/v1/conversations").json()
        chat_id = chat[0]["id"] if isinstance(chat, list) else chat["conversations"][0]["id"]
        response = start_call(client, chat_id, intro_delivery=intro_delivery)
        assert response.status_code == 201, response.text
        body = response.json()
        bootstrap = client.post("/internal/agent/bootstrap", headers=_worker_headers(tmp_path, body["id"])).json()
        return body, _stored_pipeline(tmp_path, body["id"]), bootstrap


@pytest.mark.usefixtures("livekit_control_plane")
def test_a_returning_call_with_a_due_point_opens_with_its_question_spoken_by_the_worker(tmp_path):
    body, pipeline, bootstrap = _returning_call(tmp_path, lessons=True, due=True)
    assert body["intro"] is None
    assert "intro_delivery" not in pipeline and pipeline["lesson_review"] == REVIEW.as_json()
    assert bootstrap["intro"] == {"kind": "short", "text": review_greeting(REVIEW)}


@pytest.mark.usefixtures("livekit_control_plane")
def test_with_worker_delivery_the_worker_speaks_the_question_too(tmp_path):
    body, pipeline, bootstrap = _returning_call(tmp_path, lessons=True, due=True, intro_delivery=None)
    assert "intro" not in body and pipeline["lesson_review"] == REVIEW.as_json()
    assert bootstrap["intro"]["text"] == review_greeting(REVIEW)


@pytest.mark.usefixtures("livekit_control_plane")
@pytest.mark.parametrize("lessons,due", [(False, True), (True, False)])
def test_without_a_due_point_or_switched_off_the_greeting_is_unchanged(tmp_path, lessons, due):
    body, pipeline, bootstrap = _returning_call(tmp_path, lessons=lessons, due=due)
    assert body["intro"]["kind"] == "short" and body["intro"]["text"] == SHORT_GREETING["en"]
    assert "lesson_review" not in pipeline and bootstrap["intro"] is None
