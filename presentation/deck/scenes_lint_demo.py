"""Layout-lint self-test. Not deck content: `NUM = None` keeps make_html.py from cataloguing these scenes.

SARJY_LAYOUT_CHECK=1 uv run manim render -ql --media_dir media/_lint scenes_lint_demo.py LintDemoOverlap  # fails
SARJY_LAYOUT_CHECK=1 uv run manim render -ql --media_dir media/_lint scenes_lint_demo.py LintDemoFixed   # passes
"""

# ruff: noqa: F403, F405

from common import *


class LintDemoOverlap(Deck):
    NUM = None
    ACT = "lint self-test"
    TITLE = "two cards that deliberately overlap"

    def build(self):
        a = card(4, 1.6, fill=PANEL).move_to([-1.2, 0, 0])
        b = card(4, 1.6, fill=ELEV).move_to([0.6, 0, 0])
        self.add(a, b)
        self.solid(a, b)
        self.hold()


class LintDemoFixed(Deck):
    NUM = None
    ACT = "lint self-test"
    TITLE = "the same two cards, no overlap"

    def build(self):
        a = card(4, 1.6, fill=PANEL).move_to([-2.4, 0, 0])
        b = card(4, 1.6, fill=ELEV).move_to([2.4, 0, 0])
        self.add(a, b)
        self.solid(a, b)
        self.hold()
