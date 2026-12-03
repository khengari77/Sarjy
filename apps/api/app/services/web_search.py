"""One DeepSeek web search over a shared connection pool (``WEB_SEARCH_ENABLED``).

``POST https://api.deepseek.com/v1/tools/search`` with the app's DeepSeek key. Every failure is a typed
``WebSearchError`` so the tool route can record it and tell the model plainly; nothing here touches the database.
"""

from typing import Any

import httpx

from app.domain.web_search import RESULT_COUNT, search_query, shape_results

SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
SEARCH_TIMEOUT_SECONDS = 4
SEARCH_LIMITS = httpx.Limits(max_keepalive_connections=4, keepalive_expiry=60)

_client: httpx.AsyncClient | None = None
_client_factory: Any = httpx.AsyncClient


class WebSearchError(Exception):
    """``SEARCH_UNAVAILABLE`` (provider, network or key problem), ``NO_RESULTS`` or ``QUERY_REQUIRED``."""


def _search_client() -> httpx.AsyncClient:
    """One connection pool per process, except while a test replaces the client class."""
    global _client, _client_factory
    factory = httpx.AsyncClient
    if _client is not None and factory is not _client_factory:
        _client = None
    if _client is None or _client.is_closed:
        _client = factory(timeout=SEARCH_TIMEOUT_SECONDS, limits=SEARCH_LIMITS)
        _client_factory = factory
    return _client


async def close_search_client() -> None:
    global _client
    client, _client = _client, None
    if client is not None:
        await client.aclose()


async def search_web(query: str, api_key: str) -> dict:
    """Search the web and return ``{"results": [...]}`` with at least one usable result, or raise."""
    sent = search_query(query)
    if not sent:
        raise WebSearchError("QUERY_REQUIRED")
    if not api_key:
        raise WebSearchError("SEARCH_UNAVAILABLE")
    try:
        response = await _search_client().post(
            SEARCH_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={"query": sent, "count": RESULT_COUNT},
        )
    except httpx.HTTPError as exc:
        raise WebSearchError("SEARCH_UNAVAILABLE") from exc
    if response.status_code == 404:
        raise WebSearchError("NO_RESULTS")
    if response.status_code != 200:
        raise WebSearchError("SEARCH_UNAVAILABLE")
    try:
        payload = response.json()
    except ValueError as exc:
        raise WebSearchError("SEARCH_UNAVAILABLE") from exc
    results = shape_results(payload)
    if not results:
        raise WebSearchError("NO_RESULTS")
    return {"results": results}


__all__ = ["SEARCH_URL", "WebSearchError", "close_search_client", "search_web"]
