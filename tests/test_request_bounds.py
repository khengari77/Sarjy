"""The DeepSeek request-size guard always admits a full context budget (#95), so the two can never drift apart."""

import json

from app.domain.budget import DEEPSEEK_MAX_REQUEST_BYTES
from app.domain.context import DEFAULT_MAX_CHARS, ContextCandidate, compile_turn_context
from app.services.memory_tools import RECALL_CHAR_BUDGET
from livekit.agents.llm.utils import build_legacy_openai_schema
from main import SarjyAgent, deepseek_request_within_bounds

# 4 UTF-8 bytes per character: the worst case for any language or emoji.
WIDEST = "\N{GRINNING FACE}"


def _worst_case_request() -> tuple[bytes, int]:
    history = [
        ContextCandidate(id=f"t{i}", role="user" if i % 2 else "assistant", text=WIDEST * 600, origin="history")
        for i in range(60)
    ]
    compiled = compile_turn_context(
        revision=1,
        instructions=WIDEST * 2000,
        history=history,
        current_turn=ContextCandidate(id="current", role="user", text=WIDEST * 500, origin="history"),
    )
    messages = [dict(message) for message in compiled.messages]
    agent = SarjyAgent(None, {"llm": {"provider": "deepseek_direct"}}, "Rules")
    schemas = [build_legacy_openai_schema(tool)["function"] for tool in agent.tools]
    # The largest single tool result in a continuation: a recall at its character budget.
    tool_history = [{"role": "tool", "name": "recall", "call_id": "c1", "content": WIDEST * RECALL_CHAR_BUDGET}]
    payload = {"messages": messages, "tool_history": tool_history, "tools": schemas}
    # Serialized exactly as SarjyAgent._require_deepseek_bounds does.
    serialized = json.dumps(payload, ensure_ascii=False).encode()
    return serialized, sum(len(message.get("content") or "") for message in messages)


def test_a_full_context_of_the_widest_text_passes_the_request_guard():
    serialized, context_chars = _worst_case_request()
    assert context_chars > DEFAULT_MAX_CHARS * 0.99, "the test must actually fill the context budget"
    assert deepseek_request_within_bounds(serialized), (len(serialized), DEEPSEEK_MAX_REQUEST_BYTES)


def test_the_guard_still_refuses_a_request_beyond_it():
    assert not deepseek_request_within_bounds(b"x" * (DEEPSEEK_MAX_REQUEST_BYTES + 1))
