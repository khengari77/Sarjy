"""In-game Wordle intent: the grammar alone (before) against Jev's game question (after), on a labelled live set.

Usage: uv run python scripts/jev_wordle_eval.py --grammar-only          (free: the grammar numbers only)
       JEV_API_KEY=... uv run python scripts/jev_wordle_eval.py [--limit N] [--out PATH]   (paid Jev calls)

Every case is an utterance said while the Wordle popup is open, labelled guess, reveal, reset, quit, status, history
or other. Three predictions are scored:

- grammar: what the shipped grammar decides alone (``wordle_commands.command_kind`` with the game open, then the
  worker's own guess parser and close check);
- jev: Jev's confident game answer alone (the same request the API sends, ``wordle_open=True``);
- combined: what ships: a grammar hit acts at once; otherwise Jev's confident game action; otherwise a parsed guess.

The key is read only from the environment and never printed or stored. Never run in CI.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "voice-agent"))

import httpx  # noqa: E402
from app.domain.ui_routing import (  # noqa: E402
    WORDLE_GAME_OPTIONS,
    WORDLE_ROUNDS_GAME_OPTIONS,
    build_ui_request,
    evaluate_wordle_game,
    parse_ui_response,
)
from app.services.jev import JEV_ENDPOINT  # noqa: E402
from wordle_commands import command_kind, is_close_request  # noqa: E402
from wordle_tools import extract_guess  # noqa: E402

CASES = ROOT / "tests" / "fixtures" / "jev_wordle_live_cases.json"
LABELS = frozenset(WORDLE_GAME_OPTIONS)
ROUNDS_CASES = CASES.with_name("jev_wordle_rounds_game_live_cases.json")
ROUNDS_LABELS = frozenset(WORDLE_ROUNDS_GAME_OPTIONS)
# The grammar's command kinds, as game labels. "play" with the game open reads the board back, like status.
GRAMMAR_LABELS = {
    "remaining": "status",
    "play": "status",
    "guesses": "history",
    "quit": "quit",
    "reveal": "reveal",
    "reset": "reset",
    "guess": "guess",
}


def load_cases(limit: int | None, *, rounds: bool = False) -> list[dict[str, str]]:
    """Read and validate the fixture (``rounds``: the random-round one); a malformed row fails before a paid call."""
    labels = ROUNDS_LABELS if rounds else LABELS
    cases = json.loads((ROUNDS_CASES if rounds else CASES).read_text(encoding="utf-8"))[:limit]
    if not cases:
        raise SystemExit("no cases to run")
    bad = [
        index
        for index, case in enumerate(cases)
        if not isinstance(case, dict) or not isinstance(case.get("text"), str) or case.get("expected") not in labels
    ]
    if bad:
        raise SystemExit(f"fixture rows {bad} need a string 'text' and an 'expected' in {sorted(labels)}")
    return cases


def grammar_label(text: str) -> str:
    """What the grammar and the worker's parsers decide alone, with the game open and nothing pending."""
    kind = command_kind(text, answer_pending=False, wordle_active=True)
    if kind in GRAMMAR_LABELS:
        return GRAMMAR_LABELS[kind]
    if extract_guess(text) is not None:
        return "guess"
    if is_close_request(text):
        return "quit"
    return "other"


def combined_label(text: str, jev: str | None) -> str:
    """What ships: a grammar hit acts at once; then Jev's confident game action; then a parsed guess; else the model."""
    grammar = grammar_label(text)
    if grammar != "other":
        return grammar
    return jev if jev not in (None, "ERR") else "other"


def score(records: list[dict[str, object]], key: str) -> dict[str, object]:
    scored = [record for record in records if record.get(key) is not None]
    actions = [record for record in scored if record["expected"] not in ("guess", "other")]
    return {
        "n": len(scored),
        "correct": sum(record[key] == record["expected"] for record in scored),
        # A game action taken on an utterance that asked for none: the costly mistake.
        "false_actions": sum(
            record["expected"] in ("guess", "other") and record[key] not in ("guess", "other", "ERR")
            for record in scored
        ),
        "actions_right": f"{sum(record[key] == record['expected'] for record in actions)}/{len(actions)}",
        "errors": sum(record[key] == "ERR" for record in scored),
    }


def jev_label(client: httpx.Client, key: str, text: str, *, rounds: bool = False) -> tuple[str, int]:
    """Jev's confident game action ("guess"/"other" and unsure answers decide nothing), and the call's latency."""
    started = time.monotonic()
    try:
        response = client.post(
            JEV_ENDPOINT,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            json=build_ui_request(text, wordle_open=True, rounds=rounds),
        )
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        body = None
    elapsed = round((time.monotonic() - started) * 1000)
    result = parse_ui_response(body, wordle_open=True, rounds=rounds) if body else None
    if result is None or result.wordle_game is None:
        return "ERR", elapsed
    decision = evaluate_wordle_game(result)
    if decision is not None:
        return decision.action, elapsed
    # Not a game action: a guess still goes to the parser and the model, anything else to the model.
    return ("guess" if result.wordle_game.choice == "guess" else "other"), elapsed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--grammar-only", action="store_true", help="score the grammar alone; no paid calls")
    parser.add_argument("--rounds", action="store_true", help="the random-round cases and options (another word)")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    cases = load_cases(args.limit, rounds=args.rounds)
    key = "" if args.grammar_only else os.environ.get("JEV_API_KEY", "")
    if not args.grammar_only and not key:
        raise SystemExit("JEV_API_KEY is not set (or pass --grammar-only)")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)  # fail before the paid run, not after it
    records: list[dict[str, object]] = []
    latencies: list[int] = []
    try:
        with httpx.Client(timeout=5) as client:
            for case in cases:
                record: dict[str, object] = {
                    "text": case["text"],
                    "expected": case["expected"],
                    "grammar": grammar_label(case["text"]),
                }
                if key:
                    jev, elapsed = jev_label(client, key, case["text"], rounds=args.rounds)
                    latencies.append(elapsed)
                    record.update(jev=jev, combined=combined_label(case["text"], jev), ms=elapsed)
                records.append(record)
    finally:
        report: dict[str, object] = {
            "grammar": score(records, "grammar"),
            "jev": score(records, "jev"),
            "combined": score(records, "combined"),
            "cases_expected": len(cases),
            "complete": len(records) == len(cases),
            "cases": records,
        }
        if latencies:
            report["p50_ms"] = round(statistics.median(latencies))
        if args.out:
            args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name in ("grammar", "jev", "combined"):
        result = report[name]
        if result["n"]:  # type: ignore[index]
            print(f"{name}: {json.dumps(result)}")
    for record in records:
        wrong = [name for name in ("grammar", "combined") if name in record and record[name] != record["expected"]]
        if wrong:
            got = " ".join(f"{name}={record[name]}" for name in ("grammar", "jev", "combined") if name in record)
            print(f"MISS {record['text']!r} want={record['expected']} {got}")


if __name__ == "__main__":
    main()
