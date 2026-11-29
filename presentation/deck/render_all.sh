#!/usr/bin/env bash
# Render every scene. Usage: ./render_all.sh [preview|full] [jobs]
#   preview: 960x540 @ 15 fps (DECK_PREVIEW=1), full: 1920x1080 @ 30 fps. Default jobs = 3.
set -euo pipefail
cd "$(dirname "$0")"
mode="${1:-preview}"; jobs="${2:-3}"
if [ "$mode" = preview ]; then export DECK_PREVIEW=1; q=-ql; else q=-qh; fi
grep -H -E '^class [A-Za-z0-9_]+\(Deck\):' scenes_*.py | sed -E 's/^(scenes_[a-z0-9_]+\.py):class ([A-Za-z0-9_]+)\(Deck\):/\1 \2/' |
  xargs -P "$jobs" -L1 bash -c '.venv/bin/manim render '"$q"' --disable_caching --media_dir media/"$1" "$0" "$1" >/tmp/render_$1.log 2>&1 && echo "ok $1" || echo "FAILED $1"'
