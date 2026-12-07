#!/usr/bin/env bash
# Render every scene. Usage: ./render_all.sh [preview|full|lint] [jobs]
#   preview: 960x540 @ 15 fps (DECK_PREVIEW=1), full: 1920x1080 @ 30 fps. Default jobs = 3.
#   lint:    every catalogued scene at -ql with SARJY_LAYOUT_CHECK=1; prints PASS/FAIL per scene.
set -euo pipefail
cd "$(dirname "$0")"
.venv/bin/python check_facts.py || { echo "check_facts failed: fix the numbers first"; exit 1; }
mode="${1:-preview}"; jobs="${2:-3}"
if [ "$mode" = preview ]; then export DECK_PREVIEW=1; q=-ql; else q=-qh; fi
list_scenes() {
  grep -H -E '^class [A-Za-z0-9_]+\(Deck\):' scenes_*.py | sed -E 's/^(scenes_[a-z0-9_]+\.py):class ([A-Za-z0-9_]+)\(Deck\):/\1 \2/'
}
if [ "$mode" = lint ]; then
  scenes=$(list_scenes | while read -r file cls; do
    grep -qE '^    NUM = [0-9]+' "$file" && printf '%s %s\n' "$file" "$cls" || true
  done)
  out=$(printf '%s\n' "$scenes" | xargs -P "$jobs" -L1 bash -c '
    export SARJY_LAYOUT_CHECK=1
    if .venv/bin/manim render -ql --disable_caching --media_dir media/_lint/"$1" "$0" "$1" >/tmp/lint_"$1".log 2>&1; then
      echo "PASS $1"
    else
      echo "FAIL $1 (log: /tmp/lint_$1.log)"
    fi')
  printf '%s\n' "$out"
  printf '%s\n' "$out" | grep -q '^FAIL ' && exit 1
  exit 0
fi
list_scenes | while read -r file cls; do
  grep -qE '^    NUM = [0-9]+' "$file" && printf '%s %s\n' "$file" "$cls" || true
done |
  xargs -P "$jobs" -L1 bash -c '.venv/bin/manim render '"$q"' --disable_caching --media_dir media/"$1" "$0" "$1" >/tmp/render_$1.log 2>&1 && echo "ok $1" || echo "FAILED $1"'
