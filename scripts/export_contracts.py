"""Export public API schemas without booting services or making provider calls."""

import json
import sys
from pathlib import Path
from typing import Any

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "apps/api"))
from app.config import Settings
from app.domain.contracts import contract_components
from app.main import create_app


def build_schema() -> dict[str, Any]:
    app = create_app(Settings(_env_file=None))
    schema = app.openapi()
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    components.update(contract_components())
    return schema


def serialize_schema(schema: dict[str, Any]) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    target = root / "packages/contracts/openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize_schema(build_schema()), encoding="utf-8")


if __name__ == "__main__":
    main()
