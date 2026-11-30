"""Pure rules for the per-user usage window: what a turn costs and what the window says now.

Sarjy tokens = every model call's completion tokens + its prompt tokens divided by ``input_divisor``. Spoken output
costs far more than prompt input, so output dominates; input still counts a little so many tiny turns are not free.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass


def sarjy_tokens(calls: Iterable[Mapping[str, int]], *, input_divisor: int) -> int:
    """The turn's cost over all its model calls (tool follow-ups included)."""
    if input_divisor < 1:
        raise ValueError("input_divisor must be at least 1")
    prompt = 0
    completion = 0
    for call in calls:
        prompt += max(0, int(call.get("prompt", 0)))
        completion += max(0, int(call.get("completion", 0)))
    return completion + prompt // input_divisor


@dataclass(frozen=True)
class WindowState:
    tokens_used: int
    limit: int
    resets_at: int | None  # epoch seconds; None when no window is open

    @property
    def exhausted(self) -> bool:
        return self.tokens_used >= self.limit

    @property
    def percent_used(self) -> int:
        return min(100, (self.tokens_used * 100) // self.limit)


def window_state(started_at: int | None, tokens_used: int, *, now: int, window_seconds: int, limit: int) -> WindowState:
    """The window as of ``now``: an expired or missing window is a fresh, empty one."""
    if started_at is None or now >= started_at + window_seconds:
        return WindowState(tokens_used=0, limit=limit, resets_at=None)
    return WindowState(tokens_used=tokens_used, limit=limit, resets_at=started_at + window_seconds)


__all__ = ["WindowState", "sarjy_tokens", "window_state"]
