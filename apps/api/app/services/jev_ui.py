"""Jev UI-command classifier: one request, validated immutable result, never raises.

Reuses the routing client's circuit breaker and guard semantics.  Every failure
(missing key, circuit open, reservation denial, timeout, transport error, bad
status, malformed body) returns ``None`` so the turn proceeds to the main model.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Final, Protocol

import httpx

from app.domain.routing import JEV_MODEL, ReservationRequest
from app.domain.ui_routing import UiClassification, build_ui_request, parse_ui_response
from app.services.jev import (
    JEV_ENDPOINT,
    JevCircuitBreaker,
    ReservationCallback,
)

logger = logging.getLogger(__name__)

# Fixed prompt plus a short instruction; a conservative estimate for the audit record.
_ESTIMATED_INPUT_TOKENS: Final = 900

# Seven questions per request run slower than the routing call (live p90 ~700-830 ms, outliers 2-3 s).
UI_DEADLINE_SECONDS: Final = 1.2
# The budget reservation is a database round trip, not provider time: it has its own short bound so a slow
# database neither eats the provider deadline nor counts as a provider failure.
RESERVATION_DEADLINE_SECONDS: Final = 0.3
# Turns in a conversation are seconds apart; the library's default drops an idle connection after five.
KEEP_ALIVE: Final = httpx.Limits(max_connections=20, max_keepalive_connections=4, keepalive_expiry=60)


class UiClassifier(Protocol):
    """``wordle_open`` adds the Wordle game question and ``lesson_active`` the lesson question to the same request;
    callers pass each only when it is True."""

    async def classify(
        self, *, request_id: str, instruction: str, wordle_open: bool = False, lesson_active: bool = False
    ) -> UiClassification | None: ...


class JevUiClient:
    def __init__(
        self,
        api_key: str,
        reserve: ReservationCallback,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        deadline_seconds: float = UI_DEADLINE_SECONDS,
        circuit: JevCircuitBreaker | None = None,
        endpoint: str = JEV_ENDPOINT,
        tones: bool = False,
        rounds: bool = False,
    ):
        if not callable(reserve):
            raise TypeError("reserve must be an injected async callback")
        if deadline_seconds <= 0:
            raise ValueError("deadline_seconds must be positive")
        self._api_key = api_key or ""
        self._reserve = reserve
        self._transport = transport
        self._deadline = deadline_seconds
        self._circuit = circuit or JevCircuitBreaker(clock=clock)
        self._endpoint = endpoint
        self._client: httpx.AsyncClient | None = None
        # Tones (PERSONA_ENABLED) are fixed for the process, so every request of this client asks the same questions.
        self._tones = tones
        # So are random Wordle rounds (WORDLE_RANDOM_ENABLED): the daily family and the game's "another" choice.
        self._rounds = rounds

    @property
    def circuit(self) -> JevCircuitBreaker:
        return self._circuit

    async def classify(
        self, *, request_id: str, instruction: str, wordle_open: bool = False, lesson_active: bool = False
    ) -> UiClassification | None:
        if not instruction.strip():
            return None
        request = build_ui_request(
            instruction, wordle_open=wordle_open, tones=self._tones, lesson_active=lesson_active, rounds=self._rounds
        )
        body = await self._request(request_id, request, label="jev ui classification")
        if body is None:
            return None
        try:
            result = parse_ui_response(
                body, wordle_open=wordle_open, tones=self._tones, lesson_active=lesson_active, rounds=self._rounds
            )
        except ValueError:
            result = None
        if result is None:
            self._circuit.record_failure()
            logger.warning("jev ui classification failed: INVALID_RESPONSE")
            return None
        self._circuit.record_success()
        return result

    async def ask(self, request_id: str, body: dict) -> dict | None:
        """Send one validated provider body under the classifier's guards.

        Returns the parsed JSON object, or ``None`` for every ordinary failure.
        The caller owns semantic validation of the body.
        """
        data = await self._request(request_id, body, label="jev memory observer")
        if data is None:
            return None
        self._circuit.record_success()
        return data

    async def _request(self, request_id: str, body: dict, *, label: str) -> dict | None:
        if not self._api_key.strip():
            return None
        if self._circuit.is_open():
            return None
        reservation = ReservationRequest(
            request_id=request_id[:100] or "ui",
            provider="jev",
            model=JEV_MODEL,
            estimated_input_tokens=_ESTIMATED_INPUT_TOKENS,
            estimated_cost_micro_usd=1,
        )
        try:
            async with asyncio.timeout(RESERVATION_DEADLINE_SECONDS):
                try:
                    permitted = await self._reserve(reservation)
                except Exception:
                    permitted = False
        except TimeoutError:
            logger.warning("%s failed: RESERVATION", label)
            return None
        if not permitted:
            return None
        try:
            async with asyncio.timeout(self._deadline):
                response = await self._post(body)
        except TimeoutError:
            self._circuit.record_failure()
            logger.warning("%s failed: TIMEOUT", label)
            return None
        except httpx.HTTPError:
            self._circuit.record_failure()
            logger.warning("%s failed: PROVIDER_FAILURE", label)
            return None
        if response.status_code != 200:
            self._circuit.record_failure()
            logger.warning("%s failed: HTTP_%s", label, response.status_code)
            return None
        try:
            return response.json()
        except ValueError:
            self._circuit.record_failure()
            logger.warning("%s failed: INVALID_RESPONSE", label)
            return None

    async def warm(self) -> None:
        """Touch the shared client so the next classification reuses a live connection.

        A HEAD has no body, reserves no budget and never affects the circuit
        breaker; any failure is ignored because warm-up must not break a turn.
        """
        if not self._api_key.strip():
            return
        try:
            await self._connection().head(self._endpoint, headers={"Authorization": "Bearer " + self._api_key})
        except Exception:
            logger.debug("jev ui warm failed", exc_info=True)

    async def _post(self, body: dict) -> httpx.Response:
        headers = {"Authorization": "Bearer " + self._api_key, "Content-Type": "application/json"}
        try:
            return await self._connection().post(self._endpoint, headers=headers, json=body)
        except httpx.RemoteProtocolError:
            # The server had closed the idle connection; that says nothing about the provider. Same deadline.
            return await self._connection().post(self._endpoint, headers=headers, json=body)

    def _connection(self) -> httpx.AsyncClient:
        """One client for the process: a new TLS connection would cost every turn part of the deadline."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self._transport or httpx.AsyncHTTPTransport(limits=KEEP_ALIVE),
                timeout=httpx.Timeout(self._deadline),
                follow_redirects=False,
            )
        return self._client

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()


__all__ = ["UI_DEADLINE_SECONDS", "JevUiClient", "UiClassifier"]
