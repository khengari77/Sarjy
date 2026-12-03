"""Live evaluation of Jev's answer to an open yes/no question (manual; never run in CI, makes paid-quota calls).

Usage: JEV_API_KEY=... PYTHONPATH=apps/api uv run python scripts/jev_answer_eval.py [--limit N] [--latency N] [--out P]

"Before" is the exact word sets alone (``parse_call_confirmation`` for "End the call?", ``parse_exclusion_confirmation``
for a memory change); "after" is what the command path does now: the exact words first, then Jev's confident answer
from the one UI request, dropped when Jev also heard some other request. ``--latency N`` times N paired requests with
and without the answer question, alternating, to check the extra question does not slow the turn.
The key is read only from the environment; nothing is printed or stored with it.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import statistics
import sys
import time
from pathlib import Path

import httpx
from app.domain.commands import parse_call_confirmation, parse_exclusion_confirmation
from app.domain.contracts import EndCall
from app.domain.ui_routing import (
    UiClassification,
    answer_decision,
    answered_family,
    build_ui_request,
    parse_ui_response,
)
from app.services.jev import JEV_ENDPOINT

CASES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "jev_answer_live_cases.json"
LABELS = ("yes", "no", "other")


def label(decision: bool | None) -> str:
    return "other" if decision is None else ("yes" if decision else "no")


def exact_labels(text: str) -> dict[str, str]:
    return {
        "call": label(parse_call_confirmation(text, asked=EndCall())),
        "memory": label(parse_exclusion_confirmation(text)),
    }


def jev_labels(text: str, result: UiClassification | None) -> dict[str, str]:
    """The decision each question gets now: exact words first, then Jev (see call_confirmations / commands)."""
    exact = exact_labels(text)
    family = answered_family(result)
    jev = answer_decision(result)
    return {
        "call": exact["call"] if exact["call"] != "other" else label(None if family not in (None, "end_call") else jev),
        "memory": exact["memory"] if exact["memory"] != "other" else label(None if family is not None else jev),
    }


def percentile(ordered: list[int], fraction: float) -> int:
    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))] if ordered else 0


def build_report(records: list[dict[str, object]]) -> dict[str, object]:
    def score(key: str) -> dict[str, object]:
        per = {expected: sum(r["expected"] == expected and r[key] == expected for r in records) for expected in LABELS}
        return {
            "correct": sum(r["expected"] == r[key] for r in records),
            "per_expected": per,
            # A yes heard where none was said, or a no heard as yes: the errors that would act wrongly.
            "wrong_action": sum(r[key] != "other" and r[key] != r["expected"] for r in records),
        }

    ordered = sorted(int(r["ms"]) for r in records)  # type: ignore[arg-type]
    return {
        "n": len(records),
        "counts": {expected: sum(r["expected"] == expected for r in records) for expected in LABELS},
        "errors": sum(bool(r["error"]) for r in records),
        "before_call": score("before_call"),
        "before_memory": score("before_memory"),
        "after_call": score("after_call"),
        "after_memory": score("after_memory"),
        "p50_ms": round(statistics.median(ordered)) if ordered else 0,
        "p90_ms": percentile(ordered, 0.9),
        "cases": records,
    }


def load_cases(limit: int | None) -> list[dict[str, str]]:
    cases = json.loads(CASES.read_text())[:limit]
    bad = [
        i
        for i, case in enumerate(cases)
        if not isinstance(case, dict) or not isinstance(case.get("text"), str) or case.get("expected") not in LABELS
    ]
    if not cases or bad:
        raise SystemExit(f"fixture rows {bad} need a string 'text' and an 'expected' of yes, no or other")
    return cases


def _post(client: httpx.Client, key: str, body: dict) -> tuple[dict | None, int]:
    started = time.monotonic()
    try:
        response = client.post(JEV_ENDPOINT, headers={"Authorization": "Bearer " + key}, json=body)
        data = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        data = None
    return data, round((time.monotonic() - started) * 1000)


def latency(client: httpx.Client, key: str, texts: list[str]) -> dict[str, object]:
    """Paired timings: the request with the answer question and the same request without it, alternating order."""
    timings: dict[str, list[int]] = {"with_answer": [], "without_answer": []}
    for index, text in enumerate(texts):
        full = build_ui_request(text)
        bare = copy.deepcopy(full)
        del bare["questions"]["answer"]
        order = [("with_answer", full), ("without_answer", bare)]
        for name, body in order if index % 2 == 0 else reversed(order):
            timings[name].append(_post(client, key, body)[1])
    return {
        name: {"n": len(values), "p50_ms": round(statistics.median(values)), "p90_ms": percentile(sorted(values), 0.9)}
        for name, values in timings.items()
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--latency", type=int, default=0, help="paired with/without timing requests")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    key = os.environ.get("JEV_API_KEY", "")
    if not key:
        raise SystemExit("JEV_API_KEY is not set")
    cases = load_cases(args.limit)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = []
    report: dict[str, object] = {}
    try:
        with httpx.Client(timeout=5) as client:
            for case in cases:
                data, ms = _post(client, key, build_ui_request(case["text"]))
                result = parse_ui_response(data) if data else None
                before, after = exact_labels(case["text"]), jev_labels(case["text"], result)
                record = {
                    "text": case["text"],
                    "expected": case["expected"],
                    "before_call": before["call"],
                    "before_memory": before["memory"],
                    "after_call": after["call"],
                    "after_memory": after["memory"],
                    "jev": None if result is None else f"{result.answer.choice}:{result.answer.probability:.2f}",
                    "family": None if result is None else result.family.choice,
                    "error": result is None,
                    "ms": ms,
                }
                records.append(record)
                if after["call"] != case["expected"] or after["memory"] != case["expected"]:
                    print(f"MISS {case['text']!r} want={case['expected']} got={after} jev={record['jev']}")
            report = build_report(records)
            if args.latency:
                report["latency"] = latency(client, key, [case["text"] for case in cases][: args.latency])
    finally:
        if args.out and records:
            report = report or build_report(records)
            report["complete"] = len(records) == len(cases)
            try:
                args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            except OSError as exc:
                print(f"could not write {args.out}: {exc}", file=sys.stderr)
    for key_name in ("before_call", "after_call", "before_memory", "after_memory"):
        score = report[key_name]
        print(f"{key_name:14} correct {score['correct']}/{report['n']} wrong_action {score['wrong_action']}")
    print(f"answer request p50 {report['p50_ms']} ms p90 {report['p90_ms']} ms, errors {report['errors']}")
    if "latency" in report:
        print(f"latency {report['latency']}")


if __name__ == "__main__":
    main()
