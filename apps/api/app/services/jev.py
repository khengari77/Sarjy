"""Shared Jev plumbing: the endpoint, the reservation callback type and the circuit breaker.

The live Jev client is ``app.services.jev_ui.JevUiClient``; it injects its reservation callback and uses this
breaker. Question wording and answer parsing live in ``app.domain.ui_routing``.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Final

from app.domain.routing import ReservationRequest

JEV_ENDPOINT: Final = "https://api.typesafe.ai/v1/systemone"
DEFAULT_FAILURE_THRESHOLD: Final = 3
DEFAULT_BYPASS_SECONDS: Final = 300.0

ReservationCallback = Callable[[ReservationRequest], Awaitable[bool]]


class JevCircuitBreaker:
    """Three consecutive operational failures open a five-minute bypass window.

    Only provider/validation failures call ``record_failure``.  Local conditions
    (missing key, reservation denial, oversized instruction) neither send a
    request nor count.  Any valid vendor response, including a low-confidence
    decision, calls ``record_success`` and closes the counter.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        bypass_seconds: float = DEFAULT_BYPASS_SECONDS,
    ):
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be positive")
        if bypass_seconds <= 0:
            raise ValueError("bypass_seconds must be positive")
        self._clock = clock
        self._failure_threshold = failure_threshold
        self._bypass_seconds = bypass_seconds
        self._consecutive_failures = 0
        self._open_until: float | None = None

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures

    @property
    def open_until(self) -> float | None:
        return self._open_until

    def is_open(self) -> bool:
        return self._open_until is not None and self._clock() < self._open_until

    def record_failure(self) -> None:
        if self.is_open():
            return
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._failure_threshold:
            self._open_until = self._clock() + self._bypass_seconds
            self._consecutive_failures = 0

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._open_until = None
