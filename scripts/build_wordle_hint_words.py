"""Build apps/api/app/data/wordle_hint_words.txt: the everyday words of the allowed-guess list.

A give-up hint ("You haven't tried A. How about Aster?") should suggest a word people know, while the allowed list
also accepts rare words (AEGER, KIPPA). This keeps the allowed words whose English Zipf frequency in wordfreq is at
least ``THRESHOLD`` (3.0 keeps CRANE, BRACE and QUART; 2,846 of 14,855 words on 3 Dec 2026).

Run once when the allowed list changes; the app reads only the text file and does not depend on wordfreq:

    uv run --no-project --with wordfreq==3.1.1 python scripts/build_wordle_hint_words.py

wordfreq (Robyn Speer, https://github.com/rspeer/wordfreq) is Apache-2.0; its frequency data is CC BY-SA 4.0. Only
the resulting word membership is stored, with this attribution in apps/api/app/data/README.md.
"""

from __future__ import annotations

from pathlib import Path

from wordfreq import zipf_frequency

THRESHOLD = 3.0
DATA = Path(__file__).resolve().parent.parent / "apps" / "api" / "app" / "data"


def main() -> int:
    allowed = [line.strip().upper() for line in (DATA / "wordle_allowed_words.txt").read_text().splitlines()]
    common = sorted(word for word in allowed if word and zipf_frequency(word.lower(), "en") >= THRESHOLD)
    (DATA / "wordle_hint_words.txt").write_text("\n".join(common) + "\n")
    print(f"{len(common)} of {len(allowed)} words at Zipf >= {THRESHOLD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
