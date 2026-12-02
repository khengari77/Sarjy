"""Live Jev background-observer evaluation (manual; never run in CI, makes quota calls).

Asks Jev the observer's three questions for each labelled turn and checks the Automatic-mode plan: "save" for a
lasting fact about the speaker or someone in their life, "skip" for chit-chat, moods, one-off events, tasks and
questions. Jev alone decides; no regex or extraction runs here.

Usage: PYTHONPATH=apps/api JEV_API_KEY=... uv run python scripts/jev_observer_eval.py
The key is read only from the environment and is never printed.
"""

from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path

import httpx
from app.domain.memory_observer import build_observer_request, observer_plan, parse_observer_response
from app.domain.memory_policy import Decision, classify_sensitivity
from app.services.jev_ui import JEV_ENDPOINT

CASES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "jev_observer_live_cases.json"


def main() -> None:
    key = os.environ.get("JEV_API_KEY", "")
    if not key:
        raise SystemExit("JEV_API_KEY is not set")
    cases = json.loads(CASES.read_text())
    correct = 0
    latencies: list[int] = []
    with httpx.Client(timeout=10) as client:
        for case in cases:
            started = time.monotonic()
            try:
                response = client.post(
                    JEV_ENDPOINT,
                    headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                    json=build_observer_request(case["text"]),
                )
                body = response.json() if response.status_code == 200 else None
            except (httpx.HTTPError, ValueError):
                body = None
            latencies.append(round((time.monotonic() - started) * 1000))
            answers = parse_observer_response(body) if body else None
            plan = observer_plan("auto", classify_sensitivity(case["text"]), answers, explicit=False)
            got = "save" if plan is Decision.SAVE else "skip"
            if got == case["expected"]:
                correct += 1
            else:
                detail = f"fact={answers.has_fact} tier={answers.tier.value}" if answers else "ERR"
                print(f"MISS {case['text']!r} want={case['expected']} got={got} ({detail})")
    ordered = sorted(latencies)
    print(
        f"correct {correct}/{len(cases)} latency ms: median {statistics.median(ordered):.0f} "
        f"p90 {ordered[int(len(ordered) * 0.9)]} max {ordered[-1]}"
    )


if __name__ == "__main__":
    main()
