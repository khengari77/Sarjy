"""Fail when the checked-in OpenAPI contract drifts from the FastAPI app."""

import argparse
import json
import sys
from functools import cache
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import export_contracts

DEFAULT_OPENAPI = ROOT / "packages/contracts/openapi.json"
FIX_COMMANDS = """\
Regenerate the contracts and commit the result:
  uv run python scripts/export_contracts.py
  pnpm dlx openapi-typescript@7.13.0 packages/contracts/openapi.json -o packages/contracts/api.d.ts"""


@cache
def generated_contract_text() -> str:
    return export_contracts.serialize_schema(export_contracts.build_schema())


def _keys(document: dict[str, Any], key: str) -> set[str]:
    value = document.get(key)
    return set(value) if isinstance(value, dict) else set()


def _schema_keys(document: dict[str, Any]) -> set[str]:
    components = document.get("components")
    schemas = components.get("schemas") if isinstance(components, dict) else None
    return set(schemas) if isinstance(schemas, dict) else set()


def _report_drift(committed: str, generated: str, path: Path) -> str:
    try:
        committed_document = json.loads(committed)
    except json.JSONDecodeError as error:
        return f"contract drift detected: {path} is not valid JSON ({error}).\n{FIX_COMMANDS}"
    if not isinstance(committed_document, dict):
        return f"contract drift detected: {path} is not a JSON object.\n{FIX_COMMANDS}"

    generated_document = json.loads(generated)
    lines = [f"contract drift detected: {path} does not match the FastAPI app."]
    for label, committed_keys, generated_keys in (
        ("paths", _keys(committed_document, "paths"), _keys(generated_document, "paths")),
        ("schemas", _schema_keys(committed_document), _schema_keys(generated_document)),
    ):
        added = sorted(generated_keys - committed_keys)
        removed = sorted(committed_keys - generated_keys)
        lines.append(f"{label}: +{len(added)} added, -{len(removed)} removed")
        for key in added:
            lines.append(f"  + {key}")
        for key in removed:
            lines.append(f"  - {key}")
    if _keys(committed_document, "paths") == _keys(generated_document, "paths") and _schema_keys(
        committed_document
    ) == _schema_keys(generated_document):
        lines.append("content changed within existing paths or schemas")
    lines.append(FIX_COMMANDS)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openapi", type=Path, default=DEFAULT_OPENAPI, help="OpenAPI file to check")
    args = parser.parse_args(argv)

    generated = generated_contract_text()
    try:
        committed = args.openapi.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        print(f"contract drift detected: {args.openapi} is missing or unreadable.\n{FIX_COMMANDS}", file=sys.stderr)
        return 1

    if committed == generated:
        return 0

    print(_report_drift(committed, generated, args.openapi), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
