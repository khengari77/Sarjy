#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
output=$(mktemp)
trap 'rm -f "$output"' EXIT
status=0
# ty (Rust) checks the paths in [tool.ty.src]; error-on-warning in pyproject.toml makes a warning fail the run.
uv run --locked ty check "$@" >"$output" 2>&1 || status=$?
cat "$output"
if [[ "$status" -ne 0 ]]; then
  exit "$status"
fi
# Belt and braces: a warning printed with a zero exit (e.g. about configuration) still fails.
if grep -Ei '(^|[[:space:]])warning(\[|:)' "$output" >/dev/null; then
  echo 'Type checker warnings are errors.' >&2
  exit 1
fi
