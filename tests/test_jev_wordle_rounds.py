"""Random Wordle rounds in Jev's one request (WORDLE_RANDOM_ENABLED): the daily family and the game's "another".

"Play today's Wordle" opens the daily even once it is done; any other request to play may get a random round. While a
game is open, "another one" asks for a new word and "restart" keeps the same one. Off, the request is unchanged.
"""

import asyncio
import json

import httpx
import pytest
from app.domain.routing import JEV_MODEL
from app.domain.ui_routing import (
    QUESTION_OPTIONS,
    WORDLE_GAME_DETAILS,
    WORDLE_GAME_OPTIONS,
    WORDLE_ROUNDS_GAME_OPTIONS,
    UiAnswer,
    UiClassification,
    UiWordleGameDecision,
    UiWordleOpenDecision,
    build_ui_request,
    evaluate_ui_classification,
    evaluate_wordle_game,
    parse_ui_response,
)
from app.main import create_app
from app.services.jev_ui import JevUiClient
from fastapi.testclient import TestClient
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, configured

HIGH = 0.97


def classified(family: str = "none", game: str | None = None) -> UiClassification:
    none = UiAnswer(choice="none", probability=HIGH)
    return UiClassification(
        route=UiAnswer(choice="ui_command" if family != "none" else "conversation", probability=HIGH),
        family=UiAnswer(choice=family, probability=HIGH),
        theme=none,
        captions=none,
        speed=none,
        voice=none,
        memory_op=none,
        wordle_game=None if game is None else UiAnswer(choice=game, probability=HIGH),
    )


def payload(family: str = "none", game: str | None = None, *, rounds: bool = True) -> dict:
    def answer(choice, options):
        return {"type": "choice", "choice": choice, "probabilities": {o: HIGH if o == choice else 0.0 for o in options}}

    answers = {
        name: answer("none" if "none" in options else options[0], options) for name, options in QUESTION_OPTIONS.items()
    }
    answers["family"]["choice"] = family
    answers["family"]["probabilities"] = {family: HIGH}
    if game is not None:
        answers["wordle_game"] = answer(game, WORDLE_ROUNDS_GAME_OPTIONS if rounds else WORDLE_GAME_OPTIONS)
    return {"model": JEV_MODEL, "answers": answers}


# Domain ---------------------------------------------------------------------------------------------------------------


def test_off_the_request_is_exactly_as_before():
    for wordle_open in (False, True):
        assert build_ui_request("play wordle", wordle_open=wordle_open, rounds=False) == build_ui_request(
            "play wordle", wordle_open=wordle_open
        )


def test_on_the_daily_family_follows_wordle_and_the_game_offers_another():
    before = build_ui_request("play wordle", wordle_open=True)["questions"]
    after = build_ui_request("play wordle", wordle_open=True, rounds=True)["questions"]
    families = list(after["family"]["criteria"])
    assert families[families.index("wordle") + 1] == "wordle_daily"
    assert families == [*before["family"]["criteria"]][:5] + ["wordle_daily"] + [*before["family"]["criteria"]][5:]
    assert (
        "random" in after["family"]["criteria"]["wordle"] and "today's daily" in after["family"]["criteria"]["wordle"]
    )
    assert "open a Wordle game" in after["route"]["instructions"]
    assert "daily Wordle" not in after["family"]["instructions"]
    assert tuple(after["wordle_game"]["criteria"]) == WORDLE_ROUNDS_GAME_OPTIONS
    assert "same word" in after["wordle_game"]["criteria"]["reset"]
    # Nothing else changes.
    untouched = set(before) - {"route", "family", "wordle_game"}
    assert {name: after[name] for name in untouched} == {name: before[name] for name in untouched}


def test_the_daily_family_and_another_are_accepted_only_when_offered():
    assert parse_ui_response(payload("wordle_daily"), rounds=True).family.choice == "wordle_daily"
    assert parse_ui_response(payload("wordle_daily"), rounds=False) is None
    assert parse_ui_response(payload(game="another"), wordle_open=True, rounds=True).wordle_game.choice == "another"
    assert parse_ui_response(payload(game="another"), wordle_open=True, rounds=False) is None


def test_a_confident_daily_family_opens_the_daily_and_another_is_a_game_action():
    assert evaluate_ui_classification(classified("wordle_daily")) == UiWordleOpenDecision(daily=True)
    assert evaluate_ui_classification(classified("wordle")) == UiWordleOpenDecision()
    assert evaluate_wordle_game(classified(game="another")) == UiWordleGameDecision(action="another")
    assert WORDLE_GAME_DETAILS["another"] == "WORDLE_ANOTHER"


def test_the_client_asks_the_round_questions_only_when_built_with_rounds():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=payload("wordle_daily"))

    async def allow(_request):
        return True

    client = JevUiClient("k", allow, transport=httpx.MockTransport(handler), rounds=True)
    result = asyncio.run(client.classify(request_id="r", instruction="play today's wordle"))
    assert result is not None and result.family.choice == "wordle_daily"
    assert "wordle_daily" in seen[0]["questions"]["family"]["criteria"]


# Through the API ------------------------------------------------------------------------------------------------------


class FakeJev:
    def __init__(self, family="none", game=None):
        self.family, self.game = family, game

    async def classify(self, *, request_id, instruction, wordle_open=False):
        return classified(self.family, self.game if wordle_open else None)


def ask(tmp_path, fake, text, *, wordle_open=False, rounds=True):
    file, settings = configured(tmp_path, wordle_enabled=True, wordle_random_enabled=rounds)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder(), ui_classifier=fake)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        bootstrap = client.post("/internal/agent/bootstrap", headers=headers).json()
        started = client.post(
            "/internal/agent/turn/start",
            headers=headers,
            json={"request_id": "w1", "text": text, "wordle_open": wordle_open},
        ).json()
        response = client.post("/internal/agent/command", headers=headers, json={"turn_id": started["turn_id"]})
    assert response.status_code == 200, response.text
    return bootstrap, response.json()["command"]


@pytest.mark.parametrize(("family", "detail"), [("wordle_daily", "WORDLE_OPEN_DAILY"), ("wordle", "WORDLE_OPEN")])
def test_a_request_to_play_names_the_daily_or_not(tmp_path, family, detail):
    bootstrap, command = ask(tmp_path, FakeJev(family), "can we do the daily one")
    assert command["detail"] == detail and command["spoken"]
    assert bootstrap["wordle_rounds"] is True


def test_another_one_in_the_game_asks_for_a_new_word(tmp_path):
    _, command = ask(tmp_path, FakeJev(game="another"), "another one", wordle_open=True)
    assert command["detail"] == "WORDLE_ANOTHER"


def test_off_the_bootstrap_has_no_flag(tmp_path):
    bootstrap, _ = ask(tmp_path, FakeJev(), "hello there", rounds=False)
    assert "wordle_rounds" not in bootstrap
