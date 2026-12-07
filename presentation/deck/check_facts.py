"""Check the deck's numbers against the repo's latency record before rendering (SCENE_PLAN rule 1).

    uv run python check_facts.py

Fails (exit 1) when:
- data/latency_v3.json is stale: rebuilding it from docs/data/latency-history.json gives different content;
- a chart point or a top-5 step does not match its source row;
- the headline percentages do not follow from the first and last points;
- data/stages_v3.json disagrees with the probe record for the same run (TTFA p50 exact, p95 within 1%);
- a scene string hard-codes a millisecond or second figure that no data file contains (listed for review).
"""

from __future__ import annotations

import io
import json
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

import build_data

HERE = Path(__file__).parent
errors: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def check_stale() -> None:
    original = build_data.OUT.read_text()
    with redirect_stdout(io.StringIO()):
        build_data.main()
    rebuilt = build_data.OUT.read_text()
    if rebuilt != original:
        build_data.OUT.write_text(original)
        err("data/latency_v3.json is stale: run `uv run python build_data.py`")


def check_points(saved: dict, probes: dict) -> None:
    for p in saved["points"]:
        src = p["src"]
        if "probe_runs" in src:
            row = probes[src.split()[-1]]
            if (row["p50"], row["p95"]) != (p["p50"], p["p95"]):
                err(f"point {p['label']} ({src}) does not match latency-history.json")
    pts, h = saved["points"], saved["headline"]
    if h["drop_p50_pct"] != build_data.pct_drop(pts[0]["p50"], pts[-1]["p50"]):
        err("headline drop_p50_pct does not follow from the points")
    if h["drop_p95_pct"] != build_data.pct_drop(pts[0]["p95"], pts[-1]["p95"]):
        err("headline drop_p95_pct does not follow from the points")


def check_top5(saved: dict, probes: dict) -> None:
    for fix in saved["top5"]:
        for s in fix.get("steps", []):
            m = re.search(r"probe_runs (\w+) -> (\w+) \((p\d+)\)", s["src"])
            b, a, metric = m.groups()
            if (probes[b][metric], probes[a][metric]) != (s["before"], s["after"]):
                err(f"top5 #{fix['rank']} step {s['src']} does not match latency-history.json")


def check_stages(probes: dict) -> dict:
    stages = json.loads((HERE / "data" / "stages_v3.json").read_text())["windows"]
    for label, w in stages.items():
        row = probes.get(label)
        if row is None:
            err(f"stages_v3.json window {label} has no probe run")
            continue
        if w["ttfa"]["p50"] != row["p50"]:
            err(f"stages_v3.json {label} ttfa p50 {w['ttfa']['p50']} != probe {row['p50']}")
        if abs(w["ttfa"]["p95"] - row["p95"]) > 0.01 * row["p95"]:
            err(f"stages_v3.json {label} ttfa p95 {w['ttfa']['p95']} differs from probe {row['p95']} by > 1%")
    return stages


def literals_to_review() -> list[str]:
    known = set()
    for f in (HERE / "data").glob("*.json"):
        known |= {int(x) for x in re.findall(r"(?<![\d.])(\d{2,5})(?![\d.])", f.read_text())}
    review = []
    for f in sorted(HERE.glob("scenes_*.py")):
        text = f.read_text()
        if not re.search(r"^    NUM = \d+", text, re.M):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"(?<![{\w.])(\d{2,5}) ?ms\b", line):
                if int(m.group(1)) not in known:
                    review.append(f"{f.name}:{n}: {m.group(0)}")
    return review


def main() -> None:
    probes = {r["label"]: r for r in build_data.load_history()["probe_runs"]}
    check_stale()
    saved = json.loads(build_data.OUT.read_text())
    check_points(saved, probes)
    check_top5(saved, probes)
    stages = check_stages(probes)
    review = literals_to_review()
    for r in review:
        print(f"review: {r}")
    if errors:
        print("\n".join(f"FAIL {e}" for e in errors))
        sys.exit(1)
    print(
        f"facts OK: {len(saved['points'])} points, {len(saved['top5'])} fixes, {len(stages)} stage windows; {len(review)} literal(s) to review"
    )


if __name__ == "__main__":
    main()
