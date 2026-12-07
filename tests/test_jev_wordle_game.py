"""Jev decides in-game Wordle actions (R3): one extra choice question in the same request, only while the popup is open.

"I give up", "new game" and "how many do I have left" miss the exact grammar; Jev's confident answer becomes a command
detail the worker runs. A guess or anything else decides nothing. Without the popup the request is unchanged.
"""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest
from app.domain.routing import JEV_MODEL
from app.domain.ui_routing import (
    CONFIDENCE_THRESHOLD,
    QUESTION_OPTIONS,
    WORDLE_GAME_DETAILS,
    WORDLE_GAME_OPTIONS,
    UiAnswer,
    UiClassification,
    UiWordleGameDecision,
    build_ui_request,
    evaluate_wordle_game,
    parse_ui_response,
    ui_decision_record,
)
from app.main import create_app
from app.services.jev_ui import JevUiClient
from fastapi.testclient import TestClient
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, configured

HIGH = 0.97
ROOT = Path(__file__).resolve().parents[1]


def classified(game: str | None, p: float = HIGH) -> UiClassification:
    none = UiAnswer(choice="none", probability=HIGH)
    return UiClassification(
        route=UiAnswer(choice="conversation", probability=0.6),
        family=none,
        theme=none,
        captions=none,
        speed=none,
        voice=none,
        memory_op=none,
        wordle_game=None if game is None else UiAnswer(choice=game, probability=p),
    )


def payload(game: str | None = "status", p: float = HIGH) -> dict:
    def answer(choice, options):
        return {
            "type": "choice",
            "choice": choice,
            "probabilities": {choice: p, **{o: 0.0 for o in options if o != choice}},
        }

    answers = {
        name: answer("none" if "none" in options else options[0], options) for name, options in QUESTION_OPTIONS.items()
    }
    if game is not None:
        answers["wordle_game"] = answer(game, WORDLE_GAME_OPTIONS)
    return {"model": JEV_MODEL, "answers": answers}


# Domain ---------------------------------------------------------------------------------------------------------------


def test_the_game_question_is_asked_only_while_the_popup_is_open():
    closed = build_ui_request("I give up")
    opened = build_ui_request("I give up", wordle_open=True)
    assert "wordle_game" not in closed["questions"]
    assert set(opened["questions"]) == set(closed["questions"]) | {"wordle_game"}
    assert tuple(opened["questions"]["wordle_game"]["criteria"]) == WORDLE_GAME_OPTIONS
    # Every other question is untouched.
    assert {k: v for k, v in opened["questions"].items() if k != "wordle_game"} == closed["questions"]


def test_the_game_answer_is_required_only_when_it_was_asked():
    assert parse_ui_response(payload(None)) is not None
    assert parse_ui_response(payload(None), wordle_open=True) is None
    parsed = parse_ui_response(payload("reset"), wordle_open=True)
    assert parsed is not None and parsed.wordle_game == UiAnswer(choice="reset", probability=HIGH)
    # Asked for nothing, an extra answer is ignored rather than trusted.
    assert parse_ui_response(payload("reset")).wordle_game is None
    bogus = payload("reset")
    bogus["answers"]["wordle_game"]["choice"] = "explode"
    assert parse_ui_response(bogus, wordle_open=True) is None


@pytest.mark.parametrize("action", ["reveal", "reset", "quit", "status", "history"])
def test_a_confident_game_action_is_a_decision(action):
    assert evaluate_wordle_game(classified(action)) == UiWordleGameDecision(action=action)
    assert evaluate_wordle_game(classified(action, CONFIDENCE_THRESHOLD - 0.01)) is None


@pytest.mark.parametrize("choice", ["guess", "other", None])
def test_a_guess_other_or_no_answer_decides_nothing(choice):
    assert evaluate_wordle_game(classified(choice)) is None


def test_the_decision_record_names_the_game_answer_without_text():
    record = ui_decision_record(classified("reveal"), UiWordleGameDecision(action="reveal"))
    assert record["decision"] == "wordle_reveal"
    assert record["wordle_game"] == "reveal" and record["wordle_game_p"] == HIGH
    assert "I give up" not in json.dumps(record)


def test_the_client_sends_one_request_with_the_game_question():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=payload("quit"))

    async def allow(_request):
        return True

    client = JevUiClient("k", allow, transport=httpx.MockTransport(handler))
    result = asyncio.run(client.classify(request_id="r", instruction="I'm done with this", wordle_open=True))
    assert result is not None and result.wordle_game.choice == "quit"
    assert len(seen) == 1 and "wordle_game" in seen[0]["questions"]


# Through /internal/agent/command ------------------------------------------------------------------------------------


class FakeJev:
    """Answers like Jev; records whether the game question was asked."""

    def __init__(self, game: str | None):
        self.game = game
        self.calls: list[tuple[str, bool]] = []

    async def classify(self, *, request_id, instruction, wordle_open=False):
        self.calls.append((instruction, wordle_open))
        return classified(self.game if wordle_open else None)


class OldFakeJev:
    """A classifier that predates the game question: its signature has no ``wordle_open``."""

    def __init__(self):
        self.calls: list[str] = []

    async def classify(self, *, request_id, instruction):
        self.calls.append(instruction)
        return classified(None)


def ask(tmp_path, fake, text, *, wordle_open, **overrides):
    file, settings = configured(tmp_path, wordle_enabled=True, **overrides)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder(), ui_classifier=fake)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        started = client.post(
            "/internal/agent/turn/start",
            headers=headers,
            json={"request_id": "w1", "text": text, "wordle_open": wordle_open},
        ).json()
        response = client.post("/internal/agent/command", headers=headers, json={"turn_id": started["turn_id"]})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("text", "game", "detail"),
    [
        ("I give up", "reveal", "WORDLE_REVEAL"),
        ("new game", "reset", "WORDLE_RESET"),
        ("how many do I have left", "status", "WORDLE_STATUS"),
        ("what have I tried so far", "history", "WORDLE_HISTORY"),
        ("I'm done with this", "quit", "WORDLE_CLOSE"),
    ],
)
def test_jev_decides_the_game_action_while_the_popup_is_open(tmp_path, text, game, detail):
    fake = FakeJev(game)
    body = ask(tmp_path, fake, text, wordle_open=True)
    assert body["command"]["kind"] == "unsupported"
    assert body["command"]["detail"] == detail == WORDLE_GAME_DETAILS[game]
    assert body["command"]["spoken"]  # what an older worker says instead: the exact phrase
    # One request, with the game question; turn/start starts no early one in Wordle mode.
    assert fake.calls == [(text, True)]


@pytest.mark.parametrize("game", ["guess", "other"])
def test_a_guess_or_chat_in_the_game_stays_with_the_worker(tmp_path, game):
    assert ask(tmp_path, FakeJev(game), "is it sauce", wordle_open=True)["command"] is None


def test_without_the_popup_the_game_question_is_never_asked(tmp_path):
    fake = FakeJev("reveal")
    assert ask(tmp_path, fake, "I give up", wordle_open=False)["command"] is None
    assert fake.calls == [("I give up", False)]


def test_with_wordle_disabled_the_game_question_is_never_asked(tmp_path):
    fake = FakeJev("reveal")
    file, settings = configured(tmp_path, wordle_enabled=False)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder(), ui_classifier=fake)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        started = client.post(
            "/internal/agent/turn/start",
            headers=headers,
            json={"request_id": "w1", "text": "I give up", "wordle_open": True},
        ).json()
        body = client.post("/internal/agent/command", headers=headers, json={"turn_id": started["turn_id"]}).json()
    assert body["command"] is None
    assert all(not asked for _, asked in fake.calls)


def test_a_classifier_without_the_game_question_still_works_outside_the_game(tmp_path):
    fake = OldFakeJev()
    assert ask(tmp_path, fake, "I give up", wordle_open=False)["command"] is None
    assert fake.calls == ["I give up"]


# Live set and eval scoring ------------------------------------------------------------------------------------------


def test_the_live_set_is_valid_and_covers_every_label():
    sys.path.insert(0, str(ROOT / "scripts"))
    from jev_wordle_eval import load_cases

    cases = load_cases(None)
    assert len({case["text"] for case in cases}) == len(cases)
    assert {case["expected"] for case in cases} == set(WORDLE_GAME_OPTIONS)
    rounds = load_cases(None, rounds=True)
    assert len({case["text"] for case in rounds}) == len(rounds)
    assert {case["expected"] for case in rounds} >= {"another", "reset", "other"}


def test_the_eval_scores_grammar_first_then_jev_and_counts_false_actions():
    sys.path.insert(0, str(ROOT / "scripts"))
    from jev_wordle_eval import combined_label, grammar_label, score

    assert grammar_label("how many guesses left") == "status"
    assert grammar_label("see are a en ee") == "guess"
    assert grammar_label("I give up") == "other"
    # A grammar hit acts whatever Jev says; a miss takes Jev's answer; a failed call falls to the model.
    assert combined_label("close Wordle", "status") == "quit"
    assert combined_label("I give up", "reveal") == "reveal"
    assert combined_label("I give up", "ERR") == "other"
    records = [
        {"expected": "other", "grammar": "other", "jev": "reveal"},
        {"expected": "reset", "grammar": "other", "jev": "reset"},
    ]
    assert score(records, "jev") == {
        "n": 2,
        "correct": 1,
        "false_actions": 1,
        "actions_right": "1/1",
        "errors": 0,
    }
