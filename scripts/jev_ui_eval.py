"""Live Jev UI-command evaluation harness (manual; never run in CI, makes paid-quota calls).

Usage: JEV_API_KEY=... uv run python scripts/jev_ui_eval.py [--limit N] [--out PATH] [--tones] [--lessons]
``--tones`` asks the tone family and question too (PERSONA_ENABLED); without it the ``tone:`` cases are skipped.
``--lessons`` runs the lesson cases instead, asking the lesson question as during a lesson (LESSONS_ENABLED).
The key is read only from the environment; nothing is printed or stored with it.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from pathlib import Path

import httpx
from app.domain.ui_routing import (
    UiActionDecision,
    UiClarificationDecision,
    UiClassification,
    UiConfirmDecision,
    UiDecision,
    UiMemoryUndoDecision,
    UiToneRefusedDecision,
    UiVoiceGenderDecision,
    UiWordleOpenDecision,
    build_ui_request,
    evaluate_ui_classification,
    lesson_stop_heard,
    parse_ui_response,
)
from app.services.jev import JEV_ENDPOINT

CASES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "jev_ui_live_cases.json"
LESSON_CASES = CASES.with_name("jev_lesson_live_cases.json")
ROUNDS_CASES = CASES.with_name("jev_wordle_rounds_open_live_cases.json")
# confirm:<action> is a call control the application asks about first; it is never applied without a "yes".
ACTION_LABEL = re.compile(
    r"^(theme:(light|dark|system)|captions:(on|off)|speed:[+-]|voice:(male|female)|wordle:(open|daily)"
    r"|ShowHelp|OpenMemoryExplorer|ShowConversationHistory"
    r"|confirm:(EndCall|NewConversation|MuteMicrophone)|memory_mode:(off|ask|auto|default)|memory:undo"
    r"|tone:(serious|joyful|interested|proud|accepted|powerful|peaceful|intimate|optimistic|excited|amazed"
    r"|critical|default|refused)|lesson:stop)$"
)


def percentile(ordered: list[int], fraction: float) -> int:
    """Nearest-rank percentile over an already sorted list."""
    return ordered[min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))] if ordered else 0


def build_report(records: list[dict[str, object]]) -> dict[str, object]:
    expected_labels = sorted({str(record["expected"]) for record in records})
    per_expected = {
        label: {
            "n": sum(record["expected"] == label for record in records),
            "correct": sum(record["expected"] == label and record["got"] == label for record in records),
        }
        for label in expected_labels
    }
    ordered = sorted(int(record["ms"]) for record in records)  # type: ignore[arg-type]
    return {
        "n": len(records),
        "correct": sum(record["expected"] == record["got"] for record in records),
        # An error is neither a clean miss nor a clean pass: count it on its own so a dead key or a
        # timeout storm cannot look like a perfect run.
        "errors": sum(record["got"] == "ERR" for record in records),
        "false_triggers": sum(
            record["expected"] == "NONE" and record["got"] not in ("NONE", "ERR") for record in records
        ),
        # Right family of mistake but the wrong action ("theme:dark" expected, "theme:light" or "MULTI" got).
        "wrong_action": sum(
            record["expected"] not in ("NONE", "MULTI") and record["got"] not in ("NONE", "ERR", record["expected"])
            for record in records
        ),
        "missed": sum(record["expected"] not in ("NONE", "MULTI") and record["got"] == "NONE" for record in records),
        "multi_wrong": sum(
            record["expected"] == "MULTI" and record["got"] not in ("MULTI", "ERR") for record in records
        ),
        "per_expected": per_expected,
        "p50_ms": round(statistics.median(ordered)) if ordered else 0,
        "p95_ms": percentile(ordered, 0.95),
        "cases": records,
    }


def _valid_case(case: object) -> bool:
    if not isinstance(case, dict):
        return False
    expected = case.get("expected")
    return (
        isinstance(case.get("text"), str)
        and isinstance(expected, str)
        and (expected in ("NONE", "MULTI") or bool(ACTION_LABEL.match(expected)))
    )


def load_cases(
    limit: int | None, *, tones: bool = False, lessons: bool = False, rounds: bool = False
) -> list[dict[str, str]]:
    """Read and validate the fixture; a malformed row must fail before the first paid call.

    Without ``tones`` the request has no tone family, so the cases that expect a tone are left out. ``lessons`` reads
    the lesson fixture instead, and ``rounds`` the random-round fixture (today's daily by name, or any Wordle).
    """
    fixture = LESSON_CASES if lessons else ROUNDS_CASES if rounds else CASES
    cases = [
        case
        for case in json.loads(fixture.read_text())
        if tones or not (isinstance(case, dict) and str(case.get("expected", "")).startswith("tone:"))
    ][:limit]
    if not cases:
        raise SystemExit("no cases to run")
    bad = [i for i, case in enumerate(cases) if not _valid_case(case)]
    if bad:
        raise SystemExit(f"fixture rows {bad} need a string 'text' and an 'expected' of NONE, MULTI or a known label")
    return cases


def label(decision: UiDecision | None) -> str:
    if decision is None:
        return "NONE"
    if isinstance(decision, UiClarificationDecision):
        return "MULTI"
    if isinstance(decision, UiVoiceGenderDecision):
        return f"voice:{decision.gender}"
    if isinstance(decision, UiWordleOpenDecision):
        return "wordle:daily" if decision.daily else "wordle:open"
    if isinstance(decision, UiConfirmDecision):
        return f"confirm:{decision.action.kind}"
    if isinstance(decision, UiMemoryUndoDecision):
        return "memory:undo"
    if isinstance(decision, UiToneRefusedDecision):
        return "tone:refused"
    assert isinstance(decision, UiActionDecision)
    return _action_label(decision.action)


def outcome(result: UiClassification | None, *, lessons: bool = False) -> str:
    """The label one classification earns; during a lesson a confident stop decides it first."""
    if result is None:
        return "ERR"
    if lessons and lesson_stop_heard(result):
        return "lesson:stop"
    return label(evaluate_ui_classification(result))


def _action_label(action: object) -> str:
    kind = type(action).__name__
    if kind == "SetTheme":
        return f"theme:{action.theme}"  # type: ignore[attr-defined]
    if kind == "SetCaptionsVisible":
        return f"captions:{'on' if action.visible else 'off'}"  # type: ignore[attr-defined]
    if kind == "AdjustSpeakingSpeed":
        return f"speed:{'+' if action.delta > 0 else '-'}"  # type: ignore[attr-defined]
    if kind == "SetTone":
        return f"tone:{action.tone or 'default'}"  # type: ignore[attr-defined]
    if kind == "SetMemoryMode":
        return f"memory_mode:{action.mode or 'default'}"  # type: ignore[attr-defined]
    return kind


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--tones", action="store_true", help="ask the tone family and question (PERSONA_ENABLED)")
    parser.add_argument("--lessons", action="store_true", help="run the lesson cases with the lesson question")
    parser.add_argument("--rounds", action="store_true", help="run the random-round cases (WORDLE_RANDOM_ENABLED)")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    key = os.environ.get("JEV_API_KEY", "")
    if not key:
        raise SystemExit("JEV_API_KEY is not set")
    cases = load_cases(args.limit, tones=args.tones, lessons=args.lessons, rounds=args.rounds)
    if args.out:
        # Fail before the paid run, not after it: a bad path must not discard the results.
        args.out.parent.mkdir(parents=True, exist_ok=True)
    correct = 0
    latencies: list[int] = []
    records: list[dict[str, object]] = []
    write_failed = False
    try:
        with httpx.Client(timeout=5) as client:
            for case in cases:
                started = time.monotonic()
                body = None
                try:
                    response = client.post(
                        JEV_ENDPOINT,
                        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                        json=build_ui_request(
                            case["text"], tones=args.tones, lesson_active=args.lessons, rounds=args.rounds
                        ),
                    )
                    body = response.json() if response.status_code == 200 else None
                except (httpx.HTTPError, ValueError):
                    body = None
                latencies.append(round((time.monotonic() - started) * 1000))
                result = (
                    parse_ui_response(body, tones=args.tones, lesson_active=args.lessons, rounds=args.rounds)
                    if body
                    else None
                )
                got = outcome(result, lessons=args.lessons)
                records.append({"text": case["text"], "expected": case["expected"], "got": got, "ms": latencies[-1]})
                if got == case["expected"]:
                    correct += 1
                    continue
                gates = ""
                if result:
                    family = result.family.choice
                    detail = (
                        getattr(result, family, None)
                        if family in ("theme", "captions", "speed", "voice", "memory_mode")
                        else None
                    )
                    gates = (
                        f"route={result.route.choice}:{result.route.probability:.2f} "
                        f"family={family}:{result.family.probability:.2f}"
                        + (f" detail={detail.choice}:{detail.probability:.2f}" if detail else "")
                        + (f" tone={result.tone.choice}:{result.tone.probability:.2f}" if result.tone else "")
                        + (f" lesson={result.lesson.choice}:{result.lesson.probability:.2f}" if result.lesson else "")
                    )
                print(f"MISS {case['text']!r} want={case['expected']} got={got} {gates}")
    finally:
        # Written even when the run is interrupted, so paid results are never lost.
        if args.out:
            report = build_report(records)
            report["cases_expected"] = len(cases)
            report["complete"] = len(records) == len(cases)
            try:
                args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            except OSError as exc:  # never mask the exception that ended the run
                print(f"could not write {args.out}: {exc}", file=sys.stderr)
                write_failed = True
    ordered = sorted(latencies)
    print(
        f"correct {correct}/{len(cases)} latency ms: median {statistics.median(ordered):.0f} "
        f"p90 {ordered[int(len(ordered) * 0.9)]} max {ordered[-1]}"
    )
    if write_failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
