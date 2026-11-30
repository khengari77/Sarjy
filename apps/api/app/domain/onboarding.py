"""Pure rules for the first-run "Get started" checklist."""

from collections.abc import Iterable
from typing import Final, Literal

Step = Literal["weather", "command", "memory", "inspector"]
STEPS: Final[tuple[Step, ...]] = ("weather", "command", "memory", "inspector")


def ticked(existing: Iterable[object] | None, step: str) -> list[str]:
    """The steps after ticking ``step``, in checklist order; unknown or repeated steps change nothing."""
    have = {value for value in existing or () if isinstance(value, str) and value in STEPS}
    if step in STEPS:
        have.add(step)
    return [name for name in STEPS if name in have]


def complete(steps: Iterable[str]) -> bool:
    return set(STEPS) <= set(steps)


__all__ = ["STEPS", "Step", "complete", "ticked"]
