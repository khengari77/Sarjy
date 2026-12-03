"""Live Jev contradiction evaluation (manual; never run in CI, makes quota calls).

For each labelled pair (a saved fact and a new one) it reports two verdicts on "does the new fact replace the saved
one?":

* before: the regex subject slots the save path used until R1 (same slot and a different parsed value replaces);
* after: Jev's replacement question, the one the background save now asks.

Usage: PYTHONPATH=apps/api JEV_API_KEY=... uv run python scripts/jev_contradiction_eval.py
The key is read only from the environment and is never printed.
"""

from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path

import httpx
from app.domain.memory_capture import parse_capture, resolve_subject
from app.domain.memory_observer import build_replacement_request, parse_replacement_response
from app.services.jev_ui import JEV_ENDPOINT

CASES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "jev_contradiction_live_cases.json"


def slot_replaces(saved: str, new: str) -> bool:
    """The pre-R1 rule: the saved row shares the new fact's subject slot and parses to a different value."""
    fresh, old = parse_capture(new), parse_capture(saved)
    if fresh is None or old is None or resolve_subject(new) != resolve_subject(saved):
        return False
    return old.value != fresh.value or old.negated != fresh.negated


def jev_replaces(client: httpx.Client, key: str, saved: str, new: str) -> tuple[bool | None, int]:
    """Jev's verdict (``None`` on any error) and the round trip in milliseconds."""
    started = time.monotonic()
    try:
        response = client.post(
            JEV_ENDPOINT,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            json=build_replacement_request(new, [saved]),
        )
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        body = None
    elapsed = round((time.monotonic() - started) * 1000)
    answer = parse_replacement_response(body, 1) if body else None
    return (None if answer is None else answer.index == 0), elapsed


def main() -> None:
    key = os.environ.get("JEV_API_KEY", "")
    if not key:
        raise SystemExit("JEV_API_KEY is not set")
    cases = json.loads(CASES.read_text())
    before = after = 0
    latencies: list[int] = []
    with httpx.Client(timeout=10) as client:
        for case in cases:
            expected = case["replaces"]
            slot = slot_replaces(case["saved"], case["new"])
            jev, elapsed = jev_replaces(client, key, case["saved"], case["new"])
            latencies.append(elapsed)
            before += slot == expected
            after += jev == expected
            if slot != expected or jev != expected:
                print(
                    f"{case['saved']!r} -> {case['new']!r}: want={expected} "
                    f"before={slot} after={'ERR' if jev is None else jev}"
                )
    ordered = sorted(latencies)
    print(f"before (subject slots) {before}/{len(cases)}  after (Jev) {after}/{len(cases)}")
    print(
        f"Jev latency ms: median {statistics.median(ordered):.0f} "
        f"p90 {ordered[int(len(ordered) * 0.9)]} max {ordered[-1]}"
    )


if __name__ == "__main__":
    main()
