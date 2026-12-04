"""Random Wordle rounds (WORDLE_RANDOM_ENABLED): which game shows, round answers, secrecy, stats and the off state."""

import random
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest
from app.config import Settings
from app.domain.wordle import PlayChoice, PlayMode, WordleValidationError, choose_game, pick_round_answer
from app.main import create_app
from app.services.wordle import allowed_words, hint_words
from app.services.wordle_rounds import round_words
from fastapi.testclient import TestClient
from test_wordle_source import FixtureSource

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_wordle_round_words  # noqa: E402

CRANE = "CRANE"
WRONG = ("SLATE", "PIOUS", "DINGY", "BUXOM", "FJORD", "WHACK")


# --- the choice rule (owner, 4 Dec) ---


@pytest.mark.parametrize(
    ("mode", "current_in_progress", "daily_finished", "round_open", "expected"),
    [
        # "daily" always shows today's puzzle, finished or not.
        (PlayMode.DAILY, False, True, True, PlayChoice.DAILY),
        (PlayMode.DAILY, True, False, False, PlayChoice.DAILY),
        # "any": the game in progress on screen first ...
        (PlayMode.ANY, True, True, False, PlayChoice.CURRENT),
        (PlayMode.ANY, True, False, True, PlayChoice.CURRENT),
        # ... then the daily until it is won or lost ...
        (PlayMode.ANY, False, False, False, PlayChoice.DAILY),
        (PlayMode.ANY, False, False, True, PlayChoice.DAILY),
        # ... then the open round, then a new one.
        (PlayMode.ANY, False, True, True, PlayChoice.OPEN_ROUND),
        (PlayMode.ANY, False, True, False, PlayChoice.NEW_ROUND),
        # "new" never resumes: the daily while it is unfinished, otherwise a new round.
        (PlayMode.NEW, True, False, False, PlayChoice.DAILY),
        (PlayMode.NEW, True, True, True, PlayChoice.NEW_ROUND),
        (PlayMode.NEW, False, True, True, PlayChoice.NEW_ROUND),
    ],
)
def test_choose_game(mode, current_in_progress, daily_finished, round_open, expected):
    choice = choose_game(
        mode, current_in_progress=current_in_progress, daily_finished=daily_finished, round_open=round_open
    )
    assert choice is expected


def test_round_answer_avoids_used_words_until_every_word_is_used():
    words = ("CRANE", "SLATE", "PLANT")
    rng = random.Random(7)
    assert {pick_round_answer(words, {"CRANE", "SLATE"}, rng) for _ in range(20)} == {"PLANT"}
    assert pick_round_answer(words, set(words), rng) in words
    with pytest.raises(WordleValidationError):
        pick_round_answer((), set(), rng)


def test_round_words_are_everyday_answers_the_build_script_reproduces():
    words = round_words()
    assert len(words) > 1500
    assert set(words) <= allowed_words() and set(words) <= hint_words()
    assert all(build_wordle_round_words.round_word(word) for word in words)
    assert not set(words) & build_wordle_round_words.EXCLUDED
    assert {"CRANE", "GLASS", "BONUS", "SPEED"} <= set(words)
    assert not {"LOUIS", "ZONES", "BAKED", "PEPSI", "GONNA"} & set(words)
    assert list(words) == sorted(word for word in hint_words() if build_wordle_round_words.round_word(word))


# --- the HTTP routes ---


def settings(tmp_path, *, rounds=True):
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path}/wordle-rounds.db",
        _env_file=None,
        wordle_enabled=True,
        wordle_random_enabled=rounds,
        wordle_timezone="America/New_York",
        agent_service_secret="refresh-secret",
    )


def stored(tmp_path, sql, *args):
    with closing(sqlite3.connect(tmp_path / "wordle-rounds.db")) as db:
        return db.execute(sql, args).fetchall()


def round_answer(tmp_path, game_id):
    return stored(tmp_path, "SELECT answer FROM wordle_games WHERE id = ?", game_id)[0][0]


def guess(client, word, request_id, **extra):
    return client.post("/v1/wordle/guesses", json={"guess": word, "request_id": request_id, **extra})


def lose(client, prefix, words=WRONG):
    for index, word in enumerate(words):
        response = guess(client, word, f"{prefix}-{index}")
        assert response.status_code == 200, response.text
    return response.json()


def test_daily_first_then_a_round_whose_answer_stays_secret(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        first = client.post("/v1/wordle/play", json={"mode": "any"}).json()
        assert first["rounds"] is True and "kind" not in first["game"]
        daily_id = first["game"]["id"]
        assert client.get("/v1/wordle/today").json()["game"]["id"] == daily_id
        assert guess(client, CRANE, "daily-win").json()["status"] == "won"

        played = client.post("/v1/wordle/play", json={"mode": "any"})
        body = played.json()
        assert body["game"]["kind"] == "random" and body["game"]["status"] == "in_progress"
        assert body["game"]["guesses"] == [] and "answer" not in body["game"]
        answer = round_answer(tmp_path, body["game"]["id"])
        assert answer != CRANE and answer in round_words()
        assert answer not in played.text
        # The round is what is on screen now: today, a hint and the next play all stay on it.
        assert client.get("/v1/wordle/today").json()["game"]["id"] == body["game"]["id"]
        assert answer not in client.get("/v1/wordle/hint").text
        assert client.post("/v1/wordle/play", json={}).json()["game"]["id"] == body["game"]["id"]

        # Its guesses are scored against its own answer and the answer is released once it is won.
        miss = guess(client, CRANE, "round-1", game_id=body["game"]["id"]).json()
        assert miss["kind"] == "random" and miss["status"] == "in_progress"
        won = guess(client, answer, "round-2").json()
        assert won["status"] == "won" and won["answer"] == answer

        # Only the daily counts toward the stats.
        assert client.get("/v1/wordle/stats").json() == {"played": 1, "won": 1, "current_streak": 1, "max_streak": 1}


def test_daily_by_name_shows_the_finished_daily_and_rounds_never_repeat(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        lose(client, "daily")
        rounds = []
        for index in range(3):
            body = client.post("/v1/wordle/play", json={"mode": "new"}).json()
            rounds.append(body["game"]["id"])
            answer = round_answer(tmp_path, body["game"]["id"])
            assert guess(client, answer, f"win-{index}").json()["status"] == "won"
        answers = [row[0] for row in stored(tmp_path, "SELECT answer FROM wordle_games WHERE kind = 'random'")]
        assert len(set(answers)) == 3 and len(set(rounds)) == 3

        daily = client.post("/v1/wordle/play", json={"mode": "daily"}).json()
        assert "kind" not in daily["game"] and daily["game"]["status"] == "lost" and daily["game"]["answer"] == CRANE
        assert client.get("/v1/wordle/today").json()["game"]["id"] == daily["game"]["id"]
        assert client.get("/v1/wordle/stats").json()["played"] == 1


def test_another_word_replaces_an_unfinished_round_but_never_skips_the_daily(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        # The daily comes first even when the user asks for another word.
        daily = client.post("/v1/wordle/play", json={"mode": "new"}).json()
        assert "kind" not in daily["game"]
        lose(client, "daily")
        first = client.post("/v1/wordle/play", json={"mode": "new"}).json()["game"]["id"]
        assert guess(client, "SLATE", "round-a").status_code == 200
        second = client.post("/v1/wordle/play", json={"mode": "new"}).json()
        assert second["game"]["id"] != first and second["game"]["guesses"] == []
        assert stored(tmp_path, "SELECT id FROM wordle_games WHERE id = ?", first) == []
        assert stored(tmp_path, "SELECT count(*) FROM wordle_guesses WHERE game_id = ?", first) == [(0,)]


def test_a_guess_for_a_replaced_round_is_refused(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        lose(client, "daily")
        old = client.post("/v1/wordle/play", json={"mode": "new"}).json()["game"]["id"]
        client.post("/v1/wordle/play", json={"mode": "new"})
        refused = guess(client, "SLATE", "stale", game_id=old)
        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "WORDLE_GAME_CHANGED"


def test_restarting_a_round_keeps_its_word(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        lose(client, "daily")
        body = client.post("/v1/wordle/play", json={"mode": "any"}).json()
        answer = round_answer(tmp_path, body["game"]["id"])
        lose(client, "round", tuple(word for word in WRONG if word != answer)[:6])
        reset = client.post("/v1/wordle/reset", json={}).json()
        assert reset["game"]["id"] == body["game"]["id"] and reset["game"]["kind"] == "random"
        assert reset["game"]["status"] == "in_progress" and reset["game"]["guesses"] == []
        assert round_answer(tmp_path, body["game"]["id"]) == answer
        # The finished daily is untouched.
        assert stored(tmp_path, "SELECT status FROM wordle_games WHERE kind = 'daily'") == [("lost",)]


def test_off_answers_exactly_as_before(tmp_path):
    with TestClient(create_app(settings(tmp_path, rounds=False), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        today = client.get("/v1/wordle/today").json()
        assert set(today) == {"date", "available", "game"}
        assert set(today["game"]) == {"id", "date", "status", "attempts_remaining", "guesses"}
        refused = client.post("/v1/wordle/play", json={"mode": "any"})
        assert refused.status_code == 404 and refused.json()["detail"]["code"] == "WORDLE_RANDOM_DISABLED"
        lose(client, "daily")
        assert set(client.post("/v1/wordle/reset", json={}).json()) == {"date", "available", "game"}
        assert stored(tmp_path, "SELECT kind FROM wordle_games") == [("daily",)]


def test_every_phrase_a_round_row_claims_is_already_a_worker_command():
    """The web client answers these rows itself, so the worker must suppress its own reply to the same words."""
    import itertools
    import json
    import re

    from wordle_commands import is_wordle_command

    spec = json.loads((Path(__file__).resolve().parent.parent / "packages/contracts/wordle_commands.json").read_text())
    rows = [re.compile(spec["rounds"][name]) for name in ("play_daily", "play_round")]
    leads = ("", "please ", "let's ", "hey ")
    verbs = ("play", "start", "open", "resume", "do")
    middles = (
        "",
        "a ",
        "another ",
        "a random ",
        "a new ",
        "one more ",
        "today's ",
        "the daily ",
        "daily ",
        "my daily ",
    )
    tails = ("", " game", " round", " again", " please", " again please")
    claimed = 0
    for lead, verb, middle, tail in itertools.product(leads, verbs, middles, tails):
        text = f"{lead}{verb} {middle}wordle{tail}"
        if any(row.match(text) for row in rows):
            claimed += 1
            assert is_wordle_command(text), text
    assert claimed > 50
