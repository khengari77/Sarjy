https://raw.githubusercontent.com/tabatkins/wordle-list/main/words
Fetched 2026-11-26: 14855 words.

`wordle_hint_words.txt`: the everyday words of `wordle_allowed_words.txt`, for give-up hints. Built 2026-12-03 by
`scripts/build_wordle_hint_words.py` (Zipf frequency >= 3.0 in wordfreq 3.1.1 by Robyn Speer,
https://github.com/rspeer/wordfreq; code Apache-2.0, frequency data CC BY-SA 4.0): 2846 words.

`wordle_round_words.txt`: the answers a random Wordle round may pick (`WORDLE_RANDOM_ENABLED`): the words of
`wordle_hint_words.txt` without plurals, past tenses, names, places, brands, foreign words, spoken contractions and
offensive words. Built 2026-12-04 by `scripts/build_wordle_round_words.py`: 1726 words.
