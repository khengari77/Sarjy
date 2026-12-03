"""Shadow measurement for starting the model before ``turn/start`` answers (#264). Nothing here sends anything.

The idea under test: the context the API compiles for the next turn is, most of the time, the previous turn's
context plus the reply as it was stored plus the new user message. If that prediction is exact often enough, the
worker could start the model from it while ``turn/start`` runs, and use that reply only when the compiled context
turns out identical. This module only predicts and compares, so the match rate can be measured on real turns first.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.domain.app_state import is_app_state_message
from app.domain.context import interrupted_reply
from prefix_stability import common_prefix_chars

# The parts of a compiled ``model_request`` that decide what the provider is sent.
REQUEST_FIELDS = ("messages", "tools", "settings", "response_policy", "language")


def request_shape(model_request: Mapping[str, Any]) -> dict[str, Any]:
    return {field: model_request.get(field) for field in REQUEST_FIELDS}


# ``app_state`` left out: the previous request's own app-state block is reused unchanged.
_SAME_STATE: Any = object()


def predict_next(
    previous_request: Mapping[str, Any] | None,
    reply_text: str,
    *,
    completed: bool = True,
    interrupted: bool = False,
    app_state: str | None = _SAME_STATE,
) -> dict[str, Any] | None:
    """The next turn's request as predicted from this turn's request and its stored reply, without the user text.

    Mirrors the API compiler (domain/context.py) step by step:

    * the app-state block (app_state.py) sits immediately before the latest user message and appears once, so the
      previous turn's block is removed from where it was;
    * the API's history holds a completed reply as stored, the spoken part of an interrupted one marked with
      ``interrupted_reply`` (domain/context.py), and never a failed one; an empty reply is never a history message;
    * a retired early turn's fragment is never history (the API marks it superseded), and it is never persisted
      here, so the prediction made before it still holds;
    * a tool result sits right after its own user message, a place that later turns never move, so nothing is
      added for it here: the worker skips the turns until it is in a compiled request (the data-tool cooldown);
    * the current block is appended last: ``app_state`` as the worker renders it from the last turn start's server part
      and its newest client report (``None`` or empty: no block), or the previous block when left out.

    The caller appends the new user message.
    """
    if not isinstance(previous_request, Mapping):
        return None
    shape = request_shape(previous_request)
    messages = shape.get("messages")
    if not isinstance(messages, list) or not messages:
        return None
    blocks = [
        index
        for index, message in enumerate(messages)
        if index > 0
        and isinstance(message, Mapping)
        and is_app_state_message(message.get("role"), message.get("content"))
    ]
    previous_block = messages[blocks[-1]]["content"] if blocks else None
    history = [message for index, message in enumerate(messages) if index not in blocks]
    stored = reply_text if completed else interrupted_reply(reply_text) if interrupted else ""
    reply = [{"role": "assistant", "content": stored}] if stored else []
    block = previous_block if app_state is _SAME_STATE else app_state
    state = [{"role": "system", "content": block}] if block else []
    shape["messages"] = [*history, *reply, *state]
    return shape


def compare(predicted: Mapping[str, Any] | None, actual_request: Any, user_text: str) -> tuple[int, int] | None:
    """``(exact, prefix_pct)``: whether the prediction plus the user text equals the compiled request, and how much of
    the compiled messages it got right before the first difference. ``None`` when there is nothing to compare."""
    if predicted is None or not isinstance(actual_request, Mapping):
        return None
    actual = request_shape(actual_request)
    if not isinstance(actual.get("messages"), list) or not actual["messages"]:
        return None
    expected = {**predicted, "messages": [*predicted["messages"], {"role": "user", "content": user_text}]}
    exact = int(_canonical(expected) == _canonical(actual))
    expected_messages = _canonical(expected["messages"])
    actual_messages = _canonical(actual["messages"])
    prefix_pct = common_prefix_chars(expected_messages, actual_messages) * 100 // len(actual_messages)
    return exact, prefix_pct


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


# What the provider is sent from a request: everything else (ids, selection, memories metadata) never leaves the worker.
PROVIDER_FIELDS = frozenset(
    {"instructions", "messages", "tools", "tool_history", "settings", "response_policy", "language"}
)


def same_provider_request(speculative: Any, compiled: Any) -> bool:
    """Whether a speculative request sends the provider exactly what the compiled one would."""
    return speculative.model_dump(mode="json", include=PROVIDER_FIELDS) == compiled.model_dump(
        mode="json", include=PROVIDER_FIELDS
    )


@dataclass
class Speculation:
    """A model call started from the predicted request before turn/start answered (SPECULATIVE_START)."""

    message_id: str
    turn_id: str
    request: Any
    early: Any
