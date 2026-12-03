"""R1: Jev decides memory on the background path (owner, 2 Dec: "Jev must be the main way to get memory saved").

* Contradiction: the background save asks Jev "does the new fact replace this one?" about the closest saved facts and
  replaces only on "yes" ("I like espresso" keeps "I prefer tea"; "I moved to Dubai" replaces "I live in Cairo").
* Credentials: Jev's tier question on a tool-proposed fact; the regex floor only blocks a credential with its value.
* Wording: DeepSeek words the observer's fact and only shape checks apply, no meaning regexes.
"""

import pytest
from app.domain.memory_capture import judged_fact_capture
from app.domain.memory_observer import (
    MAX_REPLACEMENT_CANDIDATES,
    build_replacement_request,
    build_tier_request,
    parse_replacement_response,
    parse_tier_response,
)
from app.domain.memory_policy import Sensitivity, classify_sensitivity
from app.domain.routing import JEV_MODEL
from fastapi.testclient import TestClient
from test_memory_auto import active_contents
from test_memory_background_save import propose_in_background, save
from test_memory_capture import configured, memory_rows, turn
from test_memory_mode_routes import started
from test_memory_observer_route import FakeJev, _fake_fact, answers, app_for, chat_with, enabled, exchange
from test_memory_observer_route import _no_provider_network as _no_provider_network  # noqa: F401 - autouse here too


def _choice(choice, confidence=0.99):
    return {"type": "choice", "choice": choice, "confidence": confidence}


def _active(file):
    return sorted(row[0] for row in memory_rows(file) if row[2] == "active")


# --- the questions ---------------------------------------------------------------------------------------------------


def test_the_replacement_request_asks_one_question_per_saved_fact():
    body = build_replacement_request("I moved to Dubai", ["I live in Cairo", "I prefer tea"])
    assert body["model"] == JEV_MODEL
    assert body["state"]["current_instruction"] == "I moved to Dubai"
    assert list(body["questions"]) == ["replaces_0", "replaces_1"]
    assert '"I live in Cairo"' in body["questions"]["replaces_0"]["instructions"]
    assert set(body["questions"]["replaces_1"]["criteria"]) == {"yes", "no"}


def test_the_replacement_request_is_capped():
    with pytest.raises(ValueError):
        build_replacement_request("x", [])
    with pytest.raises(ValueError):
        build_replacement_request("x", ["a"] * (MAX_REPLACEMENT_CANDIDATES + 1))


def test_the_most_probable_yes_wins_and_all_no_keeps_every_fact():
    two_yes = {
        "model": JEV_MODEL,
        "answers": {"replaces_0": _choice("yes", 0.6), "replaces_1": _choice("yes", 0.9), "replaces_2": _choice("no")},
    }
    assert parse_replacement_response(two_yes, 3).index == 1
    all_no = {"model": JEV_MODEL, "answers": {"replaces_0": _choice("no")}}
    assert parse_replacement_response(all_no, 1).index is None


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"model": "other", "answers": {"replaces_0": _choice("yes")}},
        {"model": JEV_MODEL, "answers": {}},
        {"model": JEV_MODEL, "answers": {"replaces_0": _choice("maybe")}},
        {"model": JEV_MODEL, "answers": {"replaces_0": _choice("yes")}},  # replaces_1 missing
    ],
)
def test_an_invalid_replacement_answer_is_undecided(body):
    assert parse_replacement_response(body, 2) is None


def test_the_tier_request_asks_only_the_tier():
    body = build_tier_request("my wifi password is in the drawer")
    assert list(body["questions"]) == ["tier"]
    assert parse_tier_response({"model": JEV_MODEL, "answers": {"tier": _choice("credential")}}) is (
        Sensitivity.CREDENTIAL
    )
    assert parse_tier_response({"model": JEV_MODEL, "answers": {"tier": _choice("nope")}}) is None


def test_a_judged_fact_gets_shape_checks_only():
    # Jev already judged it a lasting fact; no hypothetical, negation or replacement regex second-guesses it.
    for fact in ("I would love to live by the sea one day", "I no longer eat meat", "Actually my name is Sam"):
        assert judged_fact_capture(fact) is not None, fact
    for fact in ("Where do I live?", "", "remember that", "x" * 501):
        assert judged_fact_capture(fact) is None, fact


def test_a_bare_credential_mention_is_not_blocked_by_the_floor():
    # On the observer path, where Jev's tier answer decides.
    assert classify_sensitivity("I forgot my Netflix password", jev_checked=True) is Sensitivity.NORMAL
    assert classify_sensitivity("my Netflix password is hunter22", jev_checked=True) is Sensitivity.CREDENTIAL


# --- the observer: Jev decides contradiction -------------------------------------------------------------------------


def test_an_extra_preference_keeps_the_saved_one(tmp_path, monkeypatch):
    file, base = configured(tmp_path)
    jev = FakeJev(answers())  # every replacement question answered "no"
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _fake_fact(monkeypatch, "I prefer tea.")
        assert exchange(client, headers, "I prefer tea.", request_id="t1")[1] is not None
        _fake_fact(monkeypatch, "I like espresso.")
        _, change = exchange(client, headers, "Oh and I like espresso.", request_id="t2")

    assert change["kind"] == "memory_saved"
    assert _active(file) == ["I like espresso", "I prefer tea"]
    [(_, body)] = jev.replacement_calls()
    assert body["state"]["current_instruction"] == "I like espresso."
    assert '"I prefer tea"' in body["questions"]["replaces_0"]["instructions"]


def test_a_move_replaces_the_old_city_and_undo_restores_it(tmp_path, monkeypatch):
    file, base = configured(tmp_path)
    jev = FakeJev(answers(), replaces=("I live in Cairo",))
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _fake_fact(monkeypatch, "I live in Cairo.")
        assert exchange(client, headers, "I live in Cairo.", request_id="t1")[1] is not None
        _fake_fact(monkeypatch, "I moved to Dubai.")
        _, change = exchange(client, headers, "Actually I moved to Dubai.", request_id="t2")
        assert change["kind"] == "memory_updated"
        assert _active(file) == ["I moved to Dubai"]

        undone = client.post(f"/v1/changes/{change['id']}/undo")
        assert undone.status_code == 200, undone.text

    assert _active(file) == ["I live in Cairo"]


def test_two_facts_with_the_same_regex_slot_are_both_kept_when_jev_says_no(tmp_path, monkeypatch):
    # The subject slot calls both "my sister is ..."; Jev knows a doctor can be pregnant.
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _fake_fact(monkeypatch, "My sister is a doctor.")
        exchange(client, headers, "My sister is a doctor.", request_id="t1")
        _fake_fact(monkeypatch, "My sister is pregnant.")
        _, change = exchange(client, headers, "My sister is pregnant.", request_id="t2")

    assert change["kind"] == "memory_saved"
    assert _active(file) == ["My sister is a doctor", "My sister is pregnant"]


def test_an_invalid_replacement_answer_saves_nothing(tmp_path, monkeypatch):
    file, base = configured(tmp_path)
    jev = FakeJev(answers(), replacement={"model": JEV_MODEL, "answers": {}})
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _fake_fact(monkeypatch, "I live in Cairo.")
        exchange(client, headers, "I live in Cairo.", request_id="t1")
        _fake_fact(monkeypatch, "I moved to Dubai.")
        _, change = exchange(client, headers, "I moved to Dubai.", request_id="t2")

    assert change is None
    assert _active(file) == ["I live in Cairo"]


def test_jev_is_not_asked_about_replacement_when_nothing_is_saved(tmp_path, monkeypatch):
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _fake_fact(monkeypatch, "I live in Cairo.")
        assert exchange(client, headers, "I live in Cairo.")[1] is not None

    assert jev.replacement_calls() == [] and len(jev.observer_calls()) == 1


def test_a_bare_password_mention_reaches_jev_instead_of_being_blocked(tmp_path, monkeypatch):
    file, base = configured(tmp_path)
    jev = FakeJev(answers(fact="no"))
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _fake_fact(monkeypatch, "I forgot my Netflix password.")
        _, change = exchange(client, headers, "I forgot my Netflix password again.")

    assert change is None and len(jev.observer_calls()) == 1


# --- the tool's background save: Jev's tier ---------------------------------------------------------------------------


def _tier(choice):
    return {"model": JEV_MODEL, "answers": {"tier": _choice(choice)}}


@pytest.mark.parametrize(("tier", "saved"), [("credential", False), ("health", True), (None, True)])
def test_the_background_save_asks_jev_for_the_tier(tmp_path, tier, saved):
    cm, client, file, headers = started(tmp_path, "auto")
    jev = FakeJev(_tier(tier) if tier else None)
    client.app.state.ui_classifier = jev
    try:
        turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
        body = propose_in_background(client, headers, "My locker combination is in my notebook", "p1", turn_id)
        assert body["status"] == "saving", body
        result = save(client, headers, body["token"]).json()
        [(_, asked)] = jev.calls
        assert list(asked["questions"]) == ["tier"]
    finally:
        cm.__exit__(None, None, None)

    if saved:
        assert result["status"] == "saved" and active_contents(file) == ["My locker combination is in my notebook"]
    else:
        assert result["error"] == "MEMORY_SENSITIVE" and active_contents(file) == []
