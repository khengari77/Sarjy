"""The app-state block: what the user controls by voice or talks about, as one trusted message per turn (#264).

Without it the model guessed at settings it could not see ("I've switched you to dark mode" when nothing changed).
Each turn the API renders what the application knows right now from two parts: the server's own records (captions,
speaking speed, voice, memory mode, the Wordle game) and the browser's report (theme, microphone, open panel, the
Wordle popup and a guess awaiting yes or no). Only enumerated values and booleans are accepted; anything unknown or
invalid is dropped, never echoed, so no free text reaches the prompt this way.

The block sits after the history and immediately before the latest user message, never in the system prefix, so the
provider's cached prefix stays stable. It is compiled fresh each turn and never stored as history. The voice worker
renders the same text from the same two parts to predict the next request exactly (speculation.py), which is why the
wording is fixed and carries no timestamps.

Pure: no I/O.
"""

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Final

from app.domain.deepgram_voices import deepgram_voice
from app.domain.wordle import MAX_ATTEMPTS

# The synthetic record id of the block in a compiled selection, like the instructions' "system".
APP_STATE_ID: Final = "app_state"
APP_STATE_HEADER: Final = "Current app state (from the application, authoritative):"

THEMES: Final = ("light", "dark")
PANELS: Final = ("help", "memories", "history", "none")
MEMORY_MODES: Final = ("off", "ask", "auto")
WORDLE_STATUSES: Final = ("in_progress", "won", "lost")
SPEED_RANGE: Final = (0.8, 1.2)

_MEMORY_WORDS: Final = {"off": "off", "ask": "ask before saving", "auto": "automatic"}
_PANEL_WORDS: Final = {"help": "help", "memories": "Memories", "history": "conversation history", "none": "none"}


@dataclass(frozen=True)
class ClientState:
    """What only the browser knows. ``None`` is unknown and renders no line."""

    theme: str | None = None
    microphone_muted: bool | None = None
    panel: str | None = None
    wordle_open: bool | None = None
    wordle_guess_pending: bool | None = None


@dataclass(frozen=True)
class ServerState:
    """What the API reads at turn start. ``None`` is unknown and renders no line."""

    captions_visible: bool | None = None
    speaking_speed: float | None = None
    # The voice speaking in this call, and the saved choice (a change applies from the next call).
    call_voice_id: str | None = None
    saved_voice_id: str | None = None
    # This chat's effective mode, and the account default it falls back to.
    memory_mode: str | None = None
    memory_default: str | None = None
    wordle_status: str | None = None
    wordle_guesses_left: int | None = None


def _choice(raw: Mapping[str, Any], key: str, allowed: tuple[str, ...]) -> str | None:
    value = raw.get(key)
    return value if isinstance(value, str) and value in allowed else None


def _flag(raw: Mapping[str, Any], key: str) -> bool | None:
    value = raw.get(key)
    return value if isinstance(value, bool) else None


def _speed(raw: Mapping[str, Any]) -> float | None:
    value = raw.get("speaking_speed")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value) if SPEED_RANGE[0] <= value <= SPEED_RANGE[1] else None


def _voice(raw: Mapping[str, Any], key: str) -> str | None:
    value = raw.get(key)
    return value if isinstance(value, str) and deepgram_voice(value) is not None else None


def _guesses_left(raw: Mapping[str, Any]) -> int | None:
    value = raw.get("wordle_guesses_left")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= MAX_ATTEMPTS else None


def client_state(raw: object) -> ClientState:
    """Validate the browser's report field by field; unknown keys and invalid values are dropped."""
    values: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    return ClientState(
        theme=_choice(values, "theme", THEMES),
        microphone_muted=_flag(values, "microphone_muted"),
        panel=_choice(values, "panel", PANELS),
        wordle_open=_flag(values, "wordle_open"),
        wordle_guess_pending=_flag(values, "wordle_guess_pending"),
    )


def server_state(raw: object) -> ServerState:
    """Validate the server part the same way, so a stored snapshot read back renders exactly what it rendered."""
    values: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    return ServerState(
        captions_visible=_flag(values, "captions_visible"),
        speaking_speed=_speed(values),
        call_voice_id=_voice(values, "call_voice_id"),
        saved_voice_id=_voice(values, "saved_voice_id"),
        memory_mode=_choice(values, "memory_mode", MEMORY_MODES),
        memory_default=_choice(values, "memory_default", MEMORY_MODES),
        wordle_status=_choice(values, "wordle_status", WORDLE_STATUSES),
        wordle_guesses_left=_guesses_left(values),
    )


def state_json(state: ClientState | ServerState) -> dict[str, Any]:
    """The known fields only, for the turn snapshot and the worker."""
    return {key: value for key, value in asdict(state).items() if value is not None}


def _voice_line(server: ServerState) -> str | None:
    call = deepgram_voice(server.call_voice_id) if server.call_voice_id else None
    saved = deepgram_voice(server.saved_voice_id) if server.saved_voice_id else None
    if call is None:
        return f"- Voice: {saved.name} ({saved.gender})" if saved is not None else None
    line = f"- Voice: {call.name} ({call.gender})"
    if saved is not None and saved.id != call.id:
        line += f"; from the next call: {saved.name} ({saved.gender})"
    return line


def _memory_line(server: ServerState) -> str | None:
    if server.memory_mode is None:
        return None
    line = f"- Memory for this chat: {_MEMORY_WORDS[server.memory_mode]}"
    if server.memory_default is not None:
        line += f" (account default: {_MEMORY_WORDS[server.memory_default]})"
    return line


def _wordle_lines(server: ServerState, client: ClientState) -> list[str]:
    if client.wordle_open is None:
        return []
    if not client.wordle_open:
        return ["- Wordle: closed"]
    if server.wordle_status == "in_progress" and server.wordle_guesses_left is not None:
        left = server.wordle_guesses_left
        status = f"open, in progress, {left} {'guess' if left == 1 else 'guesses'} left"
    elif server.wordle_status == "in_progress":
        status = "open, in progress"
    elif server.wordle_status in ("won", "lost"):
        status = f"open, {server.wordle_status}"
    else:
        status = "open"
    lines = [f"- Wordle: {status}"]
    if client.wordle_guess_pending is not None:
        lines.append(f"- Wordle guess waiting for a yes or no: {'yes' if client.wordle_guess_pending else 'no'}")
    return lines


def render_app_state(server: ServerState, client: ClientState) -> str:
    """The block's exact text: fixed order and wording, one line per known item; empty when nothing is known."""
    lines: list[str] = []
    if client.theme is not None:
        lines.append(f"- Theme: {client.theme}")
    if server.captions_visible is not None:
        lines.append(f"- Captions: {'on' if server.captions_visible else 'off'}")
    if server.speaking_speed is not None:
        lines.append(f"- Speaking speed: {server.speaking_speed:.1f}x")
    lines.extend(line for line in (_voice_line(server), _memory_line(server)) if line is not None)
    lines.extend(_wordle_lines(server, client))
    if client.microphone_muted is not None:
        lines.append(f"- Microphone: {'muted' if client.microphone_muted else 'on'}")
    if client.panel is not None:
        lines.append(f"- Open panel: {_PANEL_WORDS[client.panel]}")
    return "\n".join((APP_STATE_HEADER, *lines)) if lines else ""


def stored_app_state(stored: object, client: object) -> str:
    """The block for a turn snapshot's server part and a (possibly newer) client report, as the API renders it."""
    server = stored.get("server") if isinstance(stored, Mapping) else None
    return render_app_state(server_state(server), client_state(client))


def is_app_state_message(role: object, content: object) -> bool:
    """Whether a compiled message is the block (a system message with the fixed header)."""
    return role == "system" and isinstance(content, str) and content.startswith(APP_STATE_HEADER)


__all__ = [
    "APP_STATE_HEADER",
    "APP_STATE_ID",
    "ClientState",
    "MEMORY_MODES",
    "PANELS",
    "ServerState",
    "THEMES",
    "WORDLE_STATUSES",
    "client_state",
    "is_app_state_message",
    "render_app_state",
    "server_state",
    "state_json",
    "stored_app_state",
]
