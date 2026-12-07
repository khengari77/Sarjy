"""Build deck/data/latency_v3.json from the repo's latency record.

Sources:
- docs/data/latency-history.json (probe_runs and worker_runs, server clock)
- docs/latency-progress.md for the 29 and 30 Nov benchmark rows (not in the JSON)

Every point keeps its source so check_facts.py can trace each on-screen number.
Run: uv run python build_data.py
"""

from __future__ import annotations

import json
from pathlib import Path

DECK = Path(__file__).resolve().parent
REPO = DECK.parents[1]
HISTORY = REPO / "docs" / "data" / "latency-history.json"
OUT = DECK / "data" / "latency_v3.json"

# Chart points, in time order. kind: "real" = production traffic, "bench" = the
# scripted 6 x 20 benchmark. All values are server-clock TTFA (turn_metrics.ttfa_ms).
POINTS = [
    # (date label, source key, kind, short note)
    ("24 Nov", ("worker", "11-24", "06:00"), "real", "first record, before latency work"),
    ("24 Nov late", ("worker", "11-24", "23:00"), "real", "after the 24 Nov fixes"),
    ("25 Nov", ("worker", "11-25", "08:00"), "real", "next morning"),
    ("29 Nov", ("doc", 1769, 3376, 118, "#363"), "bench", "first scripted run"),
    ("30 Nov", ("doc", 2171, 4819, 114, "#382"), "bench", "regression: usage check on every turn"),
    ("1 Dec", ("probe", "1201a"), "bench", "regression fixed"),
    ("1 Dec", ("probe", "1201c"), "bench", "memory saves after the reply"),
    ("1 Dec", ("probe", "1201d"), "bench", "Deepgram EU host"),
    ("1 Dec", ("probe", "1201f"), "bench", "speculative start on"),
    ("2 Dec", ("probe", "1202a"), "bench", "database in the Netherlands"),
    ("2 Dec", ("probe", "1202b"), "bench", "exact speculation on every turn"),
    ("7 Dec", ("probe", "1207"), "bench", "today"),
]

# The five fixes. before/after values are the same metric on the same clock.
# marker: index in POINTS where the fix shows up first on the chart.
TOP5 = [
    {
        "rank": 1,
        "title": "Start the model before the context arrives",
        "mechanism": "Guess the context, start the model, check the guess",
        "metric": "typical wait",
        "steps": [("1201d", "1201f", "p50"), ("1202a", "1202b", "p50")],
        "extra": "prediction exact on 220 of 220 turns in the shadow run",
        "evidence": "A",
        "prs": "#393-#398, #423-#427",
        "code": "services/voice-agent/speculation.py",
        "marker": 8,
    },
    {
        "rank": 2,
        "title": "Decide sooner that you stopped talking",
        "mechanism": "Silence before end of turn: 0.55 s to 0.30 s",
        "metric": "end of turn",
        "before": 577,
        "after": 391,
        "unit": "ms",
        "src": "#354 body (292 turns) vs #363 (118 turns)",
        "evidence": "A",
        "prs": "#354",
        "code": "services/voice-agent/config.py",
        "marker": 3,
    },
    {
        "rank": 3,
        "title": "Put every hop in the same region",
        "mechanism": "Deepgram EU host, then the database moved next to the app",
        "metric": "slow tail",
        "steps": [("1201c", "1201d", "p95"), ("1201h", "1202a", "p95")],
        "evidence": "A",
        "prs": "#392, #394, database move",
        "code": "services/voice-agent/config.py",
        "marker": 7,
    },
    {
        "rank": 4,
        "title": "Fewer database trips when a turn starts",
        "mechanism": "12 statements to 3; no wait for the budget check",
        "metric": "turn start",
        "before": 803,
        "after": 584,
        "unit": "ms",
        "src": "#222 (live) vs #363 (118 turns); statement counts in tests",
        "evidence": "B",
        "prs": "#233-#261, #357",
        "code": "apps/api/app/routes/worker.py",
        "marker": 1,
    },
    {
        "rank": 5,
        "title": "Save memories after the reply",
        "mechanism": "A save took 3.7-10.5 s inside the turn; now it runs after",
        "metric": "slow tail",
        "steps": [("1201a", "1201c", "p95")],
        "evidence": "A",
        "prs": "#387-#390",
        "code": "apps/api/app/services/memory_save.py",
        "marker": 6,
    },
]


def load_history() -> dict:
    return json.loads(HISTORY.read_text())


def resolve(key: tuple, hist: dict) -> dict | None:
    kind = key[0]
    if kind == "worker":
        for row in hist["worker_runs"]:
            if row["date"] == key[1] and row["label"] == key[2]:
                return {
                    "p50": row["p50"],
                    "p95": row["p95"],
                    "n": None,
                    "src": f"latency-history.json worker_runs {key[1]} {key[2]}",
                }
    elif kind == "probe":
        for row in hist["probe_runs"]:
            if row["label"] == key[1]:
                return {
                    "p50": row["p50"],
                    "p95": row["p95"],
                    "n": row.get("n"),
                    "src": f"latency-history.json probe_runs {key[1]}",
                }
    elif kind == "doc":
        return {"p50": key[1], "p95": key[2], "n": key[3], "src": f"docs/latency-progress.md ({key[4]})"}
    return None


def pct_drop(before: float, after: float) -> int:
    return round(100 * (before - after) / before)


def main() -> None:
    hist = load_history()
    probes = {r["label"]: r for r in hist["probe_runs"]}

    points = []
    for label, key, kind, note in POINTS:
        val = resolve(key, hist)
        if val is None:
            print(f"warning: no data for {label} ({key}); skipped")
            continue
        points.append({"label": label, "kind": kind, "note": note, **val})

    first, last = points[0], points[-1]
    headline = {
        "from": {"p50": first["p50"], "p95": first["p95"], "label": first["label"]},
        "to": {"p50": last["p50"], "p95": last["p95"], "label": last["label"], "n": last["n"]},
        "drop_p50_pct": pct_drop(first["p50"], last["p50"]),
        "drop_p95_pct": pct_drop(first["p95"], last["p95"]),
        "caveat": "first production hour (about 8 turns) vs a scripted run of about 110 turns",
        "if_asked": {
            "264_baseline": {"p50": 2220, "p95": 3110, "n": 56, "src": "#264 body"},
            "first_probe_client_clock": {
                "p50": 4678,
                "p95": 6634,
                "n": 20,
                "src": "latency-history.json probe_runs after",
            },
        },
    }

    top5 = []
    for fix in TOP5:
        item = {k: v for k, v in fix.items() if k != "steps"}
        if "steps" in fix:
            item["steps"] = []
            for b, a, metric in fix["steps"]:
                if b not in probes or a not in probes:
                    raise SystemExit(f"missing probe run {b} or {a}")
                item["steps"].append(
                    {
                        "before": probes[b][metric],
                        "after": probes[a][metric],
                        "unit": "ms",
                        "src": f"latency-history.json probe_runs {b} -> {a} ({metric})",
                    }
                )
        # Marker index refers to POINTS; map it to the kept points list.
        wanted = POINTS[fix["marker"]][0], POINTS[fix["marker"]][3]
        item["marker"] = next((i for i, p in enumerate(points) if (p["label"], p["note"]) == wanted), None)
        top5.append(item)

    out = {
        "clock": "server (turn_metrics.ttfa_ms)",
        "aims": {"p50": 1500, "p95": 2500, "src": "owner, 29 Nov (docs/latency-progress.md)"},
        "points": points,
        "headline": headline,
        "top5": top5,
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(
        f"wrote {OUT.relative_to(REPO)}: {len(points)} points, "
        f"-{headline['drop_p50_pct']}% typical, -{headline['drop_p95_pct']}% slow tail"
    )


if __name__ == "__main__":
    main()
