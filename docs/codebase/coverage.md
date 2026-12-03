# Documentation coverage

`scripts/docs_coverage.py` measures how much of the code base the pages under
`docs/codebase/` mention. It reports file coverage, symbol coverage and a
stricter hot-path number, and exits non-zero when a number falls below the
threshold the script defines. Use it as a gap finder, not as proof that prose is
correct: the check reads text, so a backticked name in the wrong sentence still
counts.

## Running the check

Run from the repository root:

```sh
python3 scripts/docs_coverage.py
python3 scripts/docs_coverage.py --missing
```

The script uses only the standard library, so `python3` is enough. If the
repository is already set up with `uv`, `uv run python scripts/docs_coverage.py`
is equivalent.

The default output is a table with one row per area in `AREAS`, followed by a
`TOTAL` row and a `HOT PATHS` row. Each row shows how many files and symbols
were found and how many are mentioned in the documentation. A clean run exits
zero; a run below any threshold prints the thresholds to standard error and
exits non-zero.

`--missing` adds one line per gap:

- `FILE   <repo-relative path>` when the path never appears in the docs;
- `SYMBOL <repo-relative path>::<name>` when the name never appears in
  backticks, with a `[HOT]` marker when the file is on a hot path.

The output can be large, so filter it by the area you are editing, for example:

```sh
python3 scripts/docs_coverage.py --missing | grep 'api/services'
```

## What counts as covered

The script builds a denominator from source globs, then searches the
concatenated text of every `.md` file under `docs/codebase/`. The score must
hold using only the final documentation pages: research notes are removed
before merge, so coverage must not rely on them.

- **File coverage**: a file is covered when its repository-relative path appears
  anywhere in the documentation text. A path named in a table or a source link
  counts.
- **Python symbols**: every top-level function, async function and class, plus
  each non-dunder class method of at least eight lines, recorded as
  `Class.method`.
- **TypeScript symbols**: every exported `function`, `const`, `class`,
  `interface`, `type` or `enum` name matched by the export pattern.
- **Svelte components**: counted at file level; their internals are not
  separate symbols.
- **Skipped files**: test and spec files, `__init__.py`, paths under a `test/`
  directory and `.d.ts` files are excluded from the denominator.

A symbol counts when its name appears in backticks anywhere in the docs, in one
of three forms: `` `name` ``, `` `name()` `` or `` `Class.method` ``. The short
name after the last dot is accepted too, so a method can be documented by its
unqualified name when the surrounding text makes the class clear. The check does
not know whether the sentence describes the right behaviour; a reviewer still
has to read it.

## Hot paths and thresholds

`HOT` lists the files that run on every voice turn or every call start:
the worker's turn and provider modules, the API's worker and voice routes, the
context, command, budget and memory-capture services, the database and timing
infrastructure, and the browser's voice connection, session attempt, greeting,
proxy and orb-state modules. Every symbol in those files must be documented, so
a change to a hot module is the easiest way to break the check.

`THRESHOLDS` holds one ratio for files, one for symbols and one for hot paths.
Overall file and symbol coverage allow a small gap; the hot-path ratio does not.
The script compares the computed ratios to those thresholds and fails the run
when any is lower. Read the current values from the script rather than copying
them into a document, because the check and the policy can change together.

## Keeping the docs current when code changes

1. **Rename or delete a symbol.** Update the owning area page in the same
   change. The old backticked name no longer helps, and the new name is missing
   until it appears.
2. **Add a function, class, exported constant or interface.** Add a row to the
   area's symbol table or a sentence in the walkthrough, with the name in
   backticks. Methods of eight or more lines are counted, so a large new method
   needs its own mention.
3. **Add a source file.** Name its repository-relative path in the area README
   or a focused page, and add it to the file table if the area has one. File
   coverage is path-based.
4. **Add a new area.** Add it to the twelve-area table in
   [README.md](README.md) and to the area's own `README.md`; the coverage script
   only knows the globs in its `AREAS` map.
5. **Run the check before opening a review.** Use
   `python3 scripts/docs_coverage.py --missing` and fix the entries for the
   files you touched. A clean whole-repository run is stronger, but a local
   filter is enough to find your own regressions.
6. **Do not game the count.** A backticked name in an unrelated list satisfies
   the script but not the reader. The goal is that an engineer can find the
   symbol and understand its inputs, outputs and failure behaviour.

## The link check

`tests/test_documentation.py` keeps the pages navigable. Run it with the Python
test suite:

```sh
uv run pytest -q tests/test_documentation.py
```

It has two checks:

- `test_local_markdown_links_resolve` walks every Markdown file in the
  repository (excluding build, virtual-environment and cache directories),
  extracts local link targets, ignores `http://`, `https://`, `mailto:` and
  pure fragments, and fails if a relative target does not exist. Links are
  resolved from the file that contains them.
- `test_retired_status_phrases_are_gone` rejects a small list of phrases that
  described a transient branch state. Documentation must describe what the code
  does, not what a branch was waiting for.

Run this test after moving, renaming or deleting a page, and after changing a
link target. A broken link fails the test even when the prose is correct.

## Related pages

- [README.md](README.md) for the navigation table.
- [architecture.md](architecture.md) and [turn-lifecycle.md](turn-lifecycle.md)
  for the flows the hot paths implement.
- [ops/tests.md](ops/tests.md) for the full test layout.
