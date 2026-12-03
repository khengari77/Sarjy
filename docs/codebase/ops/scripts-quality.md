# Quality, hook and coverage scripts

The scripts on this page are the local quality gate and the tooling that decides what
the gate runs. `scripts/check_quality.sh` runs Ruff and the ty wrapper;
`.githooks/pre-commit` and `.githooks/pre-push` call it; `scripts/run_push_tests.sh`
adds test selection through `scripts/select_tests.py`. `scripts/docs_coverage.py` and
`scripts/diagnose_resources.py` are measurement tools, not gates in CI.

[Back to the ops index](README.md)

## `scripts/check_quality.sh`

- **Purpose**: the one command both Git hooks and a developer run for formatting and lint.
- **Usage**: `bash scripts/check_quality.sh` (no flags).
- **What it runs**, after `cd "$(git rev-parse --show-toplevel)"`:
  `uv run --locked ruff check .`, then `uv run --locked ruff format --check .`, then
  `bash scripts/check_types.sh`.
- **Inputs/outputs**: the working tree; Ruff's own report on stdout/stderr; exit status of
  the first failing step (`set -euo pipefail`).
- **Env vars**: none read directly.
- **Money / hosted services**: none; it reads the working tree and runs local tools only.
- **Who runs it**: `.githooks/pre-commit`, `.githooks/pre-push`, and developers
  (`CONTRIBUTING.md`, `STYLE.md`). Pinned by `tests/test_quality_hooks.py`.
- **Note**: it never rewrites files; `ruff format --check` only reports (`STYLE.md`).

## `scripts/check_types.sh`

- **Purpose**: the enforced type gate: ty (Rust, about 1 s), warnings are failures even
  when ty exits zero. It replaced strict mypy (about 8 s) on 3 Dec.
- **Usage**: `bash scripts/check_types.sh [ty args...]`; `"$@"` is forwarded to
  `uv run --locked ty check`.
- **What it does**: `cd` to the git root, capture ty's output into a temp file, print it,
  exit with ty's status when that is non-zero, then `grep -Ei '(^|[[:space:]])warning(\[|:)'`
  and exit 1 with `Type checker warnings are errors.` if any warning line appears.
- **Inputs/outputs**: `[tool.ty.src] include` in `pyproject.toml`
  (`apps/api/app/domain`, `services/voice-agent/generation.py`); ty's report.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: `scripts/check_quality.sh` and `.github/workflows/checks.yml`
  (`bash scripts/check_types.sh`). Pinned by `tests/test_quality_hooks.py`.
- **Why the warning rule**: `pyproject.toml` sets `error-on-warning`; the grep is a second
  guard for a warning printed with a zero exit, so warnings stay fatal (`STYLE.md`).

## `scripts/install_hooks.sh`

- **Purpose**: point this clone (and its linked worktrees) at the repository hooks without
  destroying hooks a developer already has.
- **Usage**: `bash scripts/install_hooks.sh`.
- **Behaviour**:
  - reads `git config --local --get core.hooksPath`; if it is set to anything other than
    `.githooks`, prints `Existing hooksPath (...) preserved; integrate the repository
    hooks manually.` and exits 1;
  - if `core.hooksPath` is unset and a real hook file exists in
    `$(git rev-parse --git-common-dir)/hooks/pre-commit` or `.../pre-push`, prints that the
    existing hook is preserved and exits 1;
  - otherwise runs `git config --local core.hooksPath .githooks` and prints that the
    setting also applies to linked worktrees.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: developers (`CONTRIBUTING.md`, `STYLE.md`). Pinned by
  `tests/test_quality_hooks.py`.

## `scripts/run_push_tests.sh`

- **Purpose**: the pre-push test step: refuse unsafe pushes, compute what the pushed
  commits change relative to `main`, and run only the selected pytest files plus one
  frontend command.
- **Usage**: invoked by `.githooks/pre-push` with the pre-push ref lines on stdin; not
  meant to be run by hand, but it behaves the same.
- **Preconditions it enforces**:
  - bash 4.4 or newer (`BASH_VERSINFO`), otherwise exit 1;
  - skips tag refs (`refs/tags/*`) and deletions (all-zero `local_sha`); with no entries
    left it exits 0;
  - every pushed SHA must resolve to `HEAD`, otherwise
    `Refusing to push <sha>: only HEAD (<head>) can be tested from this worktree.` and
    exit 1;
  - `git diff --quiet HEAD` must hold (no modified or staged tracked files);
  - no untracked files under `apps services scripts tests migrations packages infra
    .githooks` (`git ls-files --others --exclude-standard`).
- **How the change set is built**: for each ref, base = the remote SHA when it is an
  ancestor of the pushed SHA, else `git merge-base <sha> origin/main`. It diffs
  `base..sha`, diffs `merge-base(sha, origin/main)..sha`, and intersects the two with
  `sort -z | uniq -zd`, so files that arrived by merging `main` (already tested there) are
  not re-tested. A deleted `tests/*.py` file is reported on stderr.
- **Environment hygiene**: unsets every `GIT_*` variable from the environment plus
  `PYTEST_ADDOPTS`, `PYTEST_PLUGINS`, `PYTHONPATH`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD`,
  `PYTHONOPTIMIZE` before selecting and running.
- **What it runs** (three selector calls, then):
  - `uv run --locked python scripts/select_tests.py --root "$root" -- <changed...>` →
    pytest files; prints `Selected N test file(s).`, warns above 60, then
    `uv run --locked pytest -q -p no:cacheprovider <files>` (with `-n auto`, pytest-xdist, when more
    than 8 files are selected); prints
    `No Python tests selected.` when empty;
  - `... --web -- <changed...>` → changed `apps/web/src` sources; for an existing path it
    runs `pnpm --dir apps/web exec vitest related --run --passWithNoTests <paths relative
    to apps/web>`;
  - `... --web-unit -- <changed...>` → prints `1` when the full Vitest suite is needed, in
    which case it runs `pnpm --dir apps/web test:unit` (this branch wins over `--web`).
  - If either web branch will run, `apps/web/node_modules` must exist, else it exits 1
    with the install command.
- **Env vars**: none read by name; it deliberately clears the variables listed above.
- **Money / hosted services**: none; it runs ordinary pytest modules only (the PostgreSQL
  twins are excluded by the selector).
- **Who runs it**: `.githooks/pre-push`. Pinned by `tests/test_quality_hooks.py`.
- **Not run by it**: `*_postgres.py`, `tests/test_web_accounts.py`, Playwright suites and the full pytest suite (excluded by
  `scripts/select_tests.py` or never selected); "those run only in CI" per
  `CONTRIBUTING.md`.

## `scripts/select_tests.py`

- **Purpose**: pure, stdlib-only selector that maps a set of changed repo-relative paths to
  the pytest files, web sources, or "run the full Vitest suite" flag the pre-push hook
  needs. It imports nothing from the project so it works before the environment exists.
- **Usage**:
  - `python scripts/select_tests.py [--root PATH] [-- paths...]` → newline-separated test
    paths on stdout;
  - `--web` → newline-separated changed `apps/web/src/**/*.ts|.svelte` paths;
  - `--web-unit` → prints `1` when the full unit suite is required, nothing otherwise.
  - Paths are written with `os.fsencode`, one per line.
- **Inputs/outputs**: the paths given on the command line and the repository tree under
  `--root`; stdout as described; exit 0 always.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: `scripts/run_push_tests.sh`. Pinned by `tests/test_select_tests.py`.
- **Selection rules** (constants at the top of the file):
  - excluded from selection entirely: `tests/test_web_accounts.py` and any path ending `_postgres.py`;
  - `ALWAYS_TESTS` (`tests/test_architecture.py`,
    `tests/test_test_configuration.py`) are added whenever anything is selected or any
    Python/config path changed;
  - `CONFIG_ONLY_PATHS` (`tests/conftest.py`, `pyproject.toml`, `uv.lock`) select every
    non-excluded test; `alembic.ini` selects `tests/test_migrations.py`;
  - `migrations/` selects `tests/test_migrations.py` and any `tests/test_*_migrations.py`;
  - `.githooks/*` and `scripts/*.sh` select `tests/test_quality_hooks.py`; `infra/` selects
    `tests/test_worker_packaging.py`; `packages/contracts/` selects
    `tests/test_contracts.py` plus tests whose text mentions the file;
  - a changed module under `apps/api/app`, `services/voice-agent` or `scripts` selects
    tests importing it or any module in its transitive importer closure (imports are read
    with `ast`, including relative imports), plus route-path literal matches for tests
    importing `app.main`/`main`, plus `test_<stem>.py` / `test_<stem>_*.py`, plus (for
    `scripts/`) any test whose text mentions the path or file name;
  - fallbacks, tried in order when nothing but `ALWAYS_TESTS` matched: tests importing
    `app.main`/`main` that mention the module stem or a route literal, then
    `tests/test_contracts.py`, `tests/test_finalized_commands.py` and every
    `tests/test_worker_*.py`;
  - changed `tests/` files select themselves and the tests that import them; a
    non-Python file under `tests/` selects tests mentioning it, else `ALWAYS_TESTS`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `Selection` | Frozen dataclass result: `tests`, `web_files`, `web_unit`. |
| `_TestFile` | Parsed test file: path, text, import set (`None` when unparsable), module names. |
| `_Module` | Parsed source module: path, text, imports. |
| `_TestIndex` | Index of the eligible `tests/**.py` files and who imports each module. |
| `_TestIndex.importing` | Tests importing any module in a set (an unparsable test matches everything). |
| `_TestIndex.importing_test_modules` | Transitive closure of tests importing a set of test module names. |
| `_TestIndex.importing_selected` | Wraps the previous one for an already-selected set of test paths. |
| `_TestIndex.mentioning` | Tests whose source text contains any needle. |
| `_is_test_file` | True when the file name starts `test_`. |
| `_test_module_names` | The short and dotted module names a test file is importable as. |
| `_imports_or_none` | Parse imports, returning `None` on `SyntaxError`/`ValueError`. |
| `_imported_modules` | Cached `ast` walk that flattens `import`/`from ... import` into module names, including every parent package. |
| `_import_target` | Resolves a `from .x import y` target against the module name and level. |
| `_normalize` | Drops empty, `.` and `/` path parts and joins with `/`. |
| `_is_excluded` | Applies `EXCLUDED_TESTS` and the `_postgres.py` suffix. |
| `_is_python_or_config` | `.py`, `pyproject.toml` or `uv.lock`. |
| `_is_web_unit` | `apps/web/package.json`, `apps/web/pnpm-lock.yaml`, or a `vite.config.*`/`vitest.config.*`/`svelte.config.*` under `apps/web`. |
| `_module_name` | Maps a repo path in the three module trees to its import name (`app.` prefix for the API). |
| `_module_index` | Reads and parses every module under the three trees. |
| `_importers` | Reverse map: module name -> importers. |
| `_importer_closure` | Transitive importers of a module, stopping at `app.main`/`main` (`SPECIAL_IMPORTERS`). |
| `_route_needles` | String literals and f-string prefixes that start with `/` in a module. |
| `_route_tests` | Tests importing `app.main`/`main` whose text contains a route literal from the importer closure. |
| `_main_fallback` | First fallback: tests importing `app.main`/`main` that mention the module stem or its route literals. |
| `_final_fallback` | `tests/test_contracts.py`, `tests/test_finalized_commands.py`, all `tests/test_worker_*.py`. |
| `_named_tests` | `test_<stem>.py` and `test_<stem>_*.py` for a changed path. |
| `_is_web_source` | `apps/web/src/**` ending `.ts` or `.svelte`. |
| `_is_quality_path` | `.githooks/*` or a top-level `scripts/*.sh`. |
| `_contract_tests` | `tests/test_contracts.py` plus tests mentioning the contract file name. |
| `_module_tests` | Combines importer closure, route tests, named tests, `scripts/` mention matches and the two fallbacks. |
| `_config_tests` | All tests for `CONFIG_ONLY_PATHS`, `test_migrations.py` for `alembic.ini`. |
| `_path_tests` | One changed path -> selected tests (config, tests/, migrations, quality, infra, contracts, module). |
| `select_tests` | Builds the `Selection` for all changed paths and applies `ALWAYS_TESTS`. |
| `main` | argparse front end (`--root`, `--web`, `--web-unit`, positional paths) that prints the result. |

## `scripts/docs_coverage.py`

- **Purpose**: measure how much of the code base `docs/codebase/` documents, per area and
  for the hot paths, and optionally list every gap.
- **Usage**: `uv run python scripts/docs_coverage.py` prints a table and exits 1 below the
  thresholds; `--missing` also prints every undocumented file and symbol.
- **Inputs/outputs**: the source tree (denominator) and all `docs/codebase/**/*.md` files
  (numerator); a table on stdout, gap lines after it, `below thresholds {...}` on stderr.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: people updating the docs; no CI workflow calls
  it (`.github/workflows/checks.yml` has no such step).
- **Rules it implements**:
  - `AREAS` groups file globs (`api routes`, `api services`, `api domain`,
    `api infrastructure`, `voice worker`, `web (lib)`, `web (routes)`, `migrations`,
    `scripts`);
  - `SKIP` drops `*.test.*`, `*.spec.*`, `__init__.py`, `/test/` and `*.d.ts`;
  - Python symbols = every top-level `def`/`async def`/`class` plus each non-dunder class
    method of 8+ lines, recorded as `Class.method`; TypeScript = exported
    function/const/class/interface/type/enum names; `.svelte` counts at file level;
  - a symbol counts when `` `name` ``, `` `name()` `` or `` `Class.method` `` appears
    anywhere in the docs, and the short name after the last dot is accepted too;
  - `THRESHOLDS = {"files": 0.98, "symbols": 0.90, "hot": 1.0}`; `HOT` lists the 24
    files that run on every turn or call start and are held to 100%.
  - Because `docs_text` reads every `*.md` under `docs/codebase/`, any research notes
    left beside the final pages count toward the numerator; the final docs must pass on
    their own.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `collect` | Expands one area's globs into existing, non-skipped files. |
| `python_symbols` | `ast` extractor described above; a file that fails to parse contributes none. |
| `symbols` | Dispatch by suffix (`.py`, `.ts`, otherwise file-level only). |
| `docs_text` | Concatenates every `docs/codebase/**/*.md`, sorted by path. |
| `mentioned` | Backtick regex for the full name or its short form. |
| `main` | argparse (`--missing`), builds the table, prints gaps, applies the thresholds. |

## `scripts/diagnose_resources.py`

- **Purpose**: opt-in attribution for delayed `ResourceWarning`s: start `tracemalloc`,
  record unclosed SQLite/aiosqlite objects at every test boundary, map each allocation to
  the enclosing test function, then force one collection in a scoped
  `catch_warnings` block and tie the deferred warning to the object address.
- **Usage**:
  - `uv run python scripts/diagnose_resources.py --self-test` runs the deliberate-leak
    cases in `scripts/diagnostics/`;
  - `uv run python scripts/diagnose_resources.py <pytest targets...>` attributes resources
    for those targets (no targets implies the self-test);
  - `--depth INT` sets the tracemalloc frame depth (default 15).
- **Inputs/outputs**: pytest targets; the plugin report
  `=== resource diagnostics === ... === end resource diagnostics ===` through the
  terminal reporter, plus pytest's own exit code. In self-test mode the exit code is
  forced to `TESTS_FAILED` unless exactly one finding exists, attributed to
  `test_1_leak_origin`, classified `test defect`, with its warning seen in
  `test_2_later_collection`; outside self-test any finding sets the exit status to failed.
- **How the normal suite relates**: `filterwarnings = ["error"]` and no forced collection
  are deliberate (`pyproject.toml`); the diagnostic changes only the forced
  `gc.collect()` call and only for `ResourceWarning`.
- **Env vars**: none.
- **Money / hosted services**: none; no network.
- **Who runs it**: a developer tracing a resource warning. Its pure helpers are pinned by
  `tests/test_resource_diagnostics.py`; the case file itself is outside `testpaths`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `Origin` | Allocation site: path, line, function, and optional test path/function. |
| `Origin.label` | `path:line in function`. |
| `Origin.test_label` | `test_path::test_function` or `<unattributed>`. |
| `Finding` | One observed object: address, kind, origin, first/last node id, warning node ids. |
| `Finding.classification` | Delegates to `classify` for the origin path. |
| `classify` | `application defect` under `apps/`/`services/`, `test defect` under `tests/`/`scripts/`, else `timing-dependent observation`. |
| `relative` | Repo-relative path when possible, else the absolute path. |
| `_enclosing_function` | Innermost `ast` function spanning a line, cached per file; `<module>` when none. |
| `allocation_origin` | Latest repo frame of the tracemalloc traceback plus an enclosing `test_` frame, as an `Origin`. |
| `_sqlite_is_closed` | Probes `connection.total_changes`; a `ProgrammingError` means closed. |
| `_aiosqlite_handle` | Reads the private `_connection` attribute, treating a missing attribute as closed. |
| `unclosed_objects` | Yields unclosed aiosqlite wrappers and sqlite3 connections, skipping the one an aiosqlite wrapper owns and already-closed handles. |
| `_address` | Extracts a lowercase `0x...` address from a warning message. |
| `observe_objects` | Snapshots unclosed resources as primitives so the snapshot does not keep them alive. |
| `ResourceDiagnosticsPlugin` | pytest plugin that records at every teardown and reports at session end. |
| `ResourceDiagnosticsPlugin.pytest_runtest_teardown` | Hook wrapper: yield, then observe with the test's node id. |
| `ResourceDiagnosticsPlugin._observe` | Records new objects / last-seen ids; when a finding predates this test it runs the scoped collection and attributes warnings. |
| `ResourceDiagnosticsPlugin.pytest_sessionfinish` | Prints the report and fails the session per the self-test rules. |
| `ResourceDiagnosticsPlugin._self_test_failed` | The self-test acceptance rule described above. |
| `main` | argparse (`targets`, `--self-test`, `--depth`), starts/stops tracemalloc, calls `pytest.main`. |

## `scripts/diagnostics/test_resource_diagnostic_cases.py`

A deliberate-leak pytest module outside `testpaths` (its own docstring says so), used only
by `diagnose_resources.py`: `uv run python scripts/diagnose_resources.py --self-test` runs
it as the pytest target. `test_1_leak_origin` opens an aiosqlite connection, keeps it
alive in a reference cycle and allocates on the test's own line; `test_2_later_collection`
drops the last external reference so only the diagnostic boundary collection reclaims it;
`test_3_closed_control` closes one aiosqlite and one `sqlite3` connection to show they are
not reported.
