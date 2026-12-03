import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPENAPI = ROOT / "packages/contracts/openapi.json"


def load_drift_check() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_contracts_drift", ROOT / "scripts/check_contracts_drift.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def drift_check() -> ModuleType:
    return load_drift_check()


def test_committed_contract_matches_the_app(drift_check):
    assert drift_check.main(["--openapi", str(OPENAPI)]) == 0


def test_modified_contract_fails_with_drift_summary(drift_check, tmp_path, capsys):
    document = json.loads(OPENAPI.read_text(encoding="utf-8"))
    removed_path = next(iter(document["paths"]))
    removed_schema = next(iter(document["components"]["schemas"]))
    del document["paths"][removed_path]
    del document["components"]["schemas"][removed_schema]
    modified = tmp_path / "openapi.json"
    modified.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    assert drift_check.main(["--openapi", str(modified)]) == 1

    output = capsys.readouterr().err
    assert "contract drift detected" in output
    assert removed_path in output
    assert removed_schema in output
    assert "uv run python scripts/export_contracts.py" in output
    assert "openapi-typescript@7.13.0" in output
