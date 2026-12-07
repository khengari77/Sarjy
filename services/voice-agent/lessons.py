"""The model-facing ``start_lesson`` tool (teach-me mode), mixed into the Sarjy agent.

Offered only when the API's bootstrap says lessons are on (``LESSONS_ENABLED``); off, the tool list is exactly as
before. The server owns the lesson: the call posts to ``/internal/agent/tool/start_lesson``, which stores it, writes
its map in the background and answers with what to say now. Stopping a lesson is a voice command (``/command``), not
a tool.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Final

import httpx
from app.domain.tool_operations import operation_key
from livekit.agents import RunContext, function_tool

LESSON_TOOLS: Final = frozenset({"start_lesson"})
LESSON_FAILED: Final = {
    "error": "LESSON_FAILED",
    "message": "The lesson could not start. Say so plainly and offer to just explain the topic instead.",
}


class LessonTools:
    backend: httpx.AsyncClient
    current_turn: str | None
    data_tool_turns: set[str]
    lessons_enabled: bool
    # Provided by SarjyAgent: the turn's tool timing offsets.
    _record_offset: Callable[..., None]

    def _lesson_tools(self, tools):
        """Withdraw start_lesson unless the API turned lessons on."""
        if self.lessons_enabled:
            return tools
        return [tool for tool in tools if getattr(getattr(tool, "info", None), "name", "") not in LESSON_TOOLS]

    @function_tool()
    async def start_lesson(self, ctx: RunContext, topic: str, goal: str | None = None):
        """Start a spoken lesson when the user explicitly asks you to teach them something or help them learn a subject ("teach me how espresso works", "I want to learn about black holes"). Pass a short topic of 2 to 6 words and, only if they said it, what they want to get out of it as the goal. Never for an ordinary question you can simply answer. Follow the note in the result."""
        if not self.current_turn:
            raise ValueError("TOOL_TURN_REQUIRED")
        turn_id = self.current_turn
        call_id = getattr(ctx.function_call, "call_id", "")
        self._record_offset(turn_id, "t_tool_start_ms", time.perf_counter(), first_only=True)
        try:
            try:
                result = await self.backend.post(
                    "/internal/agent/tool/start_lesson",
                    json={
                        "topic": topic,
                        "goal": goal,
                        "turn_id": turn_id,
                        "request_id": operation_key(turn_id, call_id),
                    },
                )
                result.raise_for_status()
                body = result.json()
            except (httpx.HTTPError, ValueError):
                return LESSON_FAILED
            if not isinstance(body, dict):
                return LESSON_FAILED
            if "error" not in body:
                # The result and the new lesson block enter the next context, so the next turns are not predicted.
                self.data_tool_turns.add(turn_id)
            return body
        finally:
            self._record_offset(turn_id, "t_tool_end_ms", time.perf_counter(), first_only=True)
