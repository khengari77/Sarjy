"""The browser's newest ``ui.state`` report for the app-state block (apps/api/app/domain/app_state.py).

The web sends one small ``ui.state`` message on ``sarjy.control`` when its theme, microphone or open panel changes.
Only those fields are kept, validated exactly as the API validates them, so what the worker predicts and what the API
renders come from the same values. The Wordle popup and a pending guess already arrive as Wordle control flags.
"""

from collections.abc import Mapping
from typing import Any

from app.domain.app_state import client_state, state_json

# The fields the web reports in ``ui.state``; everything else in a message is ignored.
WEB_FIELDS = ("theme", "microphone_muted", "panel")


class ClientUi:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def update(self, message: Mapping[str, Any]) -> bool:
        """Adopt a report; whether anything the block shows changed."""
        values = {key: value for key, value in state_json(client_state(message)).items() if key in WEB_FIELDS}
        changed = values != self.values
        self.values = values
        return changed
