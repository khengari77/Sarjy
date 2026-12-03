"""Giving up mid-game gets a hint, never the answer (owner, 3 Dec): "You haven't tried A. How about Aster?"."""

from app.domain.wordle import HINT_MAX_SHARED, WordleHint, hint, score_guess
from app.main import create_app
from app.services.wordle import allowed_words, hint_words
from fastapi.testclient import TestClient
from test_wordle_api import CRANE, WRONG_GUESSES, settings
from test_wordle_source import FixtureSource

WORDS = ["BRACE", "CRANE", "GRACE", "TRACE", "SPICE", "CRATE", "PLANT"]


def test_the_hint_names_an_untried_letter_and_a_fitting_word_that_is_not_the_answer():
    found = hint("CRANE", ["SLATE"], WORDS)
    assert found == WordleHint(letter="C", word="BRACE")
    # It fits what SLATE showed: the same marks as the real answer.
    assert score_guess("BRACE", "SLATE") == score_guess("CRANE", "SLATE")


def test_the_hint_never_offers_the_answer_a_guessed_word_or_one_too_close():
    found = hint("CRANE", ["BRACE"], WORDS)
    assert found is None or found.word not in {"CRANE", "BRACE"}
    for word in ("CRATE",):  # four positions shared with CRANE: too close to suggest
        assert sum(a == b for a, b in zip(word, "CRANE", strict=True)) > HINT_MAX_SHARED
    # Only CRATE holds C and it is too close, so neither the letter nor a word can be offered.
    assert hint("CRANE", [], ["CRATE", "CRANE"]) is None


def test_without_a_fitting_word_for_the_letter_the_letter_is_not_named():
    found = hint("QUART", ["CRANE", "MOIST"], hint_words())
    assert found is not None and found.letter is None
    assert found.word is not None and found.word != "QUART"


def test_four_greens_never_give_the_answer_away():
    # Review of #439: the one untried letter spelled the answer ("You haven't tried P." after SLANT for PLANT).
    for answer, guesses in (("PLANT", ["SLANT"]), ("MIGHT", ["LIGHT", "RIGHT"]), ("CRANE", ["CRATE"])):
        found = hint(answer, guesses, hint_words())
        assert found is None or found.letter is None, found


def test_every_hint_word_is_an_allowed_guess():
    assert hint_words() <= allowed_words()
    assert {"CRANE", "BRACE", "QUART"} <= hint_words()
    assert "AEGER" not in hint_words()  # a rare word the allowed list accepts, but nobody would know


def test_mid_game_the_route_speaks_a_hint_and_never_the_answer(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        client.get("/v1/wordle/today")
        client.post("/v1/wordle/guesses", json={"guess": "SLATE", "request_id": "h-1"})
        response = client.get("/v1/wordle/hint")
        assert response.status_code == 200, response.text
        spoken = response.json()["spoken"]
        assert spoken.startswith("Don't give up yet.")
        assert "You haven't tried C." in spoken
        assert CRANE not in spoken.upper()
        # Asking for a hint spends no attempt.
        assert client.get("/v1/wordle/today").json()["game"]["attempts_remaining"] == 5


def test_once_the_game_is_over_the_route_says_the_answer(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        client.post("/v1/demo-session")
        client.get("/v1/wordle/today")
        for attempt, word in enumerate(WRONG_GUESSES, start=1):
            client.post("/v1/wordle/guesses", json={"guess": word, "request_id": f"lost-{attempt}"})
        assert client.get("/v1/wordle/hint").json() == {"spoken": f"The answer was {CRANE}."}


def test_the_hint_needs_a_signed_in_player(tmp_path):
    with TestClient(create_app(settings(tmp_path), wordle_source=FixtureSource())) as client:
        assert client.get("/v1/wordle/hint").status_code == 401
