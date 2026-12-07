"""Measure how much of the code base docs/codebase/ documents.

Two numbers per area, plus a stricter one for the hot paths (the code that runs on every voice turn):

* file coverage: the source path appears in the docs;
* symbol coverage: every top-level function/class (Python), every method of 8+ lines, and every exported TypeScript
  symbol appears in the docs in backticks (`name`, `name()` or `Class.name`).

    uv run python scripts/docs_coverage.py            # table, exit 1 below the thresholds
    uv run python scripts/docs_coverage.py --missing  # also list every undocumented symbol

The denominator is built with ast (Python) and a regex (TypeScript); `graft build` produces the same symbol list
under graft/ and is the research map the docs were written from.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "codebase"

AREAS: dict[str, list[str]] = {
    "api routes": ["apps/api/app/routes/*.py"],
    "api services": ["apps/api/app/services/*.py"],
    "api domain": ["apps/api/app/domain/*.py"],
    "api infrastructure": ["apps/api/app/infrastructure/*.py", "apps/api/app/*.py"],
    "voice worker": ["services/voice-agent/*.py"],
    "web (lib)": ["apps/web/src/lib/**/*.ts", "apps/web/src/lib/**/*.svelte"],
    "web (routes)": ["apps/web/src/routes/**/*.ts", "apps/web/src/routes/**/*.svelte", "apps/web/src/*.ts"],
    "migrations": ["migrations/versions/*.py"],
    "scripts": ["scripts/*.py"],
}

# Code that runs on every voice turn or on every call start. Held to 100%.
HOT = [
    "services/voice-agent/main.py",
    "services/voice-agent/generation.py",
    "services/voice-agent/held_stream.py",
    "services/voice-agent/speech_budget.py",
    "services/voice-agent/endpointing.py",
    "services/voice-agent/stream_completion.py",
    "services/voice-agent/provider_factory.py",
    "services/voice-agent/warm.py",
    "services/voice-agent/config.py",
    "apps/api/app/routes/worker.py",
    "apps/api/app/routes/voice.py",
    "apps/api/app/services/context_assembly.py",
    "apps/api/app/services/command_classification.py",
    "apps/api/app/services/commands.py",
    "apps/api/app/services/jev_ui.py",
    "apps/api/app/services/budget.py",
    "apps/api/app/services/memory_capture.py",
    "apps/api/app/infrastructure/timing.py",
    "apps/api/app/infrastructure/database.py",
    "apps/web/src/lib/voice/connection.ts",
    "apps/web/src/lib/voice/sessionAttempt.ts",
    "apps/web/src/lib/voice/greeting.ts",
    "apps/web/src/lib/proxyFetch.ts",
    "apps/web/src/lib/orb/orbState.ts",
]

THRESHOLDS = {"files": 0.98, "symbols": 0.90, "hot": 1.0}
SKIP = re.compile(r"(\.test\.|\.spec\.|__init__\.py$|/test/|\.d\.ts$)")
TS_EXPORT = re.compile(
    r"^export\s+(?:async\s+)?(?:function|const|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)", re.M
)


def collect(patterns: list[str]) -> list[Path]:
    out: set[Path] = set()
    for pattern in patterns:
        out.update(p for p in ROOT.glob(pattern) if p.is_file() and not SKIP.search(p.as_posix()))
    return sorted(out)


def python_symbols(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text())
    except SyntaxError:
        return []
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            names.append(node.name)
        elif isinstance(node, ast.ClassDef):
            names.append(node.name)
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                    length = (item.end_lineno or item.lineno) - item.lineno + 1
                    if length >= 8 and not (item.name.startswith("__") and item.name.endswith("__")):
                        names.append(f"{node.name}.{item.name}")
    return names


def symbols(path: Path) -> list[str]:
    if path.suffix == ".py":
        return python_symbols(path)
    if path.suffix == ".ts":
        return TS_EXPORT.findall(path.read_text())
    return []  # .svelte components are covered at file level


def docs_text() -> str:
    parts = [p.read_text() for p in sorted(DOCS.rglob("*.md"))]
    return "\n".join(parts)


def mentioned(name: str, text: str) -> bool:
    short = name.split(".")[-1]
    return bool(re.search(rf"`{re.escape(name)}(?:\(\))?`|`{re.escape(short)}(?:\(\))?`", text))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--missing", action="store_true", help="list undocumented files and symbols")
    args = parser.parse_args()
    if not DOCS.exists():
        print("docs/codebase/ does not exist", file=sys.stderr)
        return 1
    text = docs_text()
    rows: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    missing: list[str] = []
    hot_total = hot_hit = 0
    seen: set[Path] = set()
    for area, patterns in AREAS.items():
        for path in collect(patterns):
            if path in seen:
                continue
            seen.add(path)
            rel = path.relative_to(ROOT).as_posix()
            hit_file = rel in text
            rows[area]["files"] += 1
            rows[area]["files_hit"] += hit_file
            if not hit_file:
                missing.append(f"FILE   {rel}")
            for name in symbols(path):
                ok = mentioned(name, text)
                rows[area]["syms"] += 1
                rows[area]["syms_hit"] += ok
                if rel in HOT:
                    hot_total += 1
                    hot_hit += ok
                if not ok:
                    missing.append(f"SYMBOL {rel}::{name}{'  [HOT]' if rel in HOT else ''}")
    print(f"{'area':22} {'files':>11} {'symbols':>13}")
    tf = th = ts = tsh = 0
    for area, r in rows.items():
        f, fh, s, sh = r["files"], r["files_hit"], r["syms"], r["syms_hit"]
        tf, th, ts, tsh = tf + f, th + fh, ts + s, tsh + sh
        print(f"{area:22} {fh:4}/{f:<4} {fh / max(f, 1):5.0%} {sh:5}/{s:<5} {sh / max(s, 1):5.0%}")
    file_cov, sym_cov, hot_cov = th / max(tf, 1), tsh / max(ts, 1), hot_hit / max(hot_total, 1)
    print(f"{'TOTAL':22} {th:4}/{tf:<4} {file_cov:5.0%} {tsh:5}/{ts:<5} {sym_cov:5.0%}")
    print(f"{'HOT PATHS':22} {'':10} {hot_hit:5}/{hot_total:<5} {hot_cov:5.0%}")
    if args.missing:
        print("\n".join(missing))
    failed = file_cov < THRESHOLDS["files"] or sym_cov < THRESHOLDS["symbols"] or hot_cov < THRESHOLDS["hot"]
    if failed:
        print(f"below thresholds {THRESHOLDS}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
