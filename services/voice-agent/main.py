"""LiveKit worker. Run from the repository root with uv run ... dev."""

import asyncio
import json
import logging
import os
import time
from collections.abc import Mapping
from contextlib import aclosing
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace
from typing import Any, Literal
from uuid import uuid4

import httpx
from app.domain.app_state import stored_app_state
from app.domain.budget import DEEPSEEK_MAX_REQUEST_BYTES
from app.domain.commands import CALL_CONFIRMATION_DETAILS, parse_call_confirmation, parse_exact_command
from app.domain.contracts import AssistantContinuation, ModelRequest, ModelToolItem, SetMemoryMode, ToolSpec
from app.domain.memory_capture import is_referential, parse_capture
from app.domain.tool_operations import operation_key
from app.domain.ui_routing import CONFIDENCE_THRESHOLD, FORCED_MEMORY_THRESHOLDS, FORCED_MEMORY_TOOLS
from config import (
    background_memory_save,
    early_memory_tool,
    first_event_seconds,
    global_limits_enabled,
    preemptive_generation,
    provider_credentials,
    read_worker_environment,
    reassurance_seconds,
    require_values,
    speculative_start,
    vad_load_options,
)
from dotenv import load_dotenv
from endpointing import endpointing_kwargs
from generation import DeepSeekAdapter, GenerationCancelled, GenerationEvent, GenerationFailure, livekit_chunk
from held_stream import EarlyReply
from lessons import LessonTools
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    APIConnectOptions,
    JobContext,
    RunContext,
    SessionConnectOptions,
    cli,
    function_tool,
    llm,
    room_io,
)
from livekit.agents.llm.utils import build_legacy_openai_schema
from livekit.agents.utils import is_given
from livekit.plugins import silero
from loop_lag import LoopLagMonitor
from preempt import EarlyTurn, RecentFinals, transcripts_equivalent
from prefix_stability import canonical_prompt, predicted_prefix_hit_pct
from provider_factory import build_providers, speed_controller_for, tts_budget_provider, voice_controller_for
from reassurance import PHRASES, ReassuranceTimer, with_reassurance
from snapshot_request import snapshot_request
from speculation import Speculation, predict_next, same_provider_request
from speculation import compare as compare_speculation
from speech_budget import SpeechBudget
from stream_completion import KEEPALIVE_LIMITS, CompletionState, TracedTransport, api_phase_state
from turn_metrics import assistant_metrics, build_payload, elapsed_ms
from ui_state import ClientUi
from warm import ConnectionWarmup
from wordle_commands import is_close_request, is_wordle_command, is_yes_or_no, parse_say_payload
from wordle_reply import SOURCES, GuessResult, application_note, guess_result, reply_contradicts, reply_note
from wordle_tools import (
    ASKS_FOR_GUESS,
    NO_GUESS_WAITING,
    WORDLE_ALREADY_OPEN,
    WORDLE_FINISHED_NUDGE,
    WORDLE_FINISHED_ROUNDS_NUDGE,
    WORDLE_GAME_ACTIONS,
    WORDLE_GAME_TOOLS,
    WORDLE_MODE_NUDGE,
    WORDLE_OPEN_DAILY_DETAIL,
    WORDLE_OPEN_DETAIL,
    WordleTools,
    claims_game_state,
    counts_at_once,
    extract_guess,
    publish_wordle,
    read_back_letters,
    reads_back_guess,
    spelling_miscount,
)


def prewarm(process) -> None:
    """Load the voice activity model before a call needs it."""
    try:
        process.userdata["vad"] = silero.VAD.load(**vad_load_options(read_worker_environment()))
    except Exception:
        # The call loads it then, and fails alone; a worker that cannot start serves nobody.
        logging.exception("Voice activity model could not be loaded ahead of calls")


server = AgentServer(setup_fnc=prewarm)

GENERATION_ATTEMPT_SECONDS = 30.0
FIRST_EVENT_SECONDS = 2.5
STALE_CONNECTION_ERRORS = (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)
DECISION_TURN_NOTE = "The user is answering the previous confirmation; do not propose anything this turn."
# Spoken when the model fails before saying anything: there is no second provider, and silence is worse.
GENERATION_FAILED_LINE = "I couldn't answer that. Please try again."
FAILED_NOTE = "The memory tool failed. Nothing was saved, excluded or changed; do not claim otherwise."


# Server-sent notice that something a prompt is built from changed in the app (see apps/api/.../context_notice.py).
CONTEXT_TOPIC = "sarjy.context"
OBSERVE_TIMEOUT_SECONDS = 15.0
# A peek waits at most this long; the API itself gives up after 2 s and answers "no choice yet".
PEEK_TIMEOUT_SECONDS = 3.0
# A background save commits with the same checks and writes as the synchronous one; it can take seconds.
MEMORY_SAVE_TIMEOUT_SECONDS = 30.0
# The longest the next turn, memory tool or observer waits for such a save. A save that takes longer keeps running and
# still lands; only that next step proceeds without it (the same as before background saves, when a save the observer
# made after the reply could also miss the next turn).
MEMORY_SETTLE_SECONDS = 8.0
# The longest a turn start waits for the finalize that marks a retired early turn superseded, so the fragment is never
# in the new turn's context. Normally one short write that is already under way.
RETIRE_SETTLE_SECONDS = 2.0
USAGE_LIMIT_REACHED = "USAGE_LIMIT_REACHED"
DAILY_BUDGET_EXHAUSTED = "DAILY_BUDGET_EXHAUSTED"
# Spoken when turn start is refused because the day's model spend reached the cap; the app shows the same notice.
DAILY_BUDGET_LINE = "The daily voice budget is used up. Please try again later."
# How long a reply to a guess typed on the board waits for the user to stop speaking before it is dropped.
WORDLE_QUIET_SECONDS = 8.0


class UsageLimitReached(Exception):
    """The API refused turn start: the owner's usage window, or the day's model budget, is used up.

    ``code`` is the refusal the app is told (``USAGE_LIMIT_REACHED`` or ``DAILY_BUDGET_EXHAUSTED``); ``line`` is
    spoken instead of a reply.
    """

    def __init__(self, line: str, code: str = USAGE_LIMIT_REACHED):
        super().__init__(code)
        self.line = line
        self.code = code


def usage_limit_line(resets_in_seconds: object) -> str:
    """The fixed spoken notice; the worker does not know the user's clock, so it says how long, not what time."""
    seconds = resets_in_seconds if isinstance(resets_in_seconds, int) and resets_in_seconds > 0 else 0
    if seconds <= 0:
        return "You've reached your limit for now. Please try again later."
    minutes = -(-seconds // 60)
    if minutes < 60:
        wait = "a minute" if minutes == 1 else f"{minutes} minutes"
    else:
        hours = -(-minutes // 60)
        wait = "an hour" if hours == 1 else f"{hours} hours"
    return f"You've reached your limit for now. You can talk again in about {wait}."


def _usage_refusal(exc: httpx.HTTPStatusError) -> UsageLimitReached | None:
    if exc.response.status_code != 429:
        return None
    try:
        detail = exc.response.json().get("detail")
    except (ValueError, AttributeError):
        return None
    if not isinstance(detail, dict):
        return None
    if detail.get("code") == DAILY_BUDGET_EXHAUSTED:
        return UsageLimitReached(DAILY_BUDGET_LINE, DAILY_BUDGET_EXHAUSTED)
    if detail.get("code") != USAGE_LIMIT_REACHED:
        return None
    return UsageLimitReached(usage_limit_line(detail.get("resets_in_seconds")))


def model_usage(event, cache_hit: int | None = None) -> dict[str, int] | None:
    """One model call's prompt, completion and cached prompt tokens from its usage event, or ``None`` when unreported.

    ``cached`` is the plugin's ``prompt_cached_tokens`` when it reports any, else ``cache_hit`` (DeepSeek's own
    ``prompt_cache_hit_tokens``, read from the stream), else 0. The API prices cached tokens lower, so an
    unreported count only overstates the cost.
    """
    values = dict(getattr(event, "usage", ()) or ())
    prompt, completion = values.get("prompt_tokens"), values.get("completion_tokens")
    if not isinstance(prompt, int) or not isinstance(completion, int):
        return None
    prompt = max(0, prompt)
    reported = values.get("prompt_cached_tokens")
    cached = reported if isinstance(reported, int) and reported > 0 else cache_hit
    cached = min(prompt, max(0, cached)) if isinstance(cached, int) else 0
    return {"prompt": prompt, "completion": max(0, completion), "cached": cached}


_MEMORY_CHANGE_KINDS = frozenset({"memory_saved", "memory_updated"})


def forced_tool_choice(answer: object, available: set[str]) -> dict | None:
    """The ``tool_choice`` forcing the memory tool Jev named, or ``None`` when the answer is missing, unknown, below its
    threshold or names a tool this turn does not offer."""
    if not isinstance(answer, dict):
        return None
    choice = str(answer.get("choice"))
    tool = FORCED_MEMORY_TOOLS.get(choice)
    threshold = FORCED_MEMORY_THRESHOLDS.get(choice)
    probability = answer.get("probability")
    if (
        tool is None
        or threshold is None
        or tool not in available
        or isinstance(probability, bool)
        or not isinstance(probability, (int, float))
        or probability < threshold
    ):
        return None
    return {"type": "function", "function": {"name": tool}}


def memory_change_command(change: object) -> dict | None:
    """The ``MemoryChange`` result the app shows as "Remembered: ... · Undo"; ``None`` for anything malformed.

    The server's journalled change is the only input; the shape matches the web parser (``commandStore.ts``).
    """
    if not isinstance(change, Mapping):
        return None
    change_id, kind, label = change.get("id"), change.get("kind"), change.get("label")
    memory_id, undoable = change.get("memory_id"), change.get("undoable")
    if not (isinstance(change_id, str) and change_id and kind in _MEMORY_CHANGE_KINDS):
        return None
    if not (isinstance(label, str) and label and isinstance(undoable, bool)):
        return None
    if memory_id is not None and not isinstance(memory_id, str):
        return None
    return {
        "request_id": f"memchange:{change_id}",
        "kind": "executed",
        "action": "MemoryChange",
        "settings": None,
        "navigation": None,
        "theme": None,
        "changed": True,
        "spoken": label,
        "detail": None,
        "change": {"id": change_id, "kind": kind, "label": label, "undoable": undoable, "memory_id": memory_id},
    }


def deepseek_request_within_bounds(serialized: bytes) -> bool:
    return len(serialized) <= DEEPSEEK_MAX_REQUEST_BYTES


def _explicit_fact(text: str) -> bool:
    """An exact "remember that X" of a recognised kind: the direct memory path answers it without the model."""
    capture = parse_capture(text)
    return bool(
        capture is not None
        and capture.explicit
        and not capture.negated
        and not (capture.subject or "").startswith("explicit:")
        and not is_referential(capture.text)
    )


def _memory_decision(text: str) -> str | None:
    lowered = " ".join(text.casefold().replace(",", " ").split()).strip(" .!?;:")
    affirmative = {
        "yes",
        "yeah",
        "yep",
        "sure",
        "ok",
        "okay",
        "please do",
        "go ahead",
        "remember it",
        "yes save it",
        "yes please save it",
        "save it",
        "please save it",
        "yes remember it",
        "confirm",
    }
    negative = {
        "no",
        "nope",
        "don't",
        "do not",
        "not now",
        "skip",
        "no thanks",
        "don't save",
        "don't save that",
        "do not save that",
        "no thank you",
        "no wait",
        "cancel",
        "discard",
        "forget it",
        "forget that",
    }
    if lowered in negative:
        return "discard"
    if lowered in affirmative:
        return "save"
    return None


def _clarify_decision(text: str) -> str | None:
    lowered = " ".join(text.casefold().replace(",", " ").replace("\u2019", "'").split()).strip(" .!?;:")
    if lowered in {
        "yes replace it",
        "yes replace",
        "replace",
        "replace it",
        "replace the old one",
        "replace the old fact",
        "use the new one",
        "update it",
        "yes update it",
        "change it",
    }:
        return "replace"
    if lowered in {
        "no",
        "nope",
        "no thanks",
        "no thank you",
        "cancel",
        "don't",
        "do not",
        "discard",
        "keep",
        "keep it",
        "keep the old one",
        "keep the old fact",
        "no keep it",
        "no keep the old one",
        "decline",
    }:
        return "discard"
    return None


def _jev_memory_decision(answer, *, clarify: bool) -> str | None:
    """Map Jev's confident yes/no to the worker's memory decision: save/replace on yes, discard on no."""
    if not isinstance(answer, Mapping):
        return None
    probability = answer.get("probability")
    if not isinstance(probability, int | float) or probability < CONFIDENCE_THRESHOLD:
        return None
    if answer.get("choice") == "yes":
        return "replace" if clarify else "save"
    if answer.get("choice") == "no":
        return "discard"
    return None


def _user_message(chat_ctx):
    return next(
        (item for item in reversed(chat_ctx.items) if isinstance(item, llm.ChatMessage) and item.role == "user"),
        None,
    )


def _without_leading_filler(text: str, filler: str | None) -> str:
    if not filler or not text.startswith(filler):
        return text
    return text[len(filler) :].lstrip()


def _continuation(chat_ctx, user, filler: str | None = None):
    continuation = []
    for item in chat_ctx.items[chat_ctx.items.index(user) + 1 :]:
        if isinstance(item, llm.ChatMessage) and item.role == "assistant":
            continuation.append(
                AssistantContinuation(
                    content=_without_leading_filler(item.text_content or "", filler),
                    interrupted=item.interrupted,
                )
            )
        elif isinstance(item, llm.FunctionCall):
            continuation.append(
                ModelToolItem(kind="call", call_id=item.call_id, name=item.name, content=item.arguments)
            )
        elif isinstance(item, llm.FunctionCallOutput):
            continuation.append(
                ModelToolItem(
                    kind="result", call_id=item.call_id, name=item.name, content=item.output, is_error=item.is_error
                )
            )
    return continuation


def _with_continuation(request: ModelRequest, continuation, schemas) -> ModelRequest:
    return ModelRequest.model_validate(
        {
            **request.model_dump(mode="json"),
            "attempt_id": str(uuid4()),
            "tool_history": continuation,
            "tools": [
                ToolSpec(
                    name=schema["name"], description=schema.get("description", ""), parameters=schema["parameters"]
                )
                for schema in schemas
            ],
        }
    )


def _with_memory_note(request: ModelRequest, note: str) -> ModelRequest:
    """Append an outcome note where the provider will actually see it.

    ``instructions`` mirrors ``messages[0]``; adapters build the provider
    request from ``messages``. Updating only ``instructions`` (and bypassing
    validation with ``model_copy``) makes the note dead data. The note is a new
    trailing system message so the cached start of the prompt stays intact.
    """
    payload = request.model_dump(mode="json")
    payload["messages"].append({"role": "system", "content": note})
    return ModelRequest.model_validate(payload)


async def _playout_result(handle) -> tuple[str, str]:
    await handle.wait_for_playout()
    messages = [item for item in handle.chat_items if isinstance(item, llm.ChatMessage) and item.role == "assistant"]
    text = "\n".join(item.text_content or "" for item in messages)
    status = "failed" if handle.exception() else ("interrupted" if handle.interrupted else "completed")
    return text, status


async def _user_quiet(session) -> bool:
    """Wait, at most ``WORDLE_QUIET_SECONDS``, until the user is not speaking; an agent reply queues by itself."""
    deadline = time.monotonic() + WORDLE_QUIET_SECONDS
    while getattr(session, "user_state", None) == "speaking":
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(0.1)
    return True


def _header_int(response: httpx.Response, name: str) -> int | None:
    value = response.headers.get(name)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _record_value(
    agent,
    turn_id: str | None,
    name: str,
    value: int | None,
    *,
    first_only: bool = False,
    second_name: str | None = None,
) -> None:
    # A speculative model call carries a placeholder turn id until its turn adopts it.
    turn_id = getattr(agent, "speculation_alias", {}).get(turn_id, turn_id)
    stages = getattr(agent, "turn_stages", {}).get(turn_id) if turn_id is not None else None
    if stages is None or value is None:
        return
    if first_only and name in stages:
        if second_name is None or second_name in stages:
            return
        name = second_name
    stages[name] = value


def _saved_voice(context) -> object:
    """The voice this turn should speak in: the server's ``saved_voice_id`` (the saved choice, or the server default
    when the user chose "Server default voice"). Older snapshots without it fall back to the saved setting."""
    app_state = context.get("app_state") if isinstance(context, Mapping) else None
    server = app_state.get("server") if isinstance(app_state, Mapping) else None
    if isinstance(server, Mapping) and server.get("saved_voice_id"):
        return server["saved_voice_id"]
    request = context.get("model_request") if isinstance(context, Mapping) else None
    settings = request.get("settings") if isinstance(request, Mapping) else None
    return settings.get("approved_voice_id") if isinstance(settings, Mapping) else None


class SarjyAgent(LessonTools, WordleTools, Agent):
    def __init__(
        self,
        backend: httpx.AsyncClient,
        pipeline: Mapping[str, Any],
        instructions: str,
        notify=None,
        publish=None,
        is_command=None,
        publish_wordle=None,
        wordle_active=None,
        reassurance_seconds: float = 1.6,
        preemptive: bool = False,
        global_limits: bool = True,
        background_save: bool = False,
        early_memory_tool: bool = False,
        speculative_start: bool = False,
        client_state=None,
        wordle_finished=None,
        web_search: bool = False,
        lessons: bool = False,
        wordle_rounds: bool = False,
    ):
        super().__init__(instructions=instructions)
        # WORDLE_RANDOM_ENABLED on the API (sent in the bootstrap): open today's daily by name, offer another word.
        self.wordle_rounds = wordle_rounds
        # WEB_SEARCH_ENABLED on the API (sent in the bootstrap): offer the web_search tool. Off, it is never sent.
        self.web_search_enabled = web_search
        # LESSONS_ENABLED on the API (sent in the bootstrap): offer the start_lesson tool. Off, it is never sent.
        self.lessons_enabled = lessons
        # The browser's newest report for the app-state block (theme, microphone, open panel, a Wordle guess awaiting
        # yes or no), as enums and booleans only; the popup flag is added from ``wordle_active``.
        self.client_state = client_state or (lambda: {})
        # Ask the propose tool for ``saving`` and commit automatic saves after the reply (MEMORY_BACKGROUND_SAVE).
        self.background_save = background_save
        # Those commits in flight. The next turn, the next memory tool and the observer wait for them.
        self.memory_saves: set[asyncio.Task] = set()
        # EARLY_MEMORY_TOOL: during an early turn, peek at Jev's memory choice and hold a forced memory call. Keyed by
        # user message id: (tool name, held reply). Used only when /command later forces the same tool.
        self.early_memory_tool = early_memory_tool
        self.forced_early: dict[str, tuple[str, EarlyReply]] = {}
        # False: the global daily ledgers are off, so no reservation request is sent at all.
        self.global_limits = global_limits
        self.turn_usage: dict[str, list[dict[str, int]]] = {}
        self.usage_refusals: dict[str, str] = {}
        self.publish_wordle = publish_wordle
        self.wordle_active = wordle_active or (lambda: False)
        # True while the open popup shows today's game won or lost (the client mirrors it as ``wordle.finished``).
        self.wordle_finished = wordle_finished or (lambda: False)
        self.reassurance = ReassuranceTimer(reassurance_seconds)
        self.reassurance_fillers: dict[str, str] = {}
        self.preemptive = preemptive
        self.preempt: EarlyTurn | None = None
        self.persisting: set[str] = set()  # turns whose playout is already being finalized
        self.retired_turns: set[str] = set()  # early turns closed as failed; never finalized again
        # Their finalizes in flight; the next turn start waits for them (``_settle_retired``).
        self.retiring: set[asyncio.Task] = set()
        # Closer -> the early compile it waits for (see ``_closes_unposted``).
        self.retiring_opening: dict[asyncio.Task, asyncio.Future] = {}
        # Compiles past their last retire check: they will post a turn/start, so their closers are worth waiting for.
        self.posted_openings: set[asyncio.Future] = set()
        self.recent_finals = RecentFinals()
        self.wordle_spoken: dict[str, list[str]] = {}
        self.wordle_calls: set[str] = set()
        self.wordle_recorded: dict[str, GuessResult] = {}
        self.wordle_reacted: tuple[str, int, str] | None = None
        # Guesses recorded outside speech (``wordle.guessed``), keyed by the application turn's message id, and the
        # one reaction task answering them; a notice arriving meanwhile is checked once that one is spoken.
        self.wordle_typed: dict[str, GuessResult] = {}
        self.wordle_reaction: asyncio.Task | None = None
        self.wordle_notice_again = False
        self.wordle_notice_via = "typed"
        self.current_text = ""
        self.backend = backend
        self.pipeline = pipeline
        self.notify = notify
        self.publish = publish
        self.is_command = is_command or (lambda _text: False)
        self.prepared: dict[str, dict] = {}
        self.commands: dict[str, dict | None] = {}
        # Jev's memory_op answer per user message, shared from the single command call; forced at most once.
        self.memory_ops: dict[str, dict] = {}
        self.memory_forced: set[str] = set()
        self.current_turn: str | None = None
        self.turn_stages: dict[str, dict[str, int | None]] = {}
        # Per-turn reference point for the timeline stages: the start of on_user_turn_completed.
        self.turn_anchor: dict[str, float] = {}
        self.turn_anchor_pending: dict[str, float] = {}
        self.previous_prompt: str | None = None
        # Shadow measurement of a speculative model start (#264): each turn's compiled request, and the next turn's
        # request as predicted from it once its reply is stored. Only compared and recorded; nothing is sent.
        self.compiled_requests: dict[str, Any] = {}
        # Each turn's app-state parts as turn/start stored them; the next block is rendered from the server part.
        self.compiled_app_states: dict[str, Any] = {}
        self.predicted_request: dict[str, Any] | None = None
        # When each turn's turn/start was sent, and when the context last changed outside the turn path (an app change
        # announced on sarjy.context, or a memory change or command this worker published). A prediction is only made
        # from a request compiled after the latest change.
        self.compiled_at: dict[str, float] = {}
        self.context_changed_at: float | None = None
        # SPECULATIVE_START: the next request is started from the prediction while turn/start runs, and used only when
        # the compiled request is identical. One at a time; ``speculation_alias`` maps its placeholder turn id to the
        # turn that adopted it, so its usage is charged like any reply.
        self.speculative_start = speculative_start
        self.predicted_base: dict[str, Any] | None = None
        self.speculation: Speculation | None = None
        self.speculation_alias: dict[str, str] = {}
        # Turns whose data tool (weather, recall) completed: its result enters the next context as a record only the
        # API renders, and may land a turn late, so the next two turns are not predicted.
        self.data_tool_turns: set[str] = set()
        self.data_tool_cooldown = 0
        self.pending: set[asyncio.Task] = set()
        self.speeches: set[str] = set()
        self.speaking_speed_control = speed_controller_for(pipeline)
        self.voice_control = voice_controller_for(pipeline)
        self.tts_budget_provider = tts_budget_provider(pipeline)
        # Prepayments in flight. Cancelled at shutdown, after which none may start.
        self.speech_stopped = False
        self.speech_refills: set[asyncio.Task] = set()
        # The next model call's budget reservation, started with the turn rather than after it.
        # A background model reservation refused since the last model call; reported by the next one.
        self.speech_budget = SpeechBudget(self._reserve_speech, self._report_reservation, self._spawn_refill)
        self.memory_proposal: dict | None = None
        self.memory_outcome: str | None = None
        self.memory_message: str | None = None
        self.memory_clarify = False
        self.memory_question_turn: str | None = None
        # Consent is bound to the exact proposal identity. Playout marking and
        # question delivery are tracked separately: having yielded the question
        # is not evidence that the user heard it.
        self.memory_prompted_key: tuple[Any, Any] | None = None
        self.memory_question_key: tuple[Any, Any] | None = None
        # A consent decision owns its turn: the command path must not speak a
        # second, contradictory outcome for the same utterance.
        self.command_blocked_turn: str | None = None
        # Set when a committed command result could not be published to the UI.
        self.command_resync_required = False
        # Typed memory tools. A tool-armed turn owns the consent state: the turn/start
        # proposal for the same turn must not be re-armed over it. ``forced_speech`` is
        # the deterministic question the next llm_node yields instead of model prose.
        self.tool_armed_turn: str | None = None
        # The turn that answered a pending confirmation may not start another proposal.
        self.decision_turn: str | None = None
        # A spoken "End the call?" (a Jev-routed call control asks first): the next utterance, when it is a yes or
        # no, is answered by /command, never the model, so it gets no speculative or early model call.
        self.call_question_open = False
        self.call_answer: str | None = None
        self.forced_speech: tuple[str, str] | None = None
        # Exact Wordle commands are answered by the web client through
        # sarjy.say; the conversational LLM must stay silent for those turns.
        self.suppressed: set[str] = set()
        self.loop_lag = LoopLagMonitor()

    @staticmethod
    def _proposal_key(proposal: Mapping[str, Any] | None) -> tuple[Any, Any]:
        if proposal is None:
            return (None, None)
        return (proposal.get("confirmation_id"), proposal.get("confirmation_revision"))

    def _record_stage(
        self,
        turn_id: str | None,
        name: str,
        started: float,
        *,
        first_only: bool = False,
        second_name: str | None = None,
    ) -> None:
        # Only the turn/start of a turn opens its entry; a late timing must not reopen a sent one.
        turn_id = self.speculation_alias.get(turn_id, turn_id) if turn_id is not None else None
        stages = self.turn_stages.get(turn_id) if turn_id is not None else None
        if stages is None:
            return
        if first_only and name in stages:
            if second_name is None or second_name in stages:
                return
            name = second_name
        stages[name] = elapsed_ms(started, time.perf_counter())

    def _shadow_speculation(self, turn_id: str, message) -> None:
        """Compare this turn's compiled request with the one predicted from the last stored reply; record only."""
        context = self.prepared[message.id].get("context")
        actual = context.get("model_request") if isinstance(context, dict) else None
        try:
            outcome = compare_speculation(self.predicted_request, actual, message.text_content or "")
        except (TypeError, ValueError):
            outcome = None
        if outcome is not None:
            exact, prefix_pct = outcome
            _record_value(self, turn_id, "speculation_exact", exact, first_only=True)
            _record_value(self, turn_id, "speculation_prefix_pct", prefix_pct, first_only=True)
        if isinstance(actual, dict):
            self.compiled_requests[turn_id] = actual
            self.compiled_app_states[turn_id] = context.get("app_state")

    def client_app_state(self) -> dict[str, Any]:
        """The client part of the app-state block, exactly as it is sent to turn/start."""
        return {**self.client_state(), "wordle_open": self.wordle_active()}

    def note_context_changed(self) -> None:
        """Something the next prompt is built from changed outside this call's turns: predict nothing from before."""
        self.context_changed_at = time.perf_counter()
        self.predicted_request = None
        self.predicted_base = None

    def apply_context_notice(self, packet) -> None:
        """Room data handler: only the server (no participant) may announce a context change."""
        if getattr(packet, "topic", None) == CONTEXT_TOPIC and getattr(packet, "participant", 1) is None:
            self.note_context_changed()

    def _compiled_after_last_change(self, turn_id: str) -> bool:
        started = self.compiled_at.pop(turn_id, None)
        return started is not None and (self.context_changed_at is None or self.context_changed_at < started)

    def _note_call_answer(self, message) -> None:
        """The utterance after a call-control question may answer it; close the question.

        Only the exact words skip the early reply. Jev may still decide "yeah sure" or "nah" at /command; an early
        reply started for that turn is dropped when /command returns the call action, so it costs nothing to start.
        """
        if self.call_question_open and parse_call_confirmation(message.text_content or "") is not None:
            self.call_answer = message.id
        self.call_question_open = False

    def _start_speculation(self, message) -> None:
        """Start the model from the predicted request while turn/start runs (SPECULATIVE_START).

        Nothing it produces is used unless ``_start_reply_early`` finds the compiled request identical. Not for a turn
        another path owns: a command, a consent answer, an exact "remember", a memory flow, Wordle, or a save still
        landing (which changes the context).
        """
        self._drop_speculation()
        text = message.text_content or ""
        if (
            not self.speculative_start
            or self.predicted_request is None
            or self.predicted_base is None
            or self.memory_saves
            or self.wordle_active()
            or self.memory_proposal is not None
            or self.memory_outcome is not None
            or self.forced_speech is not None
            or self.is_command(text)
            or self.call_answer == message.id
            or _memory_decision(text) is not None
            or _clarify_decision(text) is not None
            or (self.background_save and _explicit_fact(text))
        ):
            return
        try:
            messages = [*self.predicted_request["messages"], {"role": "user", "content": text}]
            spec_id = f"spec:{message.id}"[:100]
            request = ModelRequest.model_validate(
                {**self.predicted_base, "messages": messages, "turn_id": spec_id, "tool_history": []}
            )
            tools = self._offered_tools(list(self.tools))
            schemas = [build_legacy_openai_schema(tool)["function"] for tool in tools]
            request = _with_continuation(request, [], schemas)
        except (ValueError, TypeError, KeyError):
            return
        # No tool_choice: the adapter then sends none, exactly as for a turn whose model settings leave it unset.
        # Timings the call records before its turn exists are kept here, on the turn's own anchor, and moved over.
        self.turn_stages[spec_id] = {}
        try:
            self._require_deepseek_bounds(request)
        except ValueError:
            self.turn_stages.pop(spec_id, None)
            return
        anchor = self.turn_anchor_pending.get(message.id)
        if anchor is not None:
            self.turn_anchor[spec_id] = anchor
        early = EarlyReply(lambda report: self._stream_speculation(request, tools))
        self.speculation = Speculation(message.id, spec_id, request, early)

    async def _stream_speculation(self, request, tools):
        """The speculative call: size-checked in ``_start_speculation``; no tool choice. Its spend is counted by the API
        from the usage of the turn that uses it."""
        attempt = self._stream_attempt(self.session.llm, request, tools, None)
        async with aclosing(attempt):
            async for event in attempt:
                chunk = livekit_chunk(event)
                if chunk is not None:
                    yield chunk

    def _take_speculation(self, message_id: str):
        """The speculation started for this message, or ``None``; any other one is stale and stopped."""
        spec = self.speculation
        self.speculation = None
        if spec is not None and spec.message_id != message_id:
            self._forget_speculation(spec)
            return None
        return spec

    def _drop_speculation(self) -> None:
        spec, self.speculation = self.speculation, None
        if spec is not None:
            self._forget_speculation(spec)

    def _forget_speculation(self, spec) -> None:
        """Stop an unused speculative call; nothing it recorded is kept or charged to a turn."""
        spec.early.cancel()
        self.turn_usage.pop(spec.turn_id, None)
        self.turn_stages.pop(spec.turn_id, None)
        self.turn_anchor.pop(spec.turn_id, None)

    def _adopt_speculation(self, spec, turn_id: str) -> None:
        """The turn uses the speculative reply: its usage and timings now belong to that turn."""
        self.speculation_alias[spec.turn_id] = turn_id
        self.turn_anchor.pop(spec.turn_id, None)
        stages = self.turn_stages.get(turn_id)
        for name, value in self.turn_stages.pop(spec.turn_id, {}).items():
            if stages is not None:
                stages.setdefault(name, value)
        moved = self.turn_usage.pop(spec.turn_id, [])
        if moved:
            self.turn_usage.setdefault(turn_id, []).extend(moved)

    def _bind_turn_anchor(self, message_id: str, turn_id: str) -> None:
        anchor = self.turn_anchor_pending.get(message_id)
        if anchor is not None:
            self.turn_anchor[turn_id] = anchor

    def _record_offset(self, turn_id: str | None, name: str, at: float, *, first_only: bool = False) -> None:
        """Record an instant relative to the turn's hook anchor; a turn without one records nothing."""
        turn_id = self.speculation_alias.get(turn_id, turn_id) if turn_id is not None else None
        anchor = self.turn_anchor.get(turn_id) if turn_id is not None else None
        if anchor is None:
            return
        _record_value(self, turn_id, name, elapsed_ms(anchor, at), first_only=first_only)

    async def _post_turn_start(self, message):
        phase = None
        response = None
        for attempt in range(2):
            attempt_phase = CompletionState()
            token = api_phase_state.set(attempt_phase)
            try:
                response = await self.backend.post(
                    "/internal/agent/turn/start",
                    # The API includes the Wordle rules only while the popup is open (the tools follow the same flag).
                    json={
                        "request_id": message.id,
                        "text": message.text_content,
                        "wordle_open": self.wordle_active(),
                        "ui_state": self.client_app_state(),
                    },
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                refusal = _usage_refusal(exc)
                if refusal is not None:
                    raise refusal from exc
                raise
            except STALE_CONNECTION_ERRORS:
                # A reused connection the other end already closed; a timeout is not retried.
                if attempt == 0:
                    continue
                raise
            finally:
                api_phase_state.reset(token)
            phase = attempt_phase
            break
        return response, phase

    async def compile(self, message, live=None):
        self.loop_lag.take()  # this turn's window starts here, not at the end of the last reply
        if message.id not in self.prepared:
            self._note_call_answer(message)
            self._start_speculation(message)
            # A save still committing from the last turn must land first, or this turn's context would miss it.
            await self._settle_memory_saves()
            # So must the mark on an early turn just retired, or its fragment would still be history.
            await self._settle_retired()
            if self._retired_while_settling(message, live):
                return None
            # From here this compile creates a turn: a closer waiting for it must be waited for (no await before).
            self._mark_posted()
            started = time.perf_counter()
            turn_start_begin = started
            try:
                response, phase = await self._post_turn_start(message)
            except BaseException:
                self._drop_speculation()
                raise
            self.prepared[message.id] = response.json()
            turn_id = self.prepared[message.id]["turn_id"]
            self._bind_turn_anchor(message.id, turn_id)
            self.turn_stages[turn_id] = {}
            self._record_stage(turn_id, "turn_start_ms", started)
            self.compiled_at[turn_id] = started
            self._shadow_speculation(turn_id, message)
            self._record_offset(turn_id, "t_turn_start_begin_ms", turn_start_begin, first_only=True)
            self._record_offset(turn_id, "t_turn_start_end_ms", time.perf_counter(), first_only=True)
            _record_value(self, turn_id, "turn_start_server_ms", _header_int(response, "x-server-ms"), first_only=True)
            _record_value(self, turn_id, "turn_start_db_ms", _header_int(response, "x-db-ms"), first_only=True)
            _record_value(
                self, turn_id, "api_connect_ms", phase.provider_connect_ms if phase else None, first_only=True
            )
            _record_value(
                self, turn_id, "api_headers_ms", phase.provider_headers_ms if phase else None, first_only=True
            )
            _record_value(self, turn_id, "api_body_ms", phase.provider_body_ms if phase else None, first_only=True)
        if live is not None and not live():
            return None  # an abandoned early turn must not touch the state the live turn owns
        result = self.prepared[message.id]
        previous_turn = self.current_turn
        self.current_turn = result["turn_id"]
        if previous_turn is not None and previous_turn != self.current_turn:
            # The filler phrase stays until that turn's playout is persisted; a fast next turn must not lose it.
            self.reassurance.finish(previous_turn)
        self.current_text = message.text_content or ""
        await self._publish_resync()
        await self._apply_voice_settings(result["context"])
        decided = False
        # A confirmation/rejection utterance is never itself a capture, with or
        # without a pending proposal.
        decision_utterance = (
            _memory_decision(message.text_content) is not None or _clarify_decision(message.text_content) is not None
        )
        if message.id != self.memory_message:
            # The SDK compiles a user message twice (turn hook + llm_node); decide once.
            decided_now = await self._decide_memory(message, result["turn_id"], live)
            if decided_now is None:
                return None
            decided = decided_now
        proposal = result.get("memory_proposal")
        if (
            not decided
            and not decision_utterance
            and self.tool_armed_turn != result["turn_id"]
            and proposal is not None
            and not is_referential(proposal.get("text") or "")
        ):
            if self._proposal_key(proposal) != self._proposal_key(self.memory_proposal):
                # Only a new proposal identity re-arms the question. Repeated
                # compiles of the same proposal must not re-emit or re-arm it.
                self.memory_prompted_key = None
                self.memory_question_key = None
            self.memory_proposal = proposal
            self.memory_question_turn = result["turn_id"]
        return result["context"]

    async def _apply_voice_settings(self, context):
        """Apply the turn's saved voice and pace before this turn's reply is synthesized.

        Both are part of the frozen turn snapshot, so a change made since the previous turn (in Settings, by voice
        command, or in another tab) is picked up at this turn's synthesis boundary: the live voice switch of #112.
        Legacy snapshots without a model request keep the provider default.
        """
        request = context.get("model_request") if isinstance(context, Mapping) else None
        settings = request.get("settings") if isinstance(request, Mapping) else None
        if not isinstance(settings, Mapping):
            settings = {}
        await self.apply_saved_voice(_saved_voice(context))
        tts = self._live_tts()
        if tts is not None:
            self.speaking_speed_control.apply(tts, settings.get("speaking_speed"))

    def _live_tts(self):
        try:
            session = self.session
        except RuntimeError:
            # Unit callers may compile outside a running session; nothing to configure.
            return None
        return getattr(session, "tts", None)

    async def apply_saved_voice(self, voice_id: object) -> None:
        """Speak from the next synthesis in ``voice_id`` (a server-saved voice) and tell the browser it is active.

        Pace support depends on the voice, so the speed control follows it. A voice already speaking sends nothing.
        """
        tts = self._live_tts()
        if tts is None:
            return
        before = self.voice_control.voice_id
        active = self.voice_control.apply(tts, voice_id)
        if active is None or active == before:
            return
        # The plugin keeps the pace across a model change; only whether pace is supported follows the voice.
        self.speaking_speed_control.voice_id = active
        if self.publish is not None:
            try:
                await self.publish({"active_voice_id": active})
            except Exception:
                logging.warning("Active voice publication failed; the browser keeps its last confirmed voice")

    async def _resolve_memory(self, decision: str) -> None:
        proposal = self.memory_proposal
        try:
            response = await self.backend.post(
                "/internal/agent/memory/confirm",
                json={"token": proposal["token"], "decision": decision},
            )
        except httpx.HTTPError:
            self.memory_proposal = None
            self.memory_clarify = False
            self.memory_question_turn = None
            self.memory_outcome = "failed"
            if self.notify:
                await self.notify("MEMORY_SAVE_FAILED")
            return
        detail: dict = {}
        if not response.is_success:
            try:
                raw = response.json().get("detail", {})
                detail = raw if isinstance(raw, dict) else {}
            except (ValueError, AttributeError):
                detail = {}
            if self.notify:
                await self.notify(detail.get("code") or "MEMORY_SAVE_FAILED")
        if response.is_success:
            self.memory_proposal = None
            self.memory_clarify = False
            self.memory_question_turn = None
            self.memory_prompted_key = None
            self.memory_question_key = None
            try:
                status = response.json().get("status", "")
            except (ValueError, AttributeError):
                status = ""
            self.memory_outcome = "replace" if status in {"corrected", "retracted"} else decision
        elif detail.get("code") == "MEMORY_CLARIFICATION_REQUIRED" and isinstance(detail.get("token"), str):
            # Adopt the server-issued clarification revision. The old token can
            # never authorize a replacement, and the replacement question must
            # name the existing fact rather than asking the initial save question.
            self.memory_proposal = {
                **proposal,
                "token": detail["token"],
                "confirmation_id": detail.get("confirmation_id"),
                "confirmation_revision": detail.get("confirmation_revision"),
                "target_id": detail.get("target_id"),
                "target_version": detail.get("target_version"),
                "question": detail.get("question") or proposal.get("question"),
            }
            self.memory_clarify = True
            self.memory_prompted_key = None
            self.memory_question_key = None
            self.memory_outcome = "clarify"
        else:
            self.memory_proposal = None
            self.memory_clarify = False
            self.memory_question_turn = None
            self.memory_prompted_key = None
            self.memory_question_key = None
            self.memory_outcome = "failed"

    async def _send_reservation(self, provider: str, characters: int) -> None:
        if not self.global_limits:
            return
        response = await self.backend.post(
            "/internal/development/reserve", json={"provider": provider, "characters": characters}
        )
        response.raise_for_status()

    def _record_usage(self, turn_id: str | None, event, cache_hit: int | None = None) -> None:
        """Keep each completed model call's token counts for this turn's metrics (charged to the usage window)."""
        turn_id = self.speculation_alias.get(turn_id, turn_id) if turn_id else turn_id
        usage = model_usage(event, cache_hit)
        if turn_id and usage is not None:
            self.turn_usage.setdefault(turn_id, []).append(usage)

    async def _report_reservation(self, exc: httpx.HTTPStatusError) -> None:
        if self.notify:
            await self.notify(
                "DAILY_BUDGET_EXHAUSTED" if exc.response.status_code == 429 else "BUDGET_SERVICE_UNAVAILABLE"
            )

    async def _reserve_speech(self, characters: int) -> None:
        # Speech characters only: the model's daily budget is counted by the API from each turn's reported usage.
        await self._send_reservation(self.tts_budget_provider, characters)

    def _spawn_refill(self, refill) -> asyncio.Task[None]:
        if self.speech_stopped:
            refill.close()
            raise RuntimeError("SPEECH_STOPPED")
        task = asyncio.create_task(refill)
        self.speech_refills.add(task)

        def settled(done: asyncio.Task[None]) -> None:
            self.speech_refills.discard(done)
            if not done.cancelled():
                # Retrieved here: a refused refill matters only if its text is needed.
                done.exception()

        task.add_done_callback(settled)
        return task

    async def stop_speech_refills(self) -> None:
        self.speech_stopped = True
        refills = list(self.speech_refills)
        for refill in refills:
            refill.cancel()
        await asyncio.gather(*refills, return_exceptions=True)

    async def tts_node(self, text, model_settings):
        turn_id = self.current_turn
        first_take = True

        async def budgeted_text():
            # tts_reserve_ms is how long the first words waited for paid characters.
            nonlocal first_take
            async for part in text:
                while part:
                    # Charge before forwarding text. Interrupted/failed reservations are retained.
                    filler = part.strip() in PHRASES
                    started = time.perf_counter()
                    try:
                        covered = await self.speech_budget.take(len(part), report=not filler)
                    except Exception:
                        # A refused reassurance is dropped silently; the real answer still reports.
                        if filler:
                            break
                        raise
                    if first_take:
                        first_take = False
                        self._record_stage(turn_id, "tts_reserve_ms", started, first_only=True)
                        self._record_offset(turn_id, "t_tts_first_ms", time.perf_counter(), first_only=True)
                    yield part[:covered]
                    part = part[covered:]

        async for frame in Agent.default.tts_node(self, budgeted_text(), model_settings):
            yield frame

    def _speech_handle(self):
        """The speech this reply belongs to; an early reply is not scheduled yet, so it is not ``current_speech``."""
        try:
            from livekit.agents.voice.agent_activity import _SpeechHandleContextVar

            handle = _SpeechHandleContextVar.get(None)
        except ImportError:
            handle = None
        return handle if handle is not None else self.session.current_speech

    def note_transcript(self, event) -> None:
        if self.preemptive and getattr(event, "is_final", False):
            logging.debug("preempt: final segment noted")
            self.recent_finals.add(getattr(event, "transcript", "") or "")

    def _cancel_preemption(self) -> None:
        """Tell the SDK not to adopt its early reply (it then answers the finalized turn afresh)."""
        try:
            activity = getattr(self.session, "_activity", None)
        except RuntimeError:  # not running inside a session
            return
        cancel = getattr(activity, "_cancel_preemptive_generation", None)
        if callable(cancel):
            cancel()

    def _retire_preempt(self) -> None:
        """Drop an early turn nobody adopted: close it as failed so no later prompt can read it."""
        entry, self.preempt = self.preempt, None
        if entry is None or entry.adopted or entry.retired:
            return
        entry.retired = True
        logging.debug("preempt: retired %s turn=%s", entry.message_id[-6:], entry.turn_id)
        if not entry.decided.done():
            entry.decided.set_result(False)
        if not entry.ready.done():
            entry.ready.set_result(False)
        # Memory state the discarded interim compile armed must not reach the next real turn.
        if entry.saved and (self.memory_message == entry.message_id or self.current_turn == entry.turn_id):
            for name, value in entry.saved.items():
                setattr(self, name, value)
        self._finalize_retired(entry)

    def _close_orphan(self, entry: EarlyTurn, user, task) -> None:
        """Finalize the turn an abandoned early open created after all."""
        if task.cancelled() or task.exception() is not None or user.id not in self.prepared:
            return
        entry.turn_id = self.prepared[user.id]["turn_id"]
        self._finalize_retired(entry)

    def _finalize_retired(self, entry: EarlyTurn) -> None:
        if entry.closing is not None:
            return  # the turn/start was still in flight when it retired; that closer finalizes it, exactly once
        if entry.turn_id is None:
            opening = entry.opening
            if opening is not None and not opening.done():
                # The API may already have committed the fragment: the next turn start waits for this close.
                entry.closing = self._track_retiring(self._close_when_open(entry, opening))
                self.retiring_opening[entry.closing] = opening
                return
            # Opened but not yet resumed: the turn exists now, so close it here rather than after the next turn start.
            prepared = self.prepared.get(entry.message_id) if opening is not None and not opening.cancelled() else None
            if prepared is None:
                return
            entry.turn_id = prepared["turn_id"]
        # Superseded: the transcript fragment leaves the history; the full utterance is the turn that replaced it.
        if self._release_retired(entry.turn_id):
            self._track_retiring(self._finalize_turn(entry.turn_id, "", "failed", superseded=True))

    async def _close_when_open(self, entry: EarlyTurn, opening: asyncio.Future) -> None:
        await asyncio.wait([opening])  # never raises the opening's error; a cancelled closer still stops here
        prepared = self.prepared.get(entry.message_id)
        if opening.cancelled() or prepared is None:
            return  # the turn was never created
        entry.turn_id = prepared["turn_id"]
        if self._release_retired(entry.turn_id):
            await self._finalize_turn(entry.turn_id, "", "failed", superseded=True)

    def _release_retired(self, turn_id: str) -> bool:
        """Release a retired turn's per-turn state; False when it needs no superseded finalize."""
        # ``prepared`` keeps the entry: the cancelled reply may still be unwinding and reads it.
        if turn_id in self.persisting or turn_id in self.retired_turns:
            return False  # a started playout finalizes the turn (interrupted) by itself
        self.retired_turns.add(turn_id)
        self.turn_stages.pop(turn_id, None)
        self.turn_anchor.pop(turn_id, None)
        # Never persisted, so the per-turn prediction and speculation entries are released here.
        self.compiled_at.pop(turn_id, None)
        self.compiled_requests.pop(turn_id, None)
        self.compiled_app_states.pop(turn_id, None)
        for placeholder in [key for key, owner in self.speculation_alias.items() if owner == turn_id]:
            del self.speculation_alias[placeholder]
        self.reassurance.finish(turn_id)
        return True

    def _track_retiring(self, work) -> asyncio.Task:
        task = asyncio.create_task(work)
        self.pending.add(task)
        self.retiring.add(task)

        def settled(done: asyncio.Task) -> None:
            self.pending.discard(done)
            self.retiring.discard(done)
            self.retiring_opening.pop(done, None)
            if not done.cancelled() and done.exception() is not None:
                logging.warning("Closing an abandoned early turn failed", exc_info=done.exception())

        task.add_done_callback(settled)
        return task

    async def _adopt_preempt(self, text: str) -> bool:
        """Let the finalized turn take over the early reply, which already opened its turn."""
        entry = self.preempt
        if (
            entry is None
            or entry.mode != "early"
            or self.is_command(text)
            or not transcripts_equivalent(entry.text, text)
        ):
            return False
        try:
            opened = await asyncio.wait_for(asyncio.shield(entry.ready), timeout=3.0)
        except Exception:
            return False
        except BaseException:
            self._retire_preempt()  # the hook itself is being cancelled: never leave the gate hanging
            raise
        if not opened or entry.retired or self.preempt is not entry or entry.turn_id is None:
            return False
        logging.debug("preempt: adopted %s", entry.message_id[-6:])
        entry.adopted = True
        self.preempt = None
        if not entry.decided.done():
            entry.decided.set_result(True)
        return True

    async def on_user_turn_completed(self, turn_ctx, new_message):
        started = time.perf_counter()
        if self.preemptive:
            logging.debug("preempt: hook %s early=%s", new_message.id[-6:], self.preempt is not None)
        self.recent_finals.clear()
        if self.preempt is not None:
            early = self.preempt
            if await self._adopt_preempt(new_message.text_content or ""):
                # The adopted reply is this turn's reply: its filler is timed from this hook, like any other turn's.
                if early.turn_id is not None:
                    self.reassurance.begin(early.turn_id, started)
                return
            self._cancel_preemption()
            self._retire_preempt()
        if self.is_command(new_message.text_content or ""):
            self.suppressed.add(new_message.id)
            return
        self.turn_anchor_pending[new_message.id] = started
        try:
            await self.compile(new_message)
        except UsageLimitReached as refusal:
            await self._refuse_for_usage(new_message.id, refusal)
            return
        finally:
            self.turn_anchor_pending.pop(new_message.id, None)
        self.reassurance.begin(self.prepared[new_message.id]["turn_id"], started)

    async def _refuse_for_usage(self, message_id: str, refusal: UsageLimitReached) -> None:
        """No turn was recorded: tell the app, and let the reply speak the fixed notice."""
        # At most one pending notice: an early reply that already spoke it leaves nothing behind for later turns.
        self.usage_refusals = {message_id: refusal.line}
        if self.notify:
            await self.notify(refusal.code)

    async def command_for(self, message) -> dict | None:
        """Ask the API to interpret one finalized turn, once per turn.

        A transport/5xx failure is retried once: the request id derives from the
        source turn and the endpoint replays a committed result, so the retry
        cannot double-apply. If both attempts fail, the turn continues through
        the guarded conversational path; no success is spoken for it.
        """
        if message.id not in self.commands:
            started = time.perf_counter()
            command_begin = started
            result = None
            for attempt in range(2):
                phase = CompletionState()
                token = api_phase_state.set(phase)
                try:
                    response = await self.backend.post(
                        "/internal/agent/command", json={"turn_id": self.prepared[message.id]["turn_id"]}
                    )
                    response.raise_for_status()
                    turn_id = self.prepared[message.id]["turn_id"]
                    _record_value(
                        self, turn_id, "command_server_ms", _header_int(response, "x-server-ms"), first_only=True
                    )
                    _record_value(self, turn_id, "command_db_ms", _header_int(response, "x-db-ms"), first_only=True)
                    body = response.json()
                    _record_value(self, turn_id, "command_api_headers_ms", phase.provider_headers_ms, first_only=True)
                    result = body.get("command")
                    memory_op = body.get("memory_op")
                    if isinstance(memory_op, dict):
                        self.memory_ops[message.id] = memory_op
                    break
                except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    retryable = isinstance(exc, httpx.TransportError) or (
                        isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code >= 500
                    )
                    if attempt == 0 and retryable:
                        continue
                    logging.error("Finalized command resolution failed; continuing conversationally")
                    break
                finally:
                    api_phase_state.reset(token)
            self.commands[message.id] = result if isinstance(result, dict) else None
            turn_id = self.prepared[message.id]["turn_id"]
            self._record_stage(turn_id, "command_ms", started, first_only=True)
            self._record_offset(turn_id, "t_command_begin_ms", command_begin, first_only=True)
            self._record_offset(turn_id, "t_command_end_ms", time.perf_counter(), first_only=True)
        return self.commands[message.id]

    def _fixed_reply(self, user, turn_id: str) -> str | None:
        """A deterministic line that replaces the model this turn, if any.

        A forced question is delivered once. In Wordle mode a bare yes or no reaching this point has nothing
        to answer (the client takes yes/no while it waits for one), so it is told so without a model call.
        Anything else goes to the model under the strict game prompt, with the Wordle tools.
        """
        if self.forced_speech is not None and self.forced_speech[0] == turn_id:
            _, forced = self.forced_speech
            self.forced_speech = None
            return forced
        # A consent question armed before the popup opened is still asked; the line never swallows it.
        if (
            self.wordle_active()
            and not self._question_due()
            and self.memory_outcome is None  # the answer to a consent question is still spoken
            and is_yes_or_no(user.text_content or "")
        ):
            return self._finished_nudge() if self.wordle_finished() else NO_GUESS_WAITING
        return None

    def _wordle_nudge(self) -> str:
        """The line back to the game: never ask for a guess once today's game is won or lost."""
        return self._finished_nudge() if self.wordle_finished() else WORDLE_MODE_NUDGE

    def _finished_nudge(self) -> str:
        return WORDLE_FINISHED_ROUNDS_NUDGE if self.wordle_rounds else WORDLE_FINISHED_NUDGE

    async def _command_speech(self, command: Mapping[str, Any], turn_id: str) -> str:
        """Apply a command result for ``turn_id`` and return the line to speak.

        WORDLE_OPEN (Jev heard a loose "let's play Wordle") runs the same server play as the play_wordle
        tool, which opens the popup; the command is not published and its spoken hint covers a failed play.
        With the popup already open it reads the board instead, so the user is never told to open it.
        """
        if command.get("detail") == WORDLE_OPEN_DAILY_DETAIL:
            # Today's puzzle by name: shown even when it is done or a random round is on screen.
            return await self._wordle_direct("wordle-play", turn=turn_id, mode="daily") or command["spoken"]
        if command.get("detail") == WORDLE_OPEN_DETAIL:
            if self.wordle_active():
                return await self._wordle_direct("wordle-status", turn=turn_id) or WORDLE_ALREADY_OPEN
            return await self._wordle_direct("wordle-play", turn=turn_id) or command["spoken"]
        game_action = WORDLE_GAME_ACTIONS.get(str(command.get("detail")))
        if game_action is not None:
            return await self._wordle_game_speech(game_action, turn_id) or command["spoken"]
        # "End the call?" is a question: the next yes or no belongs to /command (see _note_call_answer).
        self.call_question_open = command.get("detail") in CALL_CONFIRMATION_DETAILS
        await self._publish_command(command)
        settings = command.get("settings")
        if command.get("action") == "SelectApprovedVoice" and isinstance(settings, Mapping):
            # The confirmation itself is spoken in the new voice.
            await self.apply_saved_voice(settings.get("approved_voice_id"))
        return command["spoken"]

    async def _wordle_game_speech(self, action: str, turn_id: str) -> str | None:
        """Run a game action Jev heard while the popup is open ("I give up", "new game"); ``None`` speaks the hint.

        Giving up ("reveal") speaks a hint mid-game and the answer only once the game is over (owner, 3 Dec); the
        others run the same direct action as the model's Wordle tools. Nothing runs once the popup has closed.
        """
        if not self.wordle_active():
            return None
        if action == "another":
            return await self._wordle_direct("wordle-play", turn=turn_id, mode="new")
        return await self._wordle_direct("wordle-hint" if action == "reveal" else action, turn=turn_id)

    async def _publish_command(self, command: Mapping[str, Any]) -> None:
        # An applied command or memory change can change what the next prompt is built from.
        self.note_context_changed()
        if self.publish is None:
            return
        for attempt in range(2):
            try:
                await self.publish(dict(command))
                return
            except Exception:
                if attempt == 1:
                    break
        # The effect is committed but the UI did not receive it. Never retry the
        # command; ask the next turn boundary to resync the server snapshot.
        self.command_resync_required = True
        logging.error("Finalized command result publication failed; resync required")

    async def _publish_resync(self) -> None:
        """At most once per turn boundary: tell the UI to refetch settings."""
        if not self.command_resync_required or self.publish is None:
            return
        try:
            await self.publish({"resync": True})
        except Exception:
            logging.error("Command resync publication failed; will retry next turn")
            return
        self.command_resync_required = False

    async def llm_node(self, chat_ctx, tools, model_settings):
        # Also covers typed input, repeated inference after tool calls and early (preemptive) replies.
        user = _user_message(chat_ctx)
        if user is None:
            return
        if user.id in self.suppressed:
            self.suppressed.discard(user.id)
            return
        refused = self.usage_refusals.pop(user.id, None)
        if refused is not None:
            yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=refused))
            return
        try:
            reply = self._turn_reply(user, chat_ctx, tools, model_settings)
            async with aclosing(reply):
                async for chunk in reply:
                    yield chunk
        except UsageLimitReached as refusal:
            # Typed input and early (preemptive) replies open the turn here, not in the turn hook: refuse the same way.
            await self._refuse_for_usage(user.id, refusal)
            self.usage_refusals.pop(user.id, None)
            yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=refusal.line))

    async def _turn_reply(self, user, chat_ctx, tools, model_settings):
        """Open the turn (early when the final transcript is already covered) and serve its reply."""
        early_turn = None
        covered = self.preemptive and self.recent_finals.covers(user.text_content or "")
        if self.preemptive and user.id not in self.prepared:
            logging.debug(
                "preempt: llm_node for unseen %s covered=%s finals=%s",
                user.id[-6:],
                covered,
                self.recent_finals.size(),
            )
        if covered and user.id not in self.prepared:
            logging.debug("preempt: early reply requested for %s", user.id[-6:])
            early_turn = await self._open_early_turn(user)
            logging.debug("preempt: opened %s mode=%s retired=%s", user.id[-6:], early_turn.mode, early_turn.retired)
            if early_turn.mode == "wait" or early_turn.retired:
                return
        try:
            served = self._serve(user, chat_ctx, tools, model_settings, gate=early_turn)
            async with aclosing(served):
                async for chunk in served:
                    yield chunk
        finally:
            if early_turn is not None and not early_turn.adopted:
                self._retire_preempt_entry(early_turn)

    async def _open_early_turn(self, user) -> EarlyTurn:
        """Open the turn for an early reply, unless state the real turn would change is in play."""
        self._retire_preempt()
        text = user.text_content or ""
        entry = EarlyTurn(user.id, text, asyncio.get_running_loop().create_future())
        self.preempt = entry
        if (
            self.memory_proposal is not None
            or self._question_due()
            or self.wordle_active()
            or self.is_command(text)
            or (self.call_question_open and parse_call_confirmation(text) is not None)
            or self.forced_speech is not None
            or self.memory_outcome is not None
        ):
            # The turn hook must run first; it cancels this reply and the SDK answers afresh.
            entry.mode = "wait"
            return entry
        entry.saved = {
            name: getattr(self, name)
            for name in (
                "memory_proposal",
                "memory_question_turn",
                "memory_prompted_key",
                "memory_question_key",
                "memory_clarify",
                "memory_outcome",
                "memory_message",
                "current_turn",
                "current_text",
            )
        }
        opening = asyncio.ensure_future(self.compile(user, live=lambda: not entry.retired))
        entry.opening = opening
        try:
            await asyncio.shield(opening)
        except BaseException:
            # Never store the error: a waiting hook would re-raise it (a CancelledError would cancel the hook).
            if not entry.ready.done():
                entry.ready.set_result(False)
            self._retire_preempt_entry(entry)
            if not opening.done():  # the backend may still create the turn: close it when it does
                opening.add_done_callback(lambda task: self._close_orphan(entry, user, task))
            else:
                self._close_orphan(entry, user, opening)
            raise
        if user.id not in self.prepared:
            return entry
        entry.turn_id = self.prepared[user.id]["turn_id"]
        if entry.retired:  # retired while the turn was still opening: close it now
            self._finalize_retired(entry)
        elif not entry.ready.done():
            entry.ready.set_result(True)
        return entry

    def _retire_preempt_entry(self, entry: EarlyTurn) -> None:
        if not entry.retired and not entry.adopted:
            self.preempt = entry
            self._retire_preempt()

    async def _serve(self, user, chat_ctx, tools, model_settings, *, gate=None):
        snapshot = await self.compile(user)
        turn_id = self.prepared[user.id]["turn_id"]
        self.reassurance.begin_if_missing(turn_id, time.perf_counter())
        started = self.reassurance.started_at(turn_id)
        direct = await self._wordle_reply_text(user, snapshot, chat_ctx, tools)
        if direct is not None:
            # The application owns Wordle speech; an armed memory question must not follow it.
            self._disarm_memory_proposal()
            if started is not None:
                self._record_stage(turn_id, "first_answer_ms", started, first_only=True)
            yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=direct))
            self._schedule_persistence(user, self._speech_handle())
            return
        # An exact "remember that X" is handed straight to the memory tool: no model call decides the obvious.
        fact = self._direct_fact(user, turn_id)
        early = None if fact is not None else self._start_reply_early(user, snapshot, chat_ctx, tools, model_settings)
        peek = (
            self._start_forced_peek(user, snapshot, chat_ctx, tools) if gate is not None and early is not None else None
        )
        try:
            if gate is not None:
                logging.debug("preempt: waiting for adoption of %s", user.id[-6:])
                decided = await asyncio.shield(gate.decided)
                logging.debug("preempt: gate decided=%s for %s", decided, user.id[-6:])
                if not decided:
                    return  # an early reply never acts on a transcript the turn may still replace
                # Adopted: nothing was spoken before this point, and the turn hook has restarted the filler clock.
                started = self.reassurance.started_at(turn_id)
            command = await self._command_or_direct(user, fact)
            if peek is not None:
                # /command has answered: a peek still running could only start a call nobody will use.
                peek.cancel()

            def on_filler(phrase: str) -> None:
                if started is not None:
                    self._record_stage(turn_id, "reassurance_ms", started, first_only=True)
                self.reassurance_fillers[turn_id] = phrase

            def on_answer() -> None:
                if started is not None:
                    self._record_stage(turn_id, "first_answer_ms", started, first_only=True)

            reply = self._reply(user, snapshot, chat_ctx, tools, model_settings, command, early)
            chunks = with_reassurance(
                reply,
                self.reassurance,
                turn_id,
                # An early reply reaches this line only once the turn adopted it, so it gets the filler too.
                allowed=self._reassurance_allowed(user, command, turn_id),
                on_filler=on_filler,
                on_answer=on_answer,
            )
            async with aclosing(chunks):
                async for chunk in chunks:
                    yield chunk
        finally:
            await self._end_serve(user, early, peek)

    def _held_reply(self, user, early, usable: bool, forced: dict | None):
        """The held reply this turn may release, cancelling every other one.

        The unforced early reply when nothing is forced; the forced call started during the end-of-turn wait
        (EARLY_MEMORY_TOOL) when ``/command`` forced that very tool; otherwise none, and a fresh call is made.
        """
        forced_held = self.forced_early.get(user.id)
        held = None
        if usable and forced is None:
            held = early
        elif usable and forced_held is not None and forced is not None and forced_held[0] == forced["function"]["name"]:
            held = forced_held[1]
        for other in (early, forced_held[1] if forced_held is not None else None):
            if other is not None and other is not held:
                other.cancel()
        return held

    async def _end_serve(self, user, early, peek) -> None:
        """Stop whatever this turn held: the peek, the early reply, the early forced call and an unused speculation."""
        if self.speculation is not None and self.speculation.message_id == user.id:
            self._drop_speculation()
        if peek is not None:
            peek.cancel()
        if early is not None:
            await early.discard()
        held = self.forced_early.pop(user.id, None)
        if held is not None:
            await held[1].discard()

    async def _decide_memory(self, message, turn_id: str, live) -> bool | None:
        """Answer the pending memory question with this message, once per message.

        Returns whether the message decided it, or ``None`` when an early compile was abandoned while Jev's answer
        was read (the live compile then decides afresh).
        """
        self.memory_message = message.id
        self.memory_outcome = None
        if self.memory_proposal is None:
            return False
        if self._proposal_key(self.memory_proposal) != self.memory_prompted_key:
            # The specific question for this proposal was never
            # delivered; the utterance cannot be consent for it.
            self._drop_memory_question()
            return False
        decision = (
            _clarify_decision(message.text_content) if self.memory_clarify else _memory_decision(message.text_content)
        )
        if decision is None:
            # The exact words missed ("yeah sure", "nah"): Jev's answer from the turn's one classification
            # decides. The words above stay the fallback when Jev is missing or slow.
            decision = await self._jev_memory_answer(turn_id, clarify=self.memory_clarify)
            if live is not None and not live():
                self.memory_message = None
                return None
        if decision is None:
            # A proposal is a one-shot for the next user turn; never stay armed
            # across unrelated acknowledgements.
            self._drop_memory_question()
            return False
        await self._resolve_memory(decision)
        # One turn, one decision: the utterance that resolved the
        # pending proposal must not also be enqueued as a new
        # capture candidate, nor reclassified as a command.
        self.command_blocked_turn = message.id
        self.decision_turn = turn_id
        return True

    def _drop_memory_question(self) -> None:
        self.memory_proposal = None
        self.memory_clarify = False
        self.memory_prompted_key = None
        self.memory_question_key = None
        self.memory_outcome = "not_saved"

    async def _jev_memory_answer(self, turn_id: str, *, clarify: bool) -> str | None:
        """Jev's yes or no to the worker's pending memory question, read from the turn's classification (no new call).

        The read-only peek returns the answer the turn/start classification already holds; ``None`` (no confident plain
        answer, Jev missing or slow) keeps the exact-word result.
        """
        try:
            response = await self.backend.post(
                "/internal/agent/command/peek", json={"turn_id": turn_id}, timeout=PEEK_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            answer = response.json().get("answer")
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return _jev_memory_decision(answer, clarify=clarify)

    def _start_forced_peek(self, user, snapshot, chat_ctx, tools) -> asyncio.Task | None:
        """While the end of turn is decided, ask which memory tool Jev would force, and hold that call already.

        Read-only at the API. The held call yields nothing until the turn is adopted and ``/command`` forces the same
        tool (``_reply``); otherwise it is discarded. Its tool call can only run after adoption, like any reply's.
        """
        turn_id = self.prepared[user.id]["turn_id"]
        if not self.early_memory_tool or user.id in self.memory_forced or self.decision_turn == turn_id:
            return None

        async def peek() -> None:
            try:
                response = await self.backend.post(
                    "/internal/agent/command/peek", json={"turn_id": turn_id}, timeout=PEEK_TIMEOUT_SECONDS
                )
                response.raise_for_status()
                answer = response.json().get("memory_op")
            except (httpx.HTTPError, ValueError, AttributeError):
                return
            request, filtered, schemas = self._reply_request(user, snapshot, chat_ctx, tools)
            choice = forced_tool_choice(answer, {schema["name"] for schema in schemas})
            if choice is None or user.id in self.forced_early:
                return
            name = choice["function"]["name"]
            self.forced_early[user.id] = (
                name,
                EarlyReply(lambda report: self._stream_reply(request, filtered, choice)),
            )

        return asyncio.create_task(peek())

    def _reassurance_allowed(self, user, command, turn_id: str) -> bool:
        """Turns the model or application already owns speak deterministically, so never add a filler."""
        return (
            command is None
            and self.command_blocked_turn != user.id
            and self.decision_turn != turn_id
            and self.memory_outcome is None
            and not self._question_due()
            and not (self.forced_speech is not None and self.forced_speech[0] == turn_id)
            and not self.wordle_active()
        )

    def _start_reply_early(self, user, snapshot, chat_ctx, tools, model_settings) -> EarlyReply | None:
        """Start the reply this turn gets if it turns out not to be a command.

        Only for a turn whose request the command answer cannot change, except by
        forcing a memory tool; the reply is then thrown away and asked for again.
        Nothing it produces, tool calls and failures included, is seen before that.
        """
        spec = self._take_speculation(user.id)
        if (
            user.id in self.commands
            or self.command_blocked_turn == user.id
            or self.call_answer == user.id
            or self.memory_outcome is not None
            or (self.forced_speech is not None and self.forced_speech[0] == self.current_turn)
            or self._question_due()
            or self.wordle_active()
        ):
            if spec is not None:
                self._forget_speculation(spec)
            return None
        request, tools, _ = self._reply_request(user, snapshot, chat_ctx, tools)
        choice = model_settings.tool_choice if model_settings else None
        turn_id = self.prepared[user.id]["turn_id"]
        if spec is not None:
            unforced = choice is None or not is_given(choice)
            used = unforced and same_provider_request(spec.request, request)
            _record_value(self, turn_id, "speculation_used", int(used), first_only=True)
            if used:
                self._adopt_speculation(spec, turn_id)
                return spec.early
            self._forget_speculation(spec)
        # Not in ``pending``: its owner stops it, and shutdown must not wait for a provider that will not close.
        return EarlyReply(lambda report: self._stream_reply(request, tools, choice))

    def _question_due(self) -> bool:
        proposal = self.memory_proposal
        return proposal is not None and self.memory_question_key != self._proposal_key(proposal)

    def _reply_request(self, user, snapshot, chat_ctx, tools):
        # The turn this snapshot was compiled for, not the newest turn: a later utterance may
        # already have moved ``current_turn`` while this reply is still being built.
        turn_id = self.prepared[user.id]["turn_id"]
        request = snapshot_request(snapshot, turn_id)
        tools = self._offered_tools(tools)
        schemas = [build_legacy_openai_schema(tool)["function"] for tool in tools]
        continuation = _continuation(chat_ctx, user, self.reassurance_fillers.get(turn_id))
        return _with_continuation(request, continuation, schemas), tools, schemas

    async def _reply(self, user, snapshot, chat_ctx, tools, model_settings, command, early):
        reply_started = time.perf_counter()
        # This reply's own turn: a later utterance may already have moved ``current_turn``.
        turn_id = self.prepared[user.id]["turn_id"]
        if command is not None:
            if early is not None:
                early.cancel()
            spoken = await self._command_speech(command, turn_id)
            # Nothing the model says is heard on a command turn; TTS remains budgeted
            # and the deterministic spoken line is the whole assistant turn.
            self._record_stage(turn_id, "release_wait_ms", reply_started, first_only=True)
            yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=spoken))
            handle = self._speech_handle()
            self._schedule_persistence(user, handle)
            return
        fixed = self._fixed_reply(user, turn_id)
        if fixed is not None:
            self._record_stage(turn_id, "release_wait_ms", reply_started, first_only=True)
            yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=fixed))
            handle = self._speech_handle()
            self._schedule_persistence(user, handle)
            return
        proposal = self.memory_proposal
        key = self._proposal_key(proposal)
        if proposal is not None and self._question_due():
            # Deliver the exact confirmation question deterministically. Merely
            # yielding the text proves nothing: consent is armed only once the
            # resulting speech has fully played out.
            question = proposal.get("question") or f"Should I remember this: {proposal.get('text', '')}?"
            self.memory_question_key = key
            self._record_stage(turn_id, "release_wait_ms", reply_started, first_only=True)
            yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=question))
            handle = self._speech_handle()
            if handle is not None:
                self._schedule_prompt_confirmation(key, handle)
                # The deterministic question is the turn's spoken answer, so it
                # must still be persisted like any other assistant turn.
                self._schedule_persistence(user, handle)
            return
        handle = self._speech_handle()
        self._schedule_persistence(user, handle)
        request, tools, schemas = self._reply_request(user, snapshot, chat_ctx, tools)
        # The held reply was asked for before these could be known.
        usable = self.memory_outcome is None and not self.wordle_active()
        if self.memory_outcome is not None:
            outcome, self.memory_outcome = self.memory_outcome, None
            note = {
                "save": "The memory save succeeded; confirm to the user that it is saved.",
                "failed": "The memory save failed; apologise and do not claim it was saved.",
                "discard": "The user declined the memory save; do not claim it was saved.",
                "clarify": (
                    "An existing saved fact conflicts with this update. Ask the user to confirm replacing it; "
                    "do not claim it was saved until they confirm."
                ),
                "replace": "The pending memory was replaced; tell the user the earlier fact was updated.",
                "not_saved": "The pending memory was not saved; do not claim it was saved.",
            }[outcome]
            request = _with_memory_note(request, note)
        tool_choice = model_settings.tool_choice if model_settings else None
        forced = self._forced_memory_choice(user.id, {schema["name"] for schema in schemas})
        if forced is not None:
            tool_choice = forced
        held = self._held_reply(user, early, usable, forced)
        used_early = held is not None
        model_started = None
        if used_early:
            self._record_offset(turn_id, "t_model_request_ms", held.started, first_only=True)
            stream = held.released(self._report_reservation)
        else:
            model_started = time.perf_counter()
            self._record_offset(turn_id, "t_model_request_ms", model_started, first_only=True)
            stream = self._stream_reply(request, tools, tool_choice)
        delivered = self._delivered(stream, turn_id, reply_started, model_started, held, used_early)
        async with aclosing(self._or_failure_line(delivered)) as spoken:
            async for chunk in spoken:
                yield chunk

    async def _or_failure_line(self, chunks):
        """Pass the reply through; a model failure before any word speaks the honest line instead of silence."""
        spoke = False
        try:
            async with aclosing(chunks):
                async for chunk in chunks:
                    spoke = True
                    yield chunk
        except GenerationFailure as failure:
            logging.warning("Generation failed: %s", failure.event.error_code)
            if self.notify:
                await self.notify("GENERATION_FAILED")
            if not spoke:
                yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=GENERATION_FAILED_LINE))

    async def _delivered(self, stream, turn_id, reply_started, model_started, early, used_early):
        """The model's chunks through the Wordle guard, with first-chunk timing."""
        async with aclosing(stream), aclosing(self._guard_wordle_prose(stream)) as guarded:
            async for chunk in guarded:
                self._record_stage(turn_id, "release_wait_ms", reply_started, first_only=True)
                if model_started is not None:
                    # A Wordle game buffers prose, so there this is when the guarded text is released.
                    self._record_stage(
                        turn_id,
                        "model_first_chunk_ms",
                        model_started,
                        first_only=True,
                    )
                    self._record_offset(turn_id, "t_model_first_chunk_ms", time.perf_counter(), first_only=True)
                self._record_early_chunk(turn_id, early, used_early)
                yield chunk

    def _record_early_chunk(self, turn_id: str | None, early, used_early: bool) -> None:
        if not used_early or early.first_item_at is None:
            return
        _record_value(
            self,
            turn_id,
            "model_first_chunk_ms",
            elapsed_ms(early.started, early.first_item_at),
            first_only=True,
        )
        self._record_offset(turn_id, "t_model_first_chunk_ms", early.first_item_at, first_only=True)

    async def _guard_wordle_prose(self, stream):
        """While a Wordle game is open, prose may not play the game: only a Wordle tool result may.

        The reply is buffered. Without a tool call, a read-back or confirmation question becomes the real
        submit, read back for a yes (the guess the user said, or the letters the model read back if the user said
        them), or else the nudge; a claimed mark, count or outcome becomes the server's real status; and once the game is won or
        lost a line asking for a guess becomes the offer to close.
        """
        if not self.wordle_active():
            async for chunk in stream:
                yield chunk
            return
        chunks = [chunk async for chunk in stream]
        said = "".join(c.delta.content or "" for c in chunks if c.delta)
        called = any(c.delta and c.delta.tool_calls for c in chunks)
        replaced = None if called else await self._wordle_prose_replacement(said)
        if replaced is not None:
            yield llm.ChatChunk(id=str(uuid4()), delta=llm.ChoiceDelta(content=replaced))
            return
        for chunk in chunks:
            yield chunk

    async def _wordle_prose_replacement(self, said: str) -> str | None:
        """The line to speak instead of tool-less Wordle-mode prose, or ``None`` to keep it."""
        text = self.current_text
        if reads_back_guess(said):
            word = extract_guess(text) or read_back_letters(said)
            # The model only asked, so the guess is always read back for a yes (the server speaks the same question
            # and the client arms it); the submit guard still refuses letters the user did not say.
            if word is None:
                return self._wordle_nudge()
            spoken = await self._wordle_direct("wordle-guess", word=word, confirm=True)
            return spoken or self._wordle_nudge()
        if claims_game_state(said):
            return await self._wordle_direct("wordle-status")
        if self.wordle_finished() and ASKS_FOR_GUESS.search(said):
            return self._finished_nudge()
        return None

    async def _wordle_reply_text(self, user, snapshot, chat_ctx, tools) -> str | None:
        """The application-owned Wordle reply for this turn, or ``None`` to leave the turn to the model.

        A read-back, a close or any other fixed line is spoken as it is. A guess recorded this turn (spoken, or the
        application turn for a guess made on the board) is worded by the model from the stored result.
        """
        recorded = self.wordle_typed.pop(user.id, None)
        fixed = recorded.spoken if recorded is not None else await self._wordle_turn_speech(user)
        if recorded is None:
            recorded = self.wordle_recorded.pop(self.prepared[user.id]["turn_id"], None)
        # A line with more than the result in it (a popup that could not be updated) stays the server's own.
        if fixed is None or recorded is None or fixed != recorded.spoken:
            return fixed
        return await self._worded_guess_reply(user, snapshot, chat_ctx, tools, recorded)

    async def _worded_guess_reply(self, user, snapshot, chat_ctx, tools, result: GuessResult) -> str:
        """One model call words the reply to a recorded guess from its stored result.

        The reply is checked whole before it is spoken (Wordle mode buffers every reply). A failed or timed-out call,
        a tool call, or a reply that contradicts the stored result is replaced by the server's own line.
        """
        try:
            request, offered, _ = self._reply_request(user, snapshot, chat_ctx, tools)
            stream = self._stream_reply(_with_memory_note(request, reply_note(result)), offered, "none")
            async with aclosing(stream):
                chunks = [chunk async for chunk in stream if chunk.delta]
        except (GenerationFailure, ValueError) as exc:
            logging.warning("Worded Wordle reply failed (%s); speaking the stored result", exc)
            return result.spoken
        said = "".join(chunk.delta.content or "" for chunk in chunks).strip()
        if any(chunk.delta.tool_calls for chunk in chunks) or reply_contradicts(said, result):
            logging.warning("Worded Wordle reply did not match the stored result; speaking the stored result")
            return result.spoken
        return said

    def wordle_guessed(self, via: object = None) -> None:
        """``wordle.guessed`` from the client: a guess was recorded outside speech; answer it once, in the call.

        The notice carries no game state. The reaction reads the stored game, so a forged or repeated notice can at
        most repeat a reply about the real board, and only once per guess.
        """
        if not self.wordle_active():
            return
        self.wordle_notice_via = via if isinstance(via, str) and via in SOURCES else "typed"
        if self.wordle_reaction is not None and not self.wordle_reaction.done():
            self.wordle_notice_again = True
            return
        task = asyncio.create_task(self._react_to_guesses())
        self.wordle_reaction = task
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)

    async def _react_to_guesses(self) -> None:
        while True:
            self.wordle_notice_again = False
            try:
                await self._react_once(self.wordle_notice_via)
            except Exception:
                # A background reply (a session closing under generate_reply, a failed playout) must never end the
                # call; the guess itself is already stored and the board shows it.
                logging.warning("Reply to a Wordle board guess failed", exc_info=True)
            if not self.wordle_notice_again:
                return

    async def _react_once(self, via: str) -> None:
        """Read the stored game; when its newest guess is not answered yet, open an application turn for it."""
        try:
            session = self.session
        except RuntimeError:
            return  # no call is live
        try:
            response = await self.backend.post("/internal/agent/wordle/latest")
            response.raise_for_status()
            result = guess_result(response.json())
        except (httpx.HTTPError, ValueError):
            logging.warning("Reading the Wordle game failed; the board guess gets no spoken reply")
            return
        if result is None or result.key == self.wordle_reacted or not self.wordle_active():
            return
        self.wordle_reacted = result.key
        if not await _user_quiet(session):
            return
        # The user side is the application's note with the stored result, so later turns know the guess and outcome.
        message = llm.ChatMessage(role="user", content=[application_note(result, via)])
        self.wordle_typed[message.id] = result
        handle = session.generate_reply(user_input=message)
        await handle.wait_for_playout()

    async def _wordle_turn_speech(self, user) -> str | None:
        """Deterministic Wordle speech: the reply after a Wordle tool, or a bare guess while a game is open.

        A whole-utterance guess ("crane", "my word is crane", "uh, C R A N E") is recorded straight away
        (no model call can skip it); every Wordle reply is the server's own line, never model prose.
        """
        turn = self.current_turn or ""
        spoken = self.wordle_spoken.pop(turn, None)
        if spoken:
            return " ".join(spoken)
        if not self.wordle_active():
            return None
        text = user.text_content or ""
        if is_close_request(text):
            return await self._wordle_direct("wordle-close")
        word = extract_guess(text)
        if word is None:
            letters = spelling_miscount(text)
            if letters is None:
                return None
            return f"I heard {len(letters)} letters: {', '.join(letters)}. Please spell five letters."
        # Cleanly spelled letters count straight away; a spoken word, or letters with a negation or a question
        # opening, are read back and count only after a yes.
        return await self._wordle_direct("wordle-guess", word=word, confirm=not counts_at_once(text))

    def _offered_tools(self, tools):
        """The tools this turn's request lists: web_search and start_lesson only when the API turned them on, then the
        Wordle filter."""
        if not self.web_search_enabled:
            tools = [tool for tool in tools if getattr(getattr(tool, "info", None), "name", "") != "web_search"]
        return self._wordle_tools(self._lesson_tools(tools))

    def _wordle_tools(self, tools):
        """Offer Wordle tools only while the popup is open, and then only the ones that fit.

        With the popup closed no Wordle tool is sent at all: opening the game belongs to the exact "play
        Wordle" grammar and the Jev UI classifier. While it is open play_wordle is withdrawn. The offered
        list depends only on the popup state rather than the utterance, so the provider's cached prefix
        survives between transitions. The shared guard still refuses a guess that was not said. A tool
        already called this turn stays listed so the continuation request remains valid.
        """
        if self.current_turn in self.wordle_calls:
            return tools
        if self.wordle_active():
            # Wordle mode: the game tools only (memory and weather wait until the popup closes).
            keep = WORDLE_GAME_TOOLS - {"play_wordle"}
            return [tool for tool in tools if getattr(getattr(tool, "info", None), "name", "") in keep]
        return [tool for tool in tools if getattr(getattr(tool, "info", None), "name", "") not in WORDLE_GAME_TOOLS]

    def _forced_memory_choice(self, message_id: str, available: set[str]) -> dict | None:
        """Force the memory tool Jev named for the FIRST inference of a turn only.

        The continuation inference after the tool result is never forced, so a
        forced call cannot loop. Anything missing or below threshold is not forced.
        """
        if message_id in self.memory_forced or self.current_turn == self.decision_turn:
            return None
        choice = forced_tool_choice(self.memory_ops.get(message_id), available)
        if choice is None:
            return None
        self.memory_forced.add(message_id)
        return choice

    def _schedule_prompt_confirmation(self, key: tuple[Any, Any], handle) -> None:
        async def mark_after_playout():
            try:
                await handle.wait_for_playout()
            except Exception:
                return
            if handle.interrupted or handle.exception() is not None:
                return
            if self._proposal_key(self.memory_proposal) != key:
                return
            self.memory_prompted_key = key

        task = asyncio.create_task(mark_after_playout())
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)

    def _mark_posted(self) -> None:
        task = asyncio.current_task()
        if task is not None and task not in self.posted_openings:
            self.posted_openings.add(task)
            task.add_done_callback(self.posted_openings.discard)

    def _retired_while_settling(self, message, live) -> bool:
        """An early turn retired while its compile waited: it creates no turn, so no fragment can close late or leak."""
        if live is None or live():
            return False
        if self.speculation is not None and self.speculation.message_id == message.id:
            self._drop_speculation()
        return True

    def _closes_unposted(self, closer: asyncio.Task) -> bool:
        opening = self.retiring_opening.get(closer)
        return opening is not None and not opening.done() and opening not in self.posted_openings

    async def _settle_retired(self) -> None:
        """Wait, at most ``RETIRE_SETTLE_SECONDS``, for retired early turns to be marked superseded."""
        # A closer whose compile has not posted its turn/start needs no wait: that compile is retired, so it returns
        # before posting and no turn exists. Waiting would only stall, and two retired compiles waiting for each
        # other's closers (or one for its own) would each wait out the timeout.
        waits = [task for task in self.retiring if not self._closes_unposted(task)]
        if not waits:
            return
        _, still_running = await asyncio.wait(waits, timeout=RETIRE_SETTLE_SECONDS)
        if still_running:
            logging.warning("Starting a turn before a retired early turn was closed")

    async def _finalize_turn(self, turn_id, text, status, *, superseded: bool = False) -> bool:
        body = {"turn_id": turn_id, "text": text, "status": status, **({"superseded": True} if superseded else {})}
        for attempt in range(3):
            try:
                response = await self.backend.post("/internal/agent/turn/finalize", json=body)
                response.raise_for_status()
                return True
            except httpx.HTTPError:
                if attempt == 2:
                    logging.error("Turn persistence failed after three attempts")
                    return False
                await asyncio.sleep(0.25 * (attempt + 1))
        return False

    async def _publish_memory_change(self, change: object) -> None:
        command = memory_change_command(change)
        if command is not None:
            await self._publish_command(command)

    async def _settle_memory_saves(self) -> None:
        """Wait, at most ``MEMORY_SETTLE_SECONDS``, for background saves in flight.

        Their outcome is shown or reported by the save itself. ``asyncio.wait`` neither cancels a save on timeout nor
        when this waiter is cancelled, so a save always runs to its own end.
        """
        if not self.memory_saves:
            return
        _, still_running = await asyncio.wait(list(self.memory_saves), timeout=MEMORY_SETTLE_SECONDS)
        if still_running:
            logging.warning("Continuing before a background memory save finished")

    def _start_memory_save(self, token: str) -> None:
        task = asyncio.create_task(self._finish_memory_save(token))
        self.memory_saves.add(task)
        self.pending.add(task)
        task.add_done_callback(self.memory_saves.discard)
        task.add_done_callback(self.pending.discard)

    async def _finish_memory_save(self, token: str) -> None:
        """Commit a save the propose tool answered ``saving`` for; show it with Undo, or tell the app it failed.

        The server runs its checks again before writing, so it may still refuse. A transport failure or a 5xx is
        retried once: the commit is idempotent per proposal. Nothing here is spoken; the turn already said it is saving.
        """
        body = None
        for attempt in range(2):
            try:
                response = await self.backend.post(
                    "/internal/agent/memory/save", json={"token": token}, timeout=MEMORY_SAVE_TIMEOUT_SECONDS
                )
                response.raise_for_status()
                body = response.json()
                break
            except httpx.HTTPStatusError as exc:
                if attempt == 0 and exc.response.status_code >= 500:
                    continue
                break
            except httpx.TransportError:
                if attempt == 0:
                    continue
                break
            except (httpx.HTTPError, ValueError):
                break
        if isinstance(body, dict) and body.get("status") == "saved":
            if memory_change_command(body.get("change")) is not None:
                await self._publish_memory_change(body.get("change"))
            return
        if isinstance(body, dict) and body.get("error") == "MEMORY_ALREADY_SAVED":
            return
        logging.warning("Background memory save did not complete")
        if self.notify is not None:
            await self.notify("MEMORY_SAVE_FAILED")

    async def _observe_memory(self, turn_id: str) -> None:
        """After the reply: the server's background memory observer, then its change for the app.

        Never on the reply path, and every failure is quiet: the turn is already persisted and spoken.
        """
        try:
            response = await self.backend.post(
                "/internal/agent/memory/observe", json={"turn_id": turn_id}, timeout=OBSERVE_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            logging.warning("Memory observer request failed")
            return
        if isinstance(body, dict):
            await self._publish_memory_change(body.get("change"))

    async def _send_turn_metrics(self, turn_id, user, handle) -> None:
        stages = self.turn_stages.pop(turn_id, {})
        self.turn_anchor.pop(turn_id, None)
        try:
            payload = build_payload(
                turn_id,
                user_metrics=getattr(user, "metrics", None),
                assistant_metrics=assistant_metrics(getattr(handle, "chat_items", ())),
                stages=stages,
                usage_calls=self.turn_usage.pop(turn_id, ()),
            )
            response = await self.backend.post("/internal/agent/turn/metrics", json=payload, timeout=2.0)
            response.raise_for_status()
        except Exception:
            logging.warning("Turn metrics submission failed")

    def _schedule_persistence(self, user, handle):
        if handle is None or handle.id in self.speeches:
            # One finalize per spoken handle, even across repeated inference.
            return
        turn_id = self.prepared[user.id]["turn_id"]
        if turn_id in self.retired_turns:
            return
        self.speeches.add(handle.id)
        self.persisting.add(turn_id)

        async def persist_playout():
            text, status = await _playout_result(handle)
            text = _without_leading_filler(text, self.reassurance_fillers.pop(turn_id, None))
            finalized = await self._finalize_turn(turn_id, text, status)
            compiled = self.compiled_requests.pop(turn_id, None)
            stored_state = self.compiled_app_states.pop(turn_id, None)
            # Popped for every persisted turn, finalized or not, so the map never outlives its turns.
            current = self._compiled_after_last_change(turn_id)
            # A speculative call this turn used is finished with; its placeholder id is not seen again.
            for placeholder in [key for key, owner in self.speculation_alias.items() if owner == turn_id]:
                del self.speculation_alias[placeholder]
            if turn_id in self.data_tool_turns:
                self.data_tool_turns.discard(turn_id)
                self.data_tool_cooldown = 2
            predictable = current and self.data_tool_cooldown == 0
            self.data_tool_cooldown = max(0, self.data_tool_cooldown - 1)
            if finalized:
                self.predicted_request = (
                    predict_next(
                        compiled,
                        text,
                        completed=status == "completed",
                        interrupted=status == "interrupted",
                        # Rendered now, from this turn's server part and the newest client report: any client
                        # change after this point calls note_context_changed, which drops the prediction.
                        app_state=stored_app_state(stored_state, self.client_app_state()) if stored_state else None,
                    )
                    if predictable
                    else None
                )
                self.predicted_base = compiled if self.predicted_request is not None else None
            await self._send_turn_metrics(turn_id, user, handle)
            # An interrupted reply is observed too: when the prompt left facts in passing to the observer (PERSONA_ENABLED)
            # no save tool ran, so this is what keeps them, with the usual Remembered note and Undo. The API accepts it
            # only for such a turn. A failed reply (including a retired early turn) is never observed.
            if finalized and status in ("completed", "interrupted"):
                # The observer must see this turn's own background save, not propose the same fact beside it.
                await self._settle_memory_saves()
                await self._observe_memory(turn_id)

        task = asyncio.create_task(persist_playout())
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)

    def _require_deepseek_bounds(self, request: ModelRequest) -> None:
        serialized = json.dumps(
            {
                key: value
                for key, value in request.model_dump(mode="json").items()
                if key in {"messages", "tool_history", "tools"}
            },
            ensure_ascii=False,
        ).encode()
        _record_value(self, request.turn_id, "request_bytes", len(serialized), first_only=True)
        if not deepseek_request_within_bounds(serialized):
            raise ValueError("DEEPSEEK_REQUEST_EXCEEDS_DEVELOPMENT_BOUNDS")

    async def _stream_attempt(self, provider, request, tools, tool_choice):
        """Stream one attempt; buffer usage so a failed attempt cannot leak it."""
        adapter = DeepSeekAdapter(provider)
        buffered_usage = None
        emitted = False
        overall_deadline = asyncio.get_running_loop().time() + GENERATION_ATTEMPT_SECONDS
        deadline: asyncio.Timeout | None = None
        try:
            async with asyncio.timeout(min(FIRST_EVENT_SECONDS, GENERATION_ATTEMPT_SECONDS)) as deadline:

                def answering() -> None:
                    # A provider that started answering earns the whole-attempt deadline.
                    deadline.reschedule(overall_deadline)

                adapter.on_first_chunk = answering
                # Close the provider stream in this task, the one that set its context (#236).
                stream = adapter.stream(request, tools, tool_choice)
                async with aclosing(stream):
                    async for event in stream:
                        if event.kind in {"text", "tool"}:
                            emitted = True
                            answering()  # adapters that do not report their first chunk
                        if event.kind == "usage":
                            buffered_usage = event
                            continue
                        if event.kind == "completed" and buffered_usage is not None:
                            self._record_usage(request.turn_id, buffered_usage, adapter.prompt_cache_hit_tokens)
                            yield buffered_usage
                        yield event
            _record_value(
                self,
                request.turn_id,
                "prompt_cache_hit_tokens",
                adapter.prompt_cache_hit_tokens,
                first_only=True,
                second_name="prompt_cache_hit_tokens_2",
            )
            _record_value(
                self,
                request.turn_id,
                "prompt_cache_miss_tokens",
                adapter.prompt_cache_miss_tokens,
                first_only=True,
                second_name="prompt_cache_miss_tokens_2",
            )
        except TimeoutError as exc:
            raise GenerationFailure(
                GenerationEvent(
                    "error",
                    turn_id=request.turn_id,
                    attempt_id=request.attempt_id,
                    partial=emitted,
                    error_code="timeout",
                )
            ) from exc
        except GenerationCancelled as exc:
            # Python 3.12's asyncio.timeout converts only a bare CancelledError into TimeoutError; the adapter
            # re-raises our deadline's cancellation as this subclass, which would otherwise end the turn
            # silently instead of falling back.
            if deadline is None or not deadline.expired():
                raise
            raise GenerationFailure(
                GenerationEvent(
                    "error",
                    turn_id=request.turn_id,
                    attempt_id=request.attempt_id,
                    partial=emitted,
                    error_code="timeout",
                )
            ) from exc
        finally:
            # Also on failure: a timed-out attempt is where these numbers explain the most.
            _record_value(
                self,
                request.turn_id,
                "provider_connect_ms",
                getattr(adapter, "provider_connect_ms", None),
                first_only=True,
            )
            _record_value(
                self,
                request.turn_id,
                "provider_headers_ms",
                getattr(adapter, "provider_headers_ms", None),
                first_only=True,
            )
            lag = getattr(self, "loop_lag", None)
            _record_value(self, request.turn_id, "loop_lag_ms", lag.worst_ms() if lag else None, first_only=True)
            # Computed after the attempt, not before it: the prediction must not delay the request.
            try:
                prompt = canonical_prompt(request, request.tools)
            except Exception:  # a metric must never replace the attempt's own outcome
                logging.debug("prefix prediction skipped", exc_info=True)
            else:
                _record_value(
                    self,
                    request.turn_id,
                    "predicted_prefix_hit_pct",
                    predicted_prefix_hit_pct(getattr(self, "previous_prompt", None), prompt),
                    first_only=True,
                )
                self.previous_prompt = prompt

    async def _stream_reply(self, request, tools, tool_choice):
        """Stream the one configured model. Its spend is counted by the API from the turn's reported usage.

        There is no second provider: a failed attempt raises ``GenerationFailure`` and the reply path speaks the
        honest failure line (``GENERATION_FAILED_LINE``).
        """
        self._require_deepseek_bounds(request)
        # Close the attempt in this task, the one that set its context (#236).
        attempt = self._stream_attempt(self.session.llm, request, tools, tool_choice)
        async with aclosing(attempt):
            async for event in attempt:
                chunk = livekit_chunk(event)
                if chunk is not None:
                    yield chunk

    @function_tool()
    async def get_current_weather(self, ctx: RunContext, city: str, country: str | None = None):
        """Get current weather for a city. Always pass the country when known, as an ISO 3166-1 alpha-2 code (city "Riyadh", country "SA"). Ask for the city if missing. If the result has an error, follow its message."""
        if not self.current_turn:
            raise ValueError("TOOL_TURN_REQUIRED")
        turn_id = self.current_turn
        call_id = getattr(ctx.function_call, "call_id", "")
        key = operation_key(turn_id, call_id)
        self._record_offset(turn_id, "t_tool_start_ms", time.perf_counter(), first_only=True)
        try:
            result = await self.backend.post(
                "/internal/agent/tool/weather",
                json={"city": city, "country": country, "turn_id": turn_id, "request_id": key},
            )
            result.raise_for_status()
            body = result.json()
            if isinstance(body, dict) and "error" not in body:
                self.data_tool_turns.add(turn_id)
            return body
        finally:
            self._record_offset(turn_id, "t_tool_end_ms", time.perf_counter(), first_only=True)

    @function_tool()
    async def web_search(self, ctx: RunContext, query: str):
        """Search the web for current events, recent facts or anything you do not know. Pass a short English search query. Never for the weather, the user's memories or Wordle. If the result has an error, say plainly that the search did not work."""
        if not self.current_turn:
            raise ValueError("TOOL_TURN_REQUIRED")
        turn_id = self.current_turn
        call_id = getattr(ctx.function_call, "call_id", "")
        self._record_offset(turn_id, "t_tool_start_ms", time.perf_counter(), first_only=True)
        try:
            result = await self.backend.post(
                "/internal/agent/tool/web_search",
                json={"query": query, "turn_id": turn_id, "request_id": operation_key(turn_id, call_id)},
            )
            result.raise_for_status()
            body = result.json()
            if isinstance(body, dict) and "error" not in body:
                self.data_tool_turns.add(turn_id)
            return body
        finally:
            self._record_offset(turn_id, "t_tool_end_ms", time.perf_counter(), first_only=True)

    def _disarm_memory_proposal(self) -> None:
        self.memory_proposal = None
        self.memory_clarify = False
        self.memory_question_turn = None
        self.memory_prompted_key = None
        self.memory_question_key = None

    async def _memory_tool(self, path: str, ctx: RunContext, **arguments: object) -> dict:
        """POST one memory tool call; a failure is reported as not-done, never raised as success."""
        if not self.current_turn:
            raise ValueError("TOOL_TURN_REQUIRED")
        turn_id = self.current_turn
        # Memory tools read what a background save writes (a second fact, a forget, a recall): let it land first.
        await self._settle_memory_saves()
        call_id = getattr(ctx.function_call, "call_id", "")
        self._record_offset(turn_id, "t_tool_start_ms", time.perf_counter(), first_only=True)
        try:
            try:
                response = await self.backend.post(
                    f"/internal/agent/tool/{path}",
                    json={
                        **arguments,
                        "turn_id": turn_id,
                        "request_id": operation_key(turn_id, call_id),
                    },
                )
                response.raise_for_status()
                body = response.json()
            except (httpx.HTTPError, ValueError):
                return {"error": "MEMORY_TOOL_FAILED", "message": FAILED_NOTE}
            if not isinstance(body, dict) or "error" in body and body.get("status") != "rejected":
                return {"error": "MEMORY_TOOL_FAILED", "message": FAILED_NOTE}
            return body
        finally:
            self._record_offset(turn_id, "t_tool_end_ms", time.perf_counter(), first_only=True)

    @function_tool()
    async def propose_memory(self, ctx: RunContext, fact: str):
        """Propose remembering a lasting fact the user stated about themselves, written in first person (for example "I live in Benghazi"). This only proposes: the user is asked to confirm and nothing is saved until they do."""
        if self.current_turn is not None and self.current_turn == self.decision_turn:
            return DECISION_TURN_NOTE
        extra = {"background_save": True} if self.background_save else {}
        body = await self._memory_tool("memory-propose", ctx, fact=fact, **extra)
        self._take_propose_result(body)
        return str(body.get("message") or FAILED_NOTE)

    async def _command_or_direct(self, user, fact: str | None):
        """The turn's command, after handing a direct fact to the memory tool beside the lookup.

        Runs after adoption, so no side effect acts on a transcript the turn may still replace. A command still wins:
        the tool's answer is then dropped and nothing is committed.
        """
        if self.command_blocked_turn == user.id:
            return None
        if fact is None:
            return await self.command_for(user)
        command, body = await asyncio.gather(self.command_for(user), self._direct_propose(fact))
        if command is None:
            self._take_propose_result(body)
        return command

    def _direct_fact(self, user, turn_id: str) -> str | None:
        """The fact of an exact "remember that X" this turn hands to the memory tool without the model, or ``None``.

        Only with background saves on, only for a recognised kind of fact (a free-form request such as "remember to
        call mom" stays with the model, which judges whether it is a lasting fact), and only when no consent flow,
        decision, spoken outcome, forced line or Wordle owns the turn. The server still decides: the tool call runs
        every check the model's own tool call runs, and anything it does not clear falls back to the model.
        """
        if (
            not self.background_save
            or self.wordle_active()
            or self.memory_proposal is not None
            or self.memory_outcome is not None
            or self.decision_turn == turn_id
            or self.command_blocked_turn == user.id
            or self.current_turn != turn_id
            or (self.forced_speech is not None and self.forced_speech[0] == turn_id)
        ):
            return None
        text = user.text_content or ""
        if isinstance(parse_exact_command(text), SetMemoryMode):
            return None
        capture = parse_capture(text)
        if capture is None or not capture.explicit or capture.negated:
            return None
        if (capture.subject or "").startswith("explicit:") or is_referential(capture.text):
            return None
        return capture.text

    async def _direct_propose(self, fact: str) -> dict:
        stub = SimpleNamespace(function_call=SimpleNamespace(call_id="direct-remember"))
        return await self._memory_tool("memory-propose", stub, fact=fact, background_save=True)  # type: ignore[arg-type]

    def _take_propose_result(self, body: dict) -> None:
        """Apply a memory-propose answer, from the model's tool call or the direct path."""
        proposal = body.get("proposal")
        token, spoken = body.get("token"), body.get("spoken")
        if body.get("status") == "proposed" and isinstance(proposal, dict) and isinstance(proposal.get("token"), str):
            self._disarm_memory_proposal()
            self.memory_proposal = proposal
            self.memory_question_turn = self.current_turn
            self.tool_armed_turn = self.current_turn
            self.forced_speech = None
        elif body.get("status") == "saved" and memory_change_command(body.get("change")) is not None:
            # Saved without a question (auto mode): show it with Undo, off the reply path.
            task = asyncio.create_task(self._publish_memory_change(body.get("change")))
            self.pending.add(task)
            task.add_done_callback(self.pending.discard)
        elif body.get("status") == "saving" and isinstance(token, str) and token and isinstance(spoken, str) and spoken:
            # Cleared for an automatic save: say the fixed line now (no second model call) and commit after the reply.
            # A consent question armed this turn (another fact in the same reply) is spoken instead: it must be heard,
            # while this save still shows in the app with its Undo.
            self.tool_armed_turn = self.current_turn
            if not self._question_due():
                self.forced_speech = (self.current_turn or "", spoken)
            self._start_memory_save(token)
        elif (
            self.background_save
            and body.get("error") == "MEMORY_ALREADY_SAVED"
            and isinstance(spoken, str)
            and spoken
            and not self._question_due()
        ):
            # Nothing to save: the server's fixed line, not a second model call.
            self.forced_speech = (self.current_turn or "", spoken)

    @function_tool()
    async def propose_forget(
        self, ctx: RunContext, topic: str = "", scope: Literal["topic", "this_chat", "everything"] = "topic"
    ):
        """Forget memories. topic = the short noun phrase naming WHAT to forget ("tea", "my trip to Paris"), never the whole sentence and never words like said, told or everything. scope="this_chat" = the user wants to drop what they just said or told you in THIS conversation (clears this chat's temporary memories). scope="everything" = the user asks to erase all memories or everything you know about them. This only previews: the app says how many it found and asks once before hiding anything."""
        if self.current_turn is not None and self.current_turn == self.decision_turn:
            return DECISION_TURN_NOTE
        body = await self._memory_tool("memory-forget", ctx, topic=topic, scope=scope)
        spoken = body.get("spoken")
        if (
            isinstance(spoken, str)
            and spoken
            and "error" not in body
            and body.get("status") in {"hidden", "not_hidden", "proposed"}
        ):
            # A forget request retires any remember proposal; only one may be armed.
            self._disarm_memory_proposal()
            self.tool_armed_turn = self.current_turn
            self.forced_speech = (self.current_turn or "", spoken)
        return str(body.get("message") or FAILED_NOTE)

    @function_tool()
    async def recall(self, ctx: RunContext, query: str):
        """Look up what is saved about the user for a topic (for example "my job"). Read-only."""
        body = await self._memory_tool("memory-recall", ctx, query=query)
        if "error" not in body and self.current_turn:
            self.data_tool_turns.add(self.current_turn)
        return json.dumps(body, ensure_ascii=False)


async def publish_command(room, command: Mapping[str, Any]) -> None:
    """One authoritative result for the shared UI store (effect already committed)."""
    await room.local_participant.publish_data(json.dumps(dict(command)).encode(), reliable=True, topic="sarjy.command")


# The client clears its pending yes/no the moment it handles the user's "yes", which can land (about 0.1 s
# in a live call) before the worker classifies that same turn. For this long after a clear, and only while
# the popup is open, yes/no still belongs to the client. Short enough that a second spoken yes/no (speech
# plus end-of-turn) cannot fall inside it.
PENDING_GRACE_SECONDS = 1.5


class WordleClientState:
    """The open Wordle popup as the client reports it: open or not, finished, and any spoken yes/no it awaits (reset or guess).

    ``finished`` mirrors whether the open popup shows today's game won or lost.
    """

    def __init__(self) -> None:
        self._pending = False
        self._kind: str | None = None
        self._active = False
        self._cleared_at: float | None = None
        self._finished = False

    @property
    def finished(self) -> bool:
        return self._active and self._finished

    @finished.setter
    def finished(self, value: bool) -> None:
        self._finished = value

    @property
    def active(self) -> bool:
        return self._active

    @active.setter
    def active(self, value: bool) -> None:
        self._active = value
        if not value:
            # A closed popup ends every Wordle yes/no at once, grace included.
            self._pending = False
            self._kind = None
            self._cleared_at = None

    @property
    def pending(self) -> bool:
        if self._pending:
            # A spoken-guess confirmation only exists inside the open game; a reset may be asked without it.
            return self._active or self._kind != "guess"
        return (
            self._active
            and self._cleared_at is not None
            and time.monotonic() - self._cleared_at < PENDING_GRACE_SECONDS
        )

    @pending.setter
    def pending(self, value: bool) -> None:
        if self._pending and not value:
            self._cleared_at = time.monotonic()
        self._pending = value
        if not value:
            self._kind = None

    @property
    def pending_guess(self) -> bool:
        """A spoken guess is waiting for the user's yes or no in the open game (for the app-state block)."""
        return self._active and self._pending and self._kind == "guess"

    def pending_kind(self, kind: str | None) -> None:
        """Record which yes/no the client is waiting for (None clears it).

        A guess confirmation only exists inside the open game, so one arriving while the popup is closed is
        stale and is not kept (otherwise reopening the popup would revive it).
        """
        if kind == "guess" and not self._active:
            kind = None
        self.pending = kind is not None
        self._kind = kind


def resolve_say_request(data, participants) -> tuple[str | None, str | None]:
    """Authenticate a sarjy.say RPC and validate its payload."""
    caller = participants.get(data.caller_identity)
    if caller is None or caller.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
        return None, "SARJY_SAY_FORBIDDEN"
    try:
        return parse_say_payload(data.payload), None
    except ValueError:
        return None, "SARJY_SAY_PAYLOAD_INVALID"


async def perform_say(session, data, participants) -> str:
    """Speak a validated reply without adding it to conversation history."""
    text, error = resolve_say_request(data, participants)
    if error is not None or text is None:
        return json.dumps({"ok": False, "code": error})
    try:
        await session.say(text, allow_interruptions=True, add_to_chat_ctx=False)
    except RuntimeError:
        return json.dumps({"ok": False, "code": "SARJY_SAY_UNAVAILABLE"})
    return json.dumps({"ok": True})


def register_voice_controls(
    ctx, session, wordle_state: WordleClientState, ui: ClientUi | None = None, on_change=None, on_guessed=None
) -> None:
    """Expose the client-owned speech RPC, the control flags (Wordle and the ``ui.state`` report) and the board-guess
    notice."""

    @ctx.room.local_participant.register_rpc_method("sarjy.say")
    async def say(data: rtc.RpcInvocationData):
        # Client-owned, non-LLM speech for exact commands. add_to_chat_ctx is
        # false so game replies never become conversation history.
        return await perform_say(session, data, ctx.room.remote_participants)

    @ctx.room.on("data_received")
    def on_data(packet: rtc.DataPacket):
        apply_control(packet, wordle_state, ui, on_change, on_guessed)


def apply_control(
    packet, wordle_state: WordleClientState, ui: ClientUi | None = None, on_change=None, on_guessed=None
) -> None:
    """Accept only human control messages, and only the supported flags and the ``wordle.guessed`` notice.

    ``on_change`` runs when something the app-state block shows changed (the popup, a pending guess, the ``ui.state``
    report), so the worker predicts nothing from a context compiled with the old state.
    """
    before = (wordle_state.active, wordle_state.pending_guess)
    changed = (
        _apply_control(packet, wordle_state, ui, on_guessed)
        or (wordle_state.active, wordle_state.pending_guess) != before
    )
    if changed and on_change is not None:
        on_change()


def _apply_control(packet, wordle_state: WordleClientState, ui: ClientUi | None, on_guessed=None) -> bool:
    """Apply one message; whether a ``ui.state`` report changed."""
    if packet.topic != "sarjy.control" or packet.participant is None:
        return False
    if packet.participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
        return False
    try:
        value = json.loads(packet.data)
    except (TypeError, ValueError):
        return False
    if not isinstance(value, dict):
        return False
    if value.get("type") == "ui.state":
        return ui is not None and ui.update(value)
    if value.get("type") == "wordle.pending":
        # A spoken yes/no is awaited for a pending reset or guess; null (or anything else) clears it.
        kind = value.get("value")
        wordle_state.pending_kind(kind if kind in {"reset", "guess"} else None)
    elif value.get("type") == "wordle.active":
        wordle_state.active = value.get("value") is True
    elif value.get("type") == "wordle.finished":
        wordle_state.finished = value.get("value") is True
    elif value.get("type") == "wordle.guessed" and on_guessed is not None:
        # A guess was recorded on the board; the worker reads the stored game itself and words the reply.
        on_guessed(value.get("via"))
    return False


INTRO_WAIT_SECONDS = 15


def _record_call_stage(stages: dict[str, int | None] | None, name: str, call_started: float | None) -> None:
    if stages is None or call_started is None:
        return
    stages[name] = elapsed_ms(call_started, time.perf_counter())


def _log_call_start_stages(stages: dict[str, int | None] | None) -> None:
    if stages is None:
        return
    logging.info("call_start_stages %s", json.dumps(stages, sort_keys=True), extra=stages)


async def play_greeting(
    session,
    backend,
    intro: Mapping[str, Any] | None,
    wait_for_user,
    *,
    stages: dict[str, int | None] | None = None,
    call_started: float | None = None,
) -> str:
    """Speak the deterministic greeting once the user is in the room; no model turn is started.

    Rule: the full introduction is marked seen on the API only when it played to the end. If
    the user interrupts it, or speech fails (budget, TTS), it is not marked and plays again
    next call. The one-line greeting is never marked. Spoken text goes through the agent's
    tts_node, so characters are reserved in the shared speech budget like any other reply, and
    LiveKit transcription shows it in captions. Returns what happened, for tests and logs.
    """
    if not intro or not isinstance(intro.get("text"), str) or not intro["text"]:
        _log_call_start_stages(stages)
        return "skipped"
    try:
        await asyncio.wait_for(wait_for_user(), timeout=INTRO_WAIT_SECONDS)
        _record_call_stage(stages, "participant_joined", call_started)
        handle = session.say(intro["text"], allow_interruptions=True, add_to_chat_ctx=False)
        _record_call_stage(stages, "greeting_say_called", call_started)
        await handle.wait_for_playout()
        _record_call_stage(stages, "greeting_done", call_started)
    except (TimeoutError, RuntimeError, ValueError, httpx.HTTPError):
        return "not_played"
    finally:
        _log_call_start_stages(stages)
    if handle.interrupted or handle.exception():
        return "interrupted"
    if intro.get("kind") == "full":
        try:
            (await backend.post("/internal/agent/intro-played")).raise_for_status()
        except httpx.HTTPError:
            return "mark_failed"
    return "played"


def backend_client(base_url: str, headers: dict[str, str]) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url,
        headers=headers,
        timeout=httpx.Timeout(15, connect=5),
        transport=TracedTransport(httpx.AsyncHTTPTransport(retries=0, limits=KEEPALIVE_LIMITS)),
    )


async def bootstrap_with_connection(ctx, backend, stages, call_started):
    """Send the API bootstrap and connect the room together: neither waits on the other."""

    async def bootstrap_call():
        response = await backend.post("/internal/agent/bootstrap")
        response.raise_for_status()
        _record_call_stage(stages, "bootstrap_done", call_started)
        return response

    bootstrap_task = asyncio.create_task(bootstrap_call())
    try:
        await ctx.connect()
        return await bootstrap_task
    except BaseException:
        bootstrap_task.cancel()
        await asyncio.gather(bootstrap_task, return_exceptions=True)
        ctx.shutdown()
        raise


# A local test worker registers under its own name (LIVEKIT_AGENT_NAME) so hosted calls never reach it.
@server.rtc_session(agent_name=os.environ.get("LIVEKIT_AGENT_NAME", "sarjy"))
async def entrypoint(ctx: JobContext):
    global FIRST_EVENT_SECONDS
    job_accepted_epoch_ms = int(time.time() * 1000)
    call_started = time.perf_counter()
    stages: dict[str, int | None] = {"job_accepted_epoch_ms": job_accepted_epoch_ms}
    values = read_worker_environment()
    FIRST_EVENT_SECONDS = first_event_seconds(values)
    require_values(values, "API_INTERNAL_URL", "AGENT_SERVICE_SECRET")
    session_id = json.loads(ctx.job.metadata)["session_id"]
    headers = {
        "x-agent-secret": values["AGENT_SERVICE_SECRET"],
        "x-session-id": session_id,
        "x-room-name": ctx.job.room.name,
    }
    wordle_state = WordleClientState()
    ui = ClientUi()
    async with backend_client(values["API_INTERNAL_URL"], headers) as backend:
        response = await bootstrap_with_connection(ctx, backend, stages, call_started)
        bootstrap = response.json()
        config = bootstrap["pipeline"]

        async def notify(code):
            await ctx.room.local_participant.publish_data(
                json.dumps({"code": code}).encode(), reliable=True, topic="sarjy.error"
            )

        providers = build_providers(config, provider_credentials(values))
        warmup = ConnectionWarmup(backend, providers.get("llm"))
        # Warm before the first turn rather than racing it; shutdown cancels it with the rest.
        ctx.add_shutdown_callback(warmup.aclose)
        warmup.start()
        agent = SarjyAgent(
            backend,
            config,
            instructions=bootstrap["instructions"],
            notify=notify,
            publish=partial(publish_command, ctx.room),
            publish_wordle=partial(publish_wordle, ctx.room),
            wordle_active=lambda: wordle_state.active,
            wordle_finished=lambda: wordle_state.finished,
            is_command=lambda text: is_wordle_command(
                text, answer_pending=wordle_state.pending, wordle_active=wordle_state.active
            ),
            reassurance_seconds=reassurance_seconds(values),
            global_limits=global_limits_enabled(values),
            preemptive=preemptive_generation(values),
            background_save=background_memory_save(values),
            early_memory_tool=early_memory_tool(values),
            speculative_start=speculative_start(values),
            client_state=lambda: {**ui.values, "wordle_guess_pending": wordle_state.pending_guess},
            web_search=bootstrap.get("web_search") is True,
            lessons=bootstrap.get("lessons") is True,
            wordle_rounds=bootstrap.get("wordle_rounds") is True,
        )
        agent.loop_lag.start()
        # Pay for the greeting's speech now, so its first words do not wait for a reserve round trip.
        agent.speech_budget.prefill()
        session = AgentSession(
            **providers,
            **endpointing_kwargs(values),
            vad=ctx.proc.userdata.get("vad") or silero.VAD.load(**vad_load_options(values)),
            conn_options=SessionConnectOptions(
                llm_conn_options=APIConnectOptions(max_retry=0), tts_conn_options=APIConnectOptions(max_retry=0)
            ),
        )

        session.on("user_input_transcribed", agent.note_transcript)
        session.on("user_state_changed", warmup.user_state_changed)

        @ctx.room.local_participant.register_rpc_method("sarjy.interrupt")
        async def interrupt(data: rtc.RpcInvocationData):
            await session.interrupt()
            return "ok"

        register_voice_controls(
            ctx, session, wordle_state, ui, on_change=agent.note_context_changed, on_guessed=agent.wordle_guessed
        )
        ctx.room.on("data_received", agent.apply_context_notice)

        gone = asyncio.Event()

        @ctx.room.on("disconnected")
        def on_room_disconnected(*_):
            gone.set()

        empty_since: float | None = None

        async def watchdog():
            nonlocal empty_since
            while True:
                humans = [
                    p
                    for p in ctx.room.remote_participants.values()
                    if p.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                ]
                now = asyncio.get_running_loop().time()
                if humans:
                    empty_since = None
                elif empty_since is None:
                    empty_since = now
                elif now - empty_since >= 60:
                    gone.set()
                    return
                await asyncio.sleep(2)

        await session.start(
            agent, room=ctx.room, record=False, room_options=room_io.RoomOptions(close_on_disconnect=False)
        )
        _record_call_stage(stages, "session_started", call_started)
        greeting = asyncio.create_task(
            play_greeting(
                session,
                backend,
                bootstrap.get("intro"),
                lambda: ctx.wait_for_participant(),
                stages=stages,
                call_started=call_started,
            )
        )
        agent.pending.add(greeting)
        greeting.add_done_callback(agent.pending.discard)
        expiry = datetime.fromisoformat(bootstrap["expires_at"])
        remaining = max(0, (expiry - datetime.now(UTC)).total_seconds())
        try:
            monitor = asyncio.create_task(watchdog())
            try:
                await asyncio.wait_for(gone.wait(), timeout=remaining)
            except TimeoutError:
                pass
            finally:
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
        finally:
            try:
                await session.aclose()
            finally:
                greeting.cancel()
                agent.loop_lag.stop()
                await agent.stop_speech_refills()
                await warmup.aclose()
            if agent.pending:
                await asyncio.gather(*agent.pending, return_exceptions=True)
            ctx.shutdown()


if __name__ == "__main__":
    load_dotenv()
    cli.run_app(server)
