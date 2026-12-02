"""Weather authorization: the model's chosen city (with its country) is looked up unless the user excluded it.

Pins the owner's call of 1 December: "Yes." to an offered city and a misheard city the model corrected were
refused with LOCATION_CONTEXT_REQUIRED and reported to the user as an empty lookup. Every refusal and lookup error
now carries a message for the model, and a refusal is recorded in tool_calls so a replay stays refused.
"""

import asyncio
import sqlite3
from contextlib import closing

import app.routes.worker as worker_module
import httpx
import pytest
from app.domain.weather_permissions import WEATHER_ERROR_MESSAGES, decide_weather_request, weather_error_body
from app.main import create_app
from app.services import weather
from app.services.weather import WeatherError, select_location, split_city
from fastapi.testclient import TestClient
from test_context_assembly import configured, start_turn

WEATHER = "/internal/agent/tool/weather"


@pytest.fixture(autouse=True)
def _weather_cache_is_isolated():
    weather.clear_weather_cache()
    yield
    weather.clear_weather_cache()


@pytest.fixture
def lookups(monkeypatch):
    calls = []

    async def fake(city, country=None):
        calls.append((city, country))
        return {"city": city, "country": country, "current": {"temperature_2m": 30}}

    monkeypatch.setattr(worker_module, "get_current_weather", fake)
    return calls


def _client(tmp_path):
    file, settings = configured(tmp_path)
    client = TestClient(create_app(settings))
    return file, client


def _session(client):
    owner = client.post("/v1/demo-session").json()["id"]
    chat = client.post("/v1/conversations").json()["id"]
    return owner, chat


def _call(client, headers, turn_id, request_id, city, country=None):
    response = client.post(
        WEATHER,
        headers=headers,
        json={"turn_id": turn_id, "request_id": request_id, "city": city, "country": country},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _tool_row(file, request_id):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT name, state, error_code FROM tool_calls WHERE request_id=?", (request_id,)).fetchone()


def test_yes_to_an_offered_city_is_looked_up(tmp_path, lookups):
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, first = start_turn(client, chat, owner, file, memories=(), text="What's the weather like?")
        offer = client.post(
            "/internal/agent/turn/finalize",
            headers=headers,
            json={"turn_id": first["turn_id"], "text": "Shall I check Kuwait City's weather?", "status": "completed"},
        )
        assert offer.status_code == 200, offer.text
        yes = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": "yes", "text": "Yes."})
        assert yes.status_code == 200, yes.text

        result = _call(client, headers, yes.json()["turn_id"], "yes:call-1", "Kuwait City", "KW")

    assert "error" not in result
    assert lookups == [("Kuwait City", "KW")]
    assert _tool_row(file, "yes:call-1") == ("get_current_weather", "completed", None)


def test_misheard_city_corrected_by_the_model_is_looked_up(tmp_path, lookups):
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, turn = start_turn(client, chat, owner, file, memories=(), text="No. I I meant to real in Arabia.")
        result = _call(client, headers, turn["turn_id"], "riyadh:call-1", "Riyadh", "SA")
    assert result["city"] == "Riyadh"
    assert lookups == [("Riyadh", "SA")]


# Deleted memories are erased (content blanked), so no location survives to match; only excluded and hidden ones
# keep text the guard can compare.
@pytest.mark.parametrize("status,exclusions", [("active", ("trip",)), ("hidden", ())])
def test_an_excluded_or_hidden_location_is_still_refused(tmp_path, lookups, status, exclusions):
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, turn = start_turn(
            client, chat, owner, file, memories=(("trip", "Trip to Tripoli", status),), exclusions=exclusions
        )
        refused = _call(client, headers, turn["turn_id"], "trip:call-1", "Tripoli", "LY")
    assert refused["error"] == "LOCATION_EXCLUDED"
    assert refused["message"] == WEATHER_ERROR_MESSAGES["LOCATION_EXCLUDED"]
    # The refusal never repeats the removed memory to the model.
    assert "Trip to" not in refused["message"]
    assert lookups == []


@pytest.mark.parametrize("city", ["", "   ", " , SA"])
def test_no_city_is_refused_with_a_message_to_ask(tmp_path, lookups, city):
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, turn = start_turn(client, chat, owner, file, memories=())
        refused = _call(client, headers, turn["turn_id"], "nocity:call-1", city)
    assert refused == weather_error_body("CITY_REQUIRED")
    assert "Ask the user which city" in refused["message"]
    assert lookups == []
    assert _tool_row(file, "nocity:call-1") == ("get_current_weather", "failed", "CITY_REQUIRED")


def test_a_refusal_is_recorded_and_its_replay_stays_refused(tmp_path, lookups):
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, turn = start_turn(
            client, chat, owner, file, memories=(("trip", "Trip to Tripoli", "active"),), exclusions=("trip",)
        )
        first = _call(client, headers, turn["turn_id"], "deny:call-1", "Tripoli")
        replay = _call(client, headers, turn["turn_id"], "deny:call-1", "Tripoli")
        conflict = client.post(
            WEATHER,
            headers=headers,
            json={"turn_id": turn["turn_id"], "request_id": "deny:call-1", "city": "Benghazi"},
        )
    assert first == replay == weather_error_body("LOCATION_EXCLUDED")
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "TOOL_OPERATION_CONFLICT"
    assert _tool_row(file, "deny:call-1") == ("get_current_weather", "failed", "LOCATION_EXCLUDED")
    with closing(sqlite3.connect(file)) as db:
        assert db.execute("SELECT COUNT(*) FROM tool_calls WHERE request_id='deny:call-1'").fetchone()[0] == 1
    assert lookups == []


def test_a_turn_without_frozen_location_evidence_fails_closed(tmp_path, lookups):
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, turn = start_turn(client, chat, owner, file, memories=())
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE turns SET snapshot='{}' WHERE id=?", (turn["turn_id"],))
        refused = _call(client, headers, turn["turn_id"], "legacy:call-1", "Tripoli")
        named = start_turn(
            client, chat, owner, file, memories=(), text="Weather in Tripoli?", session_id="s2", request_id="r2"
        )
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE turns SET snapshot='{}' WHERE id=?", (named[1]["turn_id"],))
        allowed = _call(client, named[0], named[1]["turn_id"], "legacy:call-2", "Tripoli")
    assert refused == weather_error_body("LOCATION_CONTEXT_REQUIRED")
    assert allowed["city"] == "Tripoli"
    assert lookups == [("Tripoli", None)]


@pytest.mark.parametrize(
    "code,places",
    [("AMBIGUOUS_LOCATION", ("Tripoli, Libya", "Tripoli, Lebanon")), ("LOCATION_NOT_FOUND", ())],
)
def test_lookup_errors_carry_a_message_and_replay_identically(tmp_path, monkeypatch, code, places):
    async def failing(city, country=None):
        raise WeatherError(code, places)

    monkeypatch.setattr(worker_module, "get_current_weather", failing)
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, turn = start_turn(client, chat, owner, file, memories=())
        first = _call(client, headers, turn["turn_id"], "err:call-1", "Tripoli")
        replay = _call(client, headers, turn["turn_id"], "err:call-1", "Tripoli")
    assert first == replay
    assert first["error"] == code and first["message"].startswith(WEATHER_ERROR_MESSAGES[code])
    for place in places:
        assert place in first["message"]
    assert _tool_row(file, "err:call-1") == ("get_current_weather", "failed", code)


def test_unavailable_weather_says_so_in_its_message(tmp_path, monkeypatch):
    async def unavailable(city, country=None):
        raise WeatherError("WEATHER_UNAVAILABLE")

    monkeypatch.setattr(worker_module, "get_current_weather", unavailable)
    file, client = _client(tmp_path)
    with client:
        owner, chat = _session(client)
        headers, turn = start_turn(client, chat, owner, file, memories=())
        result = _call(client, headers, turn["turn_id"], "down:call-1", "Tripoli")
    assert result == weather_error_body("WEATHER_UNAVAILABLE")
    assert "could not get the weather" in result["message"]


def test_every_weather_error_code_has_a_message():
    for code in ("CITY_REQUIRED", "LOCATION_EXCLUDED", "LOCATION_CONTEXT_REQUIRED", "LOCATION_NOT_FOUND"):
        assert weather_error_body(code)["message"] == WEATHER_ERROR_MESSAGES[code]
    assert weather_error_body("SOMETHING_NEW")["message"]


def test_included_memory_still_beats_an_exclusion_and_explicit_text_still_wins():
    from app.domain.weather_permissions import LocationEvidence

    trip = LocationEvidence("trip", "Trip to Tripoli")
    assert decide_weather_request(
        city="Tripoli", country="LY", user_text="Weather in Tripoli?", excluded=(trip,)
    ).allowed
    assert decide_weather_request(
        city="Tripoli", country="LY", user_text="What is the weather?", included=(trip,), excluded=(trip,)
    ).allowed


TRIPOLIS = [
    {"name": "Tripoli", "admin1": "Tripoli District", "country": "Libya", "country_code": "LY"},
    {"name": "Tripoli", "admin1": "North Governorate", "country": "Lebanon", "country_code": "LB"},
]


def test_city_without_country_is_ambiguous_and_lists_the_places():
    with pytest.raises(WeatherError, match="AMBIGUOUS_LOCATION") as caught:
        select_location(TRIPOLIS, None, "Tripoli")
    assert caught.value.places == ("Tripoli, Tripoli District, Libya", "Tripoli, North Governorate, Lebanon")


@pytest.mark.parametrize("country", ["LY", "ly", "Libya"])
def test_city_with_country_pins_the_place(country):
    assert select_location(TRIPOLIS, country, "Tripoli")["country_code"] == "LY"


def test_exact_name_beats_fuzzy_matches_in_the_same_country():
    results = [
        {"name": "Riyadh", "country": "Saudi Arabia", "country_code": "SA"},
        {"name": "Riyadh al Khabra", "country": "Saudi Arabia", "country_code": "SA"},
    ]
    assert select_location(results, "SA", "Riyadh")["name"] == "Riyadh"
    # Without a country the preference does not apply: a lone exact name must not win silently.
    with pytest.raises(WeatherError, match="AMBIGUOUS_LOCATION"):
        select_location(results, None, "riyadh")


def test_city_and_country_still_ambiguous_when_several_places_match():
    springfields = [
        {"name": "Springfield", "admin1": "Illinois", "country": "United States", "country_code": "US"},
        {"name": "Springfield", "admin1": "Missouri", "country": "United States", "country_code": "US"},
        {"name": "Springfield", "admin1": "Victoria", "country": "Australia", "country_code": "AU"},
    ]
    with pytest.raises(WeatherError, match="AMBIGUOUS_LOCATION") as caught:
        select_location(springfields, "US", "Springfield")
    assert caught.value.places == (
        "Springfield, Illinois, United States",
        "Springfield, Missouri, United States",
    )


def test_a_qualified_city_argument_reads_as_city_and_country():
    assert split_city("Riyadh, SA", None) == ("Riyadh", "SA")
    assert split_city("Riyadh", "SA") == ("Riyadh", "SA")
    assert split_city(" Riyadh ", None) == ("Riyadh", None)


def test_the_geocoder_is_asked_within_the_country_code(monkeypatch):
    searches = []
    client = httpx.AsyncClient

    def transport(request):
        if "geocoding" in request.url.host:
            searches.append(dict(request.url.params))
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Riyadh",
                            "latitude": 24.7,
                            "longitude": 46.7,
                            "country": "Saudi Arabia",
                            "country_code": "SA",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "current": {"temperature_2m": 30, "wind_speed_10m": 3, "weather_code": 0},
                "timezone": "Asia/Riyadh",
            },
        )

    monkeypatch.setattr(
        weather.httpx, "AsyncClient", lambda **kw: client(**kw, transport=httpx.MockTransport(transport))
    )
    result = asyncio.run(weather.get_current_weather("Riyadh, sa"))
    assert result["city"] == "Riyadh" and result["country"] == "Saudi Arabia"
    assert searches == [{"name": "Riyadh", "count": "5", "countryCode": "SA"}]
    asyncio.run(weather.close_weather_client())
