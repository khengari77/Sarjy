"""Malformed external responses are typed failures, never leaked payloads."""

import asyncio

import httpx
import pytest
from app.services import weather


@pytest.fixture(autouse=True)
def _weather_cache_is_isolated():
    weather.clear_weather_cache()
    yield
    weather.clear_weather_cache()


@pytest.mark.parametrize(
    "payload",
    [None, [], {"results": None}, {"results": [None]}, {"results": [{"name": "x", "latitude": None, "longitude": 0}]}],
)
def test_malformed_weather_is_typed(monkeypatch, payload):
    client = httpx.AsyncClient
    monkeypatch.setattr(
        weather.httpx,
        "AsyncClient",
        lambda **kw: client(**kw, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))),
    )
    with pytest.raises(weather.WeatherError, match="WEATHER_UNAVAILABLE"):
        asyncio.run(weather.get_current_weather("Tripoli"))


@pytest.mark.parametrize(
    "forecast",
    [
        None,
        [],
        {"current": None},
        {
            "current": {"temperature_2m": 20, "wind_speed_10m": 2, "weather_code": 0},
            "timezone": "Africa/Tripoli",
            "current_units": [],
        },
        {"current": {"temperature_2m": True}},
        {"current": {"temperature_2m": 20, "wind_speed_10m": 2, "weather_code": 0}, "timezone": []},
    ],
)
def test_malformed_forecast_is_typed(monkeypatch, forecast):
    client = httpx.AsyncClient

    def transport(request):
        body = (
            {"results": [{"name": "Tripoli", "latitude": 32, "longitude": 13}]}
            if "geocoding" in request.url.host
            else forecast
        )
        return httpx.Response(200, json=body)

    monkeypatch.setattr(
        weather.httpx, "AsyncClient", lambda **kw: client(**kw, transport=httpx.MockTransport(transport))
    )
    with pytest.raises(weather.WeatherError, match="WEATHER_UNAVAILABLE"):
        asyncio.run(weather.get_current_weather("Tripoli"))


def test_valid_weather_and_empty_search_keep_existing_semantics(monkeypatch):
    client = httpx.AsyncClient

    def transport(request):
        if "geocoding" in request.url.host:
            if request.url.params["name"] == "missing":
                return httpx.Response(200, json={"results": []})
            return httpx.Response(
                200, json={"results": [{"name": "Tripoli", "latitude": 32, "longitude": 13, "country": "Libya"}]}
            )
        return httpx.Response(
            200,
            json={
                "current": {"temperature_2m": 0, "wind_speed_10m": 0, "weather_code": 0},
                "timezone": "Africa/Tripoli",
            },
        )

    monkeypatch.setattr(
        weather.httpx, "AsyncClient", lambda **kw: client(**kw, transport=httpx.MockTransport(transport))
    )
    result = asyncio.run(weather.get_current_weather("Tripoli"))
    assert result["current"]["temperature_2m"] == 0
    assert result["city"] == "Tripoli"
    with pytest.raises(weather.WeatherError, match="LOCATION_NOT_FOUND"):
        asyncio.run(weather.get_current_weather("missing"))


def test_repeated_city_geocodes_once_and_reuses_the_client(monkeypatch):
    hosts = []
    clients = []
    client = httpx.AsyncClient

    def transport(request):
        hosts.append(request.url.host)
        if "geocoding" in request.url.host:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Tripoli",
                            "latitude": 32,
                            "longitude": 13,
                            "country": "Libya",
                            "country_code": "LY",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "current": {"temperature_2m": 20, "wind_speed_10m": 2, "weather_code": 0},
                "timezone": "Africa/Tripoli",
            },
        )

    def factory(**kw):
        clients.append(kw)
        return client(**kw, transport=httpx.MockTransport(transport))

    monkeypatch.setattr(weather.httpx, "AsyncClient", factory)

    async def run():
        first = await weather.get_current_weather("Tripoli", "LY")
        second = await weather.get_current_weather(" tripoli ", "ly")
        return first, second

    first, second = asyncio.run(run())
    assert first == second
    assert len(clients) == 1
    assert clients[0]["limits"].max_keepalive_connections == 4
    assert clients[0]["limits"].keepalive_expiry == 60
    assert hosts.count("geocoding-api.open-meteo.com") == 1
    assert hosts.count("api.open-meteo.com") == 2
