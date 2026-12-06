"""One authoritative orchestration entry for a finalized user utterance.

The worker and the transcript adapter both call
:func:`handle_finalized_utterance`.  Interpretation is deterministic here (or
unsupported).  The existing authorized dispatcher/settings writer owns every
effect and its durable idempotency key.  No provider or generation call is made.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select

from app.domain.commands import (
    RENAME_CHAT_ACTION,
    TEMPORARY_MEMORY_OFF_COPY,
    TONE_REFUSED_DETAIL,
    CommandKind,
    CommandResult,
    ToneRefusal,
    command_result,
    failed_result,
    memory_forget_everything_requested,
    memory_restore_requested,
    memory_undo_requested,
    parse_chat_rename,
    parse_exact_command,
    parse_exclusion_confirmation,
    parse_tone_command,
    parse_voice_gender,
    parse_voice_selection,
    tone_refusal_spoken,
    unknown_result,
    unsupported_command,
    unsupported_result,
)
from app.domain.contracts import (
    Action,
    AdjustSpeakingSpeed,
    EndCall,
    MuteMicrophone,
    NewConversation,
    SelectApprovedVoice,
    SetCaptionsVisible,
    SetMemoryMode,
    SetSpeakingSpeed,
    SetTheme,
    SetTone,
    UserSettings,
)
from app.domain.lessons import ENDED_SPOKEN, parse_lesson_stop
from app.domain.ui_routing import (
    WORDLE_GAME_DETAILS,
    WORDLE_GAME_SPOKEN,
    WORDLE_OPEN_DAILY_DETAIL,
    WORDLE_OPEN_DETAIL,
    WORDLE_OPEN_SPOKEN,
    UiActionDecision,
    UiClarificationDecision,
    UiClassification,
    UiConfirmDecision,
    UiMemoryUndoDecision,
    UiToneRefusedDecision,
    UiVoiceGenderDecision,
    UiWordleOpenDecision,
    answer_decision,
    answered_family,
    evaluate_ui_classification,
    evaluate_wordle_game,
    lesson_stop_heard,
    memory_op_is_none,
    memory_tool_wanted,
    memory_undo_heard,
    ui_decision_record,
    ui_text_is_eligible,
)
from app.infrastructure.database import ContextOperation, SettingWriteRequest, Turn
from app.infrastructure.timing import timing_logger
from app.services.actions import dispatch_action, dispatch_setting
from app.services.call_confirmations import (
    CALL_CONTROL_PROPOSAL,
    HeardAnswer,
    answer_question,
    ask_first,
    call_question_key,
    replayed_question,
)
from app.services.command_classification import should_classify_early
from app.services.context_operations import ContextOperationError, MemorySearcher
from app.services.jev_ui import UiClassifier
from app.services.lessons import end_active_lesson
from app.services.memory_visibility import HIDE_OPERATION
from app.services.titles import rename_conversation
from app.services.voice_exclusions import (
    PENDING,
    PROPOSAL_TYPES,
    discard_pending,
    global_retraction_refusal,
    propose_restore,
    resolve_confirmation,
    undo_last_hide,
)
from app.services.voices import VoiceCatalogError

# A dedicated INFO logger: uvicorn leaves app loggers at WARNING, so a plain module logger would print nothing.
ui_decision_logger = timing_logger("sarjy.jev_ui")
# CommandResult.action for a stopped lesson (LESSONS_ENABLED); the web refreshes its lesson view on it.
END_LESSON_ACTION = "EndLesson"


@dataclass(frozen=True)
class _AskFirst:
    """Jev heard a call control: ask before acting."""

    action: Action


@dataclass(frozen=True)
class _MemoryUndo:
    """Jev heard "undo the last memory change": the exact "undo" path."""


class _TurnClassification:
    """The turn's one Jev classification, asked for at most once per call and shared by every step that reads it.

    Only texts the turn sends to Jev anyway (``should_classify_early``) are classified, so reading Jev's answer to an
    open question never adds a Jev request: it awaits the classification ``turn/start`` already started.
    """

    def __init__(
        self,
        classifier: UiClassifier | None,
        text: str,
        request_id: str,
        *,
        wordle_open: bool = False,
        tones: bool = False,
        lesson_active: bool = False,
    ) -> None:
        self._classifier = classifier
        self._text = text
        self._request_id = request_id
        # The game and lesson questions are added only while the Wordle popup is open or a lesson is active, so
        # classifiers without them keep working.
        self._extra: dict[str, bool] = {"wordle_open": True} if wordle_open else {}
        if lesson_active:
            self._extra["lesson_active"] = True
        self._tones = tones
        self._asked = False
        self._result: UiClassification | None = None

    @property
    def available(self) -> bool:
        return self._classifier is not None

    async def get(self) -> UiClassification | None:
        if not self._asked:
            self._asked = True
            if self._classifier is not None and should_classify_early(self._text, tones=self._tones):
                try:
                    self._result = await self._classifier.classify(
                        request_id=self._request_id, instruction=self._text, **self._extra
                    )
                except Exception:
                    self._result = None
        return self._result

    async def heard(self) -> tuple[bool | None, str | None]:
        """Jev's yes/no to an open question and the request family it also heard (see ``answer_decision``)."""
        result = await self.get()
        return answer_decision(result), answered_family(result)

    def peek(self) -> UiClassification | None:
        """The classification if it was already asked for; never starts one."""
        return self._result


def command_request_id(turn_id: str) -> str:
    """Durable idempotency identity for one finalized source turn."""
    digest = hashlib.sha256(turn_id.encode()).hexdigest()[:32]
    return f"command:{digest}"


async def handle_finalized_utterance(
    db,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    expected_revision: int,
    settings_revision: int,
    text: str,
    catalog,
    approved_voice_ids: frozenset[str] | None = None,
    handlers,
    secret: str = "",
    search: MemorySearcher | None = None,
    ui_classifier: UiClassifier | None = None,
    wordle_enabled: bool = False,
    wordle_open: bool = False,
    temporary_memory_producer: bool = False,
    asked_at: str | None = None,
    tones_enabled: bool = False,
    lesson_active: bool = False,
) -> CommandResult | None:
    """Interpret and, when deterministic, execute exactly one action.

    ``None`` means "not a command": the caller keeps the guarded
    conversational path.  A returned result describes a committed effect or an
    explicit unsupported/failed/unknown outcome.  One call never applies more
    than one effect.

    Precedence: the answer to an open call-control question first, then memory consent, then memory wording, then
    the action grammar. Only one question can be open at a time (see ``services/call_confirmations.py``).
    ``asked_at`` is the source turn's stored time: a call question counts its "next turn" from it.
    """
    classification = _TurnClassification(
        ui_classifier,
        text,
        request_id,
        wordle_open=wordle_enabled and wordle_open,
        tones=tones_enabled,
        lesson_active=lesson_active,
    )
    answered = await _answer_pending(
        db,
        owner_id=owner_id,
        conversation_id=conversation_id,
        request_id=request_id,
        expected_revision=expected_revision,
        text=text,
        catalog=catalog,
        handlers=handlers,
        secret=secret,
        classification=classification,
        asked_at=asked_at,
    ) or await _rename_chat(db, owner_id=owner_id, conversation_id=conversation_id, request_id=request_id, text=text)
    if answered is None and lesson_active:
        answered = await _stop_lesson(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            request_id=request_id,
            text=text,
            classification=classification,
        )
    if answered is not None:
        return answered

    resolved = await _resolve_action(
        text, request_id, catalog, approved_voice_ids, classification, wordle_enabled, wordle_open, tones_enabled
    )
    if isinstance(resolved, CommandResult):
        return resolved
    if isinstance(resolved, _AskFirst):
        return await ask_first(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            request_id=request_id,
            action=resolved.action,
            asked_at=asked_at,
        )
    if isinstance(resolved, _MemoryUndo):
        return await _run_memory_command(
            undo_last_hide(db, owner_id=owner_id, conversation_id=conversation_id, request_id=request_id),
            request_id=request_id,
        )
    action, voice_name = resolved
    if action is None:
        return await _unsupported_result(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            request_id=request_id,
            text=text,
            classification=classification.peek(),
        )

    # Theme is presentation-only and belongs to one browser, so there is nothing
    # to persist server-side. The result carries the hint; the client applies it
    # once through the shell's theme session, which owns storage and resolution.
    if isinstance(action, SetTheme):
        return command_result(request_id=request_id, action=action, theme=action.theme)

    # Speed, captions and voice are owner-scoped preferences: exactly one writer,
    # POST /v1/settings/actions, never the conversation-scoped dispatcher. The
    # worker reads the frozen snapshot at the next turn, so a committed speed is
    # heard from the next reply, not mid-sentence.
    setting_request = _plain_setting_request(action, settings_revision)
    if setting_request is not None:
        return await _run_setting(
            db,
            owner_id=owner_id,
            request_id=setting_request,
            settings_revision=settings_revision,
            action=action,
            catalog=catalog,
            approved_voice_ids=approved_voice_ids,
            spoken=None,
        )
    if isinstance(action, SetMemoryMode):
        if action.scope == "chat":
            # The dispatch key is (owner, request_id): the caller's per-turn id is unique across conversations, so two
            # chats at the same revision never collide, and a replay of this turn returns the recorded outcome.
            return await _run_conversation_memory_mode(
                db,
                owner_id=owner_id,
                conversation_id=conversation_id,
                request_id=request_id,
                expected_revision=expected_revision,
                action=action,
                handlers=handlers,
                temporary_memory_producer=temporary_memory_producer,
            )
        return await _run_setting(
            db,
            owner_id=owner_id,
            request_id=f"memory_mode:{settings_revision}:{action.mode}",
            settings_revision=settings_revision,
            action=action,
            catalog=catalog,
            approved_voice_ids=approved_voice_ids,
            spoken=None,
        )
    if isinstance(action, SelectApprovedVoice):
        setting_request = f"voice:{settings_revision}:{action.voice_id or 'default'}"
        return await _run_setting(
            db,
            owner_id=owner_id,
            request_id=setting_request,
            settings_revision=settings_revision,
            action=action,
            catalog=catalog,
            approved_voice_ids=approved_voice_ids,
            spoken=f"Voice set to {voice_name}.",
        )

    return await _run_navigation(
        db,
        owner_id=owner_id,
        conversation_id=conversation_id,
        request_id=request_id,
        expected_revision=expected_revision,
        action=action,
        catalog=catalog,
        handlers=handlers,
    )


async def _answer_pending(
    db,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    expected_revision: int,
    text: str,
    catalog,
    handlers,
    secret: str,
    classification: _TurnClassification | None = None,
    asked_at: str | None = None,
) -> CommandResult | None:
    """Turns another flow owns: the answer to a call question, memory consent, memory wording, a replayed ask.

    Anything else retires every pending question here, before the action grammar and Jev run. An answer the exact
    yes/no words miss ("yeah sure", "nah") is Jev's to decide, from the turn's one classification.
    """
    heard = classification.heard if classification is not None and classification.available else None
    if heard is not None and not await _question_in_play(
        db, owner_id=owner_id, conversation_id=conversation_id, request_id=request_id
    ):
        heard = None  # no question to answer: an ordinary turn reads nothing more than it did before Jev answered
    answered = await answer_question(
        db, owner_id=owner_id, conversation_id=conversation_id, request_id=request_id, text=text, heard=heard
    )
    if isinstance(answered, CommandResult):
        return answered
    if answered is not None:
        # "Yes" to "End the call?": the stored action runs exactly like the exact phrase would.
        return await _run_navigation(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            request_id=request_id,
            expected_revision=expected_revision,
            action=answered,
            catalog=catalog,
            handlers=handlers,
        )
    memory_result = await _handle_memory_confirmation(
        db,
        owner_id=owner_id,
        conversation_id=conversation_id,
        request_id=request_id,
        text=text,
        secret=secret,
        heard=heard,
    )
    if memory_result is not None:
        return memory_result
    memory_result = await _handle_memory_mutation(
        db,
        owner_id=owner_id,
        conversation_id=conversation_id,
        request_id=request_id,
        text=text,
        secret=secret,
        classification=classification,
        asked_at=asked_at,
    )
    if memory_result is not None:
        return memory_result
    return await _retire_questions(db, owner_id=owner_id, conversation_id=conversation_id, request_id=request_id)


async def _retire_questions(db, *, owner_id: str, conversation_id: str, request_id: str) -> CommandResult | None:
    """Retire every pending proposal and call question; on a replay of the turn that asked, repeat its question.

    Consent is one-shot: a pending proposal or call question answers only the very next turn, so a later "yes" to
    some other question can never apply it. A replay of the turn that asked keeps its own question and repeats it
    before Jev runs again: a fresh classification could differ, leaving an armed question the user never heard.
    """
    kept = await discard_pending(
        db,
        owner_id=owner_id,
        conversation_id=conversation_id,
        keep_key=call_question_key(owner_id, conversation_id, request_id),
    )
    return replayed_question(kept)


async def _resolve_action(
    text: str,
    request_id: str,
    catalog,
    approved: frozenset[str] | None,
    classification: _TurnClassification,
    wordle_enabled: bool = False,
    wordle_open: bool = False,
    tones: bool = False,
) -> tuple[Action | None, str | None] | CommandResult | _AskFirst | _MemoryUndo:
    """Exact grammar first (with the tone rows while tones are on), then voice names, then Jev (only on a full miss)."""
    action = parse_exact_command(text)
    if action is not None:
        return action, None
    tone = parse_tone_command(text) if tones else None
    if isinstance(tone, ToneRefusal):
        return unsupported_result(
            request_id=request_id, detail=TONE_REFUSED_DETAIL, spoken=tone_refusal_spoken(tone.word)
        )
    if tone is not None:
        return tone, None
    voice = await _voice_selection(text, request_id, catalog, approved)
    if voice is None and classification.available:
        voice = await _jev_ui_action(classification, text, request_id, catalog, approved, wordle_enabled, wordle_open)
    if voice is None:
        return None, None
    return voice


async def _jev_ui_action(
    classification: _TurnClassification,
    text: str,
    request_id: str,
    catalog,
    approved: frozenset[str] | None,
    wordle_enabled: bool = False,
    wordle_open: bool = False,
) -> tuple[Action, str | None] | CommandResult | _AskFirst | _MemoryUndo | None:
    """Ask Jev only after every deterministic path missed; any failure is a miss.

    With the Wordle popup open the same request also asks what the user wants from the game; a confident game action
    ("I give up", "new game", "how many do I have left") decides the turn before the ordinary command tree.
    """
    if not ui_text_is_eligible(text) or parse_exclusion_confirmation(text) is not None:
        return None
    result = await classification.get()
    if result is None:
        _log_ui_decision({"request_id": request_id, "decision": "unavailable"})
        return None
    game = evaluate_wordle_game(result) if wordle_enabled and wordle_open else None
    if game is not None:
        _log_ui_decision({"request_id": request_id, **ui_decision_record(result, game)})
        # The worker runs the game action for this detail; an older worker speaks the exact phrase instead.
        return unsupported_result(
            request_id=request_id, detail=WORDLE_GAME_DETAILS[game.action], spoken=WORDLE_GAME_SPOKEN[game.action]
        )
    decision = evaluate_ui_classification(result)
    _log_ui_decision({"request_id": request_id, **ui_decision_record(result, decision)})
    if isinstance(decision, UiClarificationDecision):
        return unsupported_result(request_id=request_id, detail="UI_MULTIPLE_COMMANDS", spoken=decision.spoken)
    if isinstance(decision, UiActionDecision):
        return decision.action, None
    if isinstance(decision, UiConfirmDecision):
        return _AskFirst(decision.action)
    if isinstance(decision, UiMemoryUndoDecision):
        return _MemoryUndo()
    if isinstance(decision, UiToneRefusedDecision):
        return unsupported_result(request_id=request_id, detail=TONE_REFUSED_DETAIL, spoken=tone_refusal_spoken())
    if isinstance(decision, UiVoiceGenderDecision):
        return await _gendered_voice(decision.gender, request_id, catalog, approved)
    if isinstance(decision, UiWordleOpenDecision) and wordle_enabled:
        # The worker intercepts WORDLE_OPEN (WORDLE_OPEN_DAILY: today's puzzle by name) and runs the real play; an
        # older worker just speaks the hint.
        detail = WORDLE_OPEN_DAILY_DETAIL if decision.daily else WORDLE_OPEN_DETAIL
        return unsupported_result(request_id=request_id, detail=detail, spoken=WORDLE_OPEN_SPOKEN)
    return None


async def _stop_lesson(
    db, *, owner_id: str, conversation_id: str, request_id: str, text: str, classification: _TurnClassification
) -> CommandResult | None:
    """During a lesson (LESSONS_ENABLED): the exact stop rows, then Jev's lesson answer from the turn's one request.

    A replay after the lesson already ended reports it unchanged with the same words.
    """
    if not parse_lesson_stop(text):
        result = await classification.get()
        if not lesson_stop_heard(result):
            return None
        _log_ui_decision({"request_id": request_id, **ui_decision_record(result, None), "decision": "lesson_stop"})
    ended = await end_active_lesson(db, owner_id=owner_id, conversation_id=conversation_id)
    await db.commit()
    return CommandResult(
        request_id=request_id,
        kind=CommandKind.EXECUTED if ended else CommandKind.UNCHANGED,
        action=END_LESSON_ACTION,
        changed=ended,
        spoken=ENDED_SPOKEN,
    )


def _log_ui_decision(fields: dict[str, str | float]) -> None:
    """One info line per Jev-classified turn: choices and probabilities only, never the user's words."""
    # Observability must never affect the command, whatever a logging handler does.
    with contextlib.suppress(Exception):
        ui_decision_logger.info("jev_ui_decision %s", json.dumps(fields, sort_keys=True, separators=(",", ":")))


# Refusals the memory grammar would speak; Jev's memory_op answer decides whether they apply at all.
_MEMORY_REFUSALS = frozenset({"MEMORY_SEARCH_UNSUPPORTED", "MEMORY_MUTATION_UNSUPPORTED"})


async def _unsupported_result(
    db,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    text: str,
    classification: UiClassification | None = None,
) -> CommandResult | None:
    """A fixed refusal for a known-but-unwired request, run only after Jev's answers.

    The memory refusals are the grammar's guess that a turn is about memory. Jev decides first: a turn Jev hears as a
    memory request ("what do you remember about me") goes to the forced memory tool the worker runs, and a turn Jev is
    sure is not about memory ("remove the onions from that recipe") goes to the model. The refusal stays only when
    Jev is unsure or unavailable.
    """
    unsupported = unsupported_command(text)
    if unsupported is None:
        return None
    detail, spoken = unsupported
    if detail in _MEMORY_REFUSALS and (memory_tool_wanted(classification) or memory_op_is_none(classification)):
        return None
    if detail.startswith("MEMORY_"):
        await discard_pending(db, owner_id=owner_id, conversation_id=conversation_id)
    return unsupported_result(request_id=request_id, detail=detail, spoken=spoken)


async def _handle_memory_confirmation(
    db,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    text: str,
    secret: str,
    heard: HeardAnswer | None = None,
) -> CommandResult | None:
    """The answer to an open memory change ("Hide that memory?"): exact yes/no words first, then Jev's answer.

    Jev is asked only when a change is actually pending. A Jev answer that also names some request ("yes, dark mode")
    is not an answer here. With nothing pending, ``resolve_confirmation`` returns ``None`` and the turn goes on.
    """
    confirmation = parse_exclusion_confirmation(text)
    if confirmation is None and heard is None:
        return None

    async def decide() -> bool | None:
        answer, family = await heard() if heard is not None else (None, None)
        return None if family is not None else answer

    try:
        return await resolve_confirmation(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            confirmed=confirmation,
            request_id=request_id,
            secret=secret,
            decide=decide,
        )
    except ContextOperationError as exc:
        return failed_result(request_id=request_id, detail=exc.code)
    except Exception:
        return unknown_result(request_id=request_id, detail="MEMORY_DECISION_DELIVERY_UNKNOWN")


async def _handle_memory_mutation(
    db,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    text: str,
    secret: str,
    classification: _TurnClassification | None = None,
    asked_at: str | None = None,
) -> CommandResult | None:
    if memory_forget_everything_requested(text):
        return global_retraction_refusal(request_id)
    if memory_restore_requested(text):
        return await _run_memory_command(
            propose_restore(
                db,
                owner_id=owner_id,
                conversation_id=conversation_id,
                request_id=request_id,
                secret=secret,
            ),
            request_id=request_id,
        )
    if memory_undo_requested(text):
        if not await _undo_means_a_memory_change(
            db, owner_id=owner_id, conversation_id=conversation_id, asked_at=asked_at, classification=classification
        ):
            return unsupported_result(
                request_id=request_id, detail=UNDO_NOT_MEMORY_DETAIL, spoken=UNDO_NOT_MEMORY_SPOKEN
            )
        return await _run_memory_command(
            undo_last_hide(db, owner_id=owner_id, conversation_id=conversation_id, request_id=request_id),
            request_id=request_id,
        )
    return None


# How many recent question rows the gate reads: the open question, or the one this turn answered on a retry.
_QUESTION_LOOKBACK = 10


async def _question_in_play(db, *, owner_id: str, conversation_id: str, request_id: str) -> bool:
    """One read: is a call or memory question open here, or did this very turn already answer one (a retry)?

    Only then can Jev's answer matter, so only then do the call and memory paths read their rows and wait for Jev.
    """
    rows = (
        await db.scalars(
            select(ContextOperation)
            .where(
                ContextOperation.owner_id == owner_id,
                ContextOperation.conversation_id == conversation_id,
                ContextOperation.command_type.in_((CALL_CONTROL_PROPOSAL, *PROPOSAL_TYPES)),
            )
            .order_by(ContextOperation.created_at.desc(), ContextOperation.id.desc())
            .limit(_QUESTION_LOOKBACK)
        )
    ).all()
    return any(
        row.outcome == PENDING
        or (row.payload or {}).get("answered_by") == request_id
        or (row.payload or {}).get("confirmation_request_id") == request_id
        for row in rows
    )


UNDO_NOT_MEMORY_DETAIL = "UNDO_NOT_A_MEMORY_CHANGE"
UNDO_NOT_MEMORY_SPOKEN = (
    "I can only undo a memory change by voice. To change a setting back, just say what you want, like dark mode."
)


# How many user turns since the newest hide are read to see whether a later change came after it.
_UNDO_LOOKBACK_TURNS = 5


async def _undo_means_a_memory_change(
    db, *, owner_id: str, conversation_id: str, asked_at: str | None, classification: _TurnClassification | None
) -> bool:
    """Whether a bare "undo that" takes back the newest memory hide.

    Only bare phrases reach here ("undo", "undo that", "bring it back"): they name nothing, and Jev sees only the
    words, so the chat's own record decides first. A change after the hide, either a user turn that was a command
    ("dark mode": a theme lives only in the browser, so only the turn records it) or a stored settings write, is what
    "that" means, whatever Jev heard. Otherwise Jev decides (a memory undo, or some other request), and with no clear
    answer the newest hide is "that".
    """
    newest_hide = await db.scalar(
        select(func.max(ContextOperation.created_at)).where(
            ContextOperation.conversation_id == conversation_id,
            ContextOperation.command_type == HIDE_OPERATION,
            ContextOperation.outcome == "applied",
        )
    )
    later = select(Turn.text).where(Turn.conversation_id == conversation_id, Turn.role == "user")
    if newest_hide is not None:
        later = later.where(Turn.created_at > newest_hide)
    if asked_at is not None:
        later = later.where(Turn.created_at < asked_at)
    texts = (await db.scalars(later.order_by(Turn.created_at.desc()).limit(_UNDO_LOOKBACK_TURNS))).all()
    if any(parse_exact_command(text or "") is not None for text in texts):
        return False
    if newest_hide is not None and await db.scalar(
        select(func.count(SettingWriteRequest.id)).where(
            SettingWriteRequest.owner_id == owner_id, SettingWriteRequest.created_at > newest_hide
        )
    ):
        return False
    result = await classification.get() if classification is not None else None
    if memory_undo_heard(result):
        return True
    return answered_family(result) is None  # Jev heard some other request: not a memory undo


async def _run_memory_command(operation, *, request_id: str) -> CommandResult:
    try:
        return await operation
    except ContextOperationError as exc:
        return failed_result(request_id=request_id, detail=exc.code)
    except Exception:
        return unknown_result(request_id=request_id, detail="MEMORY_COMMAND_DELIVERY_UNKNOWN")


def _plain_setting_request(action: Action, settings_revision: int) -> str | None:
    """The settings write key for speed, captions and tone, which speak the standard outcome; ``None`` for others.

    The tone is owner-scoped like speed and captions; the API reads it into the next turn's prompt and never sends it
    to the worker.
    """
    if isinstance(action, AdjustSpeakingSpeed):
        return f"speed:{settings_revision}:{action.delta:+.1f}"
    if isinstance(action, SetSpeakingSpeed):
        return f"speed:{settings_revision}:{action.speed:.1f}"
    if isinstance(action, SetCaptionsVisible):
        return f"captions:{settings_revision}:{'on' if action.visible else 'off'}"
    if isinstance(action, SetTone):
        return f"tone:{settings_revision}:{action.tone or 'self'}"
    return None


async def _run_setting(
    db,
    *,
    owner_id: str,
    request_id: str,
    settings_revision: int,
    action: Action,
    catalog,
    approved_voice_ids: frozenset[str] | None,
    spoken: str | None,
) -> CommandResult:
    try:
        raw = await dispatch_setting(
            db,
            owner_id=owner_id,
            request_id=request_id,
            expected_revision=settings_revision,
            action=action,
            catalog=catalog,
            approved_voice_ids=approved_voice_ids,
        )
    except (VoiceCatalogError, ContextOperationError) as exc:
        return failed_result(request_id=request_id, detail=exc.code, action=action)
    except HTTPException as exc:
        return _http_failure(request_id=request_id, action=action, exc=exc)
    except Exception:
        return unknown_result(request_id=request_id, detail="SETTING_DELIVERY_UNKNOWN", action=action)
    return _describe(request_id=request_id, action=action, raw=raw, spoken=spoken)


async def _run_conversation_memory_mode(
    db,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    expected_revision: int,
    action: Action,
    handlers,
    temporary_memory_producer: bool = False,
) -> CommandResult:
    try:
        raw = await dispatch_action(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            request_id=request_id,
            expected_revision=expected_revision,
            action=action,
            handlers=handlers,
        )
    except (VoiceCatalogError, ContextOperationError) as exc:
        return failed_result(request_id=request_id, detail=exc.code, action=action)
    except HTTPException as exc:
        return _http_failure(request_id=request_id, action=action, exc=exc)
    except Exception:
        return unknown_result(request_id=request_id, detail="SETTING_DELIVERY_UNKNOWN", action=action)
    spoken = (
        TEMPORARY_MEMORY_OFF_COPY
        if temporary_memory_producer
        and isinstance(action, SetMemoryMode)
        and action.scope == "chat"
        and action.mode == "off"
        else None
    )
    return _describe(request_id=request_id, action=action, raw=raw, spoken=spoken)


async def _run_navigation(
    db,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    expected_revision: int,
    action: Action,
    catalog,
    handlers,
) -> CommandResult:
    try:
        raw = await dispatch_action(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            request_id=request_id,
            expected_revision=expected_revision,
            action=action,
            handlers=handlers,
        )
    except (VoiceCatalogError, ContextOperationError) as exc:
        return failed_result(request_id=request_id, detail=exc.code, action=action)
    except HTTPException as exc:
        return _http_failure(request_id=request_id, action=action, exc=exc)
    except Exception:
        return unknown_result(request_id=request_id, detail="ACTION_DELIVERY_UNKNOWN", action=action)
    return _describe(request_id=request_id, action=action, raw=raw, spoken=None)


def _http_failure(*, request_id: str, action: Action, exc: HTTPException) -> CommandResult:
    detail = _detail_code(exc)
    # A rejected request is a definite no-op. A 5xx or transport failure is not
    # proof either way and must never be reported as success.
    if exc.status_code < 500:
        return failed_result(request_id=request_id, detail=detail, action=action)
    return unknown_result(request_id=request_id, detail=detail, action=action)


RENAME_TITLE_PROMPT = 'What should I call it? Say "rename this chat to" and then the name.'


async def _rename_chat(db, *, owner_id: str, conversation_id: str, request_id: str, text: str) -> CommandResult | None:
    """Rename the chat the user is talking in (#42); ``None`` when the text is not a rename request.

    A rename carries free text, which Jev cannot spell, so only the exact phrase acts (like a voice name). A replay of
    the same turn finds the title already set.
    """
    title = parse_chat_rename(text)
    if title is None:
        return None
    if not title:
        return unsupported_result(request_id=request_id, detail="CHAT_TITLE_REQUIRED", spoken=RENAME_TITLE_PROMPT)
    try:
        _, changed = await rename_conversation(db, owner_id=owner_id, conversation_id=conversation_id, title=title)
    except HTTPException as exc:
        return failed_result(request_id=request_id, detail=_detail_code(exc))
    except Exception:
        return unknown_result(request_id=request_id, detail="RENAME_DELIVERY_UNKNOWN")
    return CommandResult(
        request_id=request_id,
        kind=CommandKind.EXECUTED if changed else CommandKind.UNCHANGED,
        action=RENAME_CHAT_ACTION,
        changed=changed,
        spoken=f"Done. This chat is now called {title}." if changed else f"This chat is already called {title}.",
    )


async def _voice_selection(
    text: str, request_id: str, catalog, approved: frozenset[str] | None
) -> tuple[SelectApprovedVoice, str] | CommandResult | None:
    """Resolve a spoken voice request to an approved id, or an honest refusal.

    ``None`` means the text names no voice. A gender request is checked before a
    name so "a male" is never searched as a voice called "a male".
    """
    gender = parse_voice_gender(text)
    if gender is not None:
        return await _gendered_voice(gender, request_id, catalog, approved)
    name = parse_voice_selection(text)
    if name is None:
        return None
    resolved = await _resolve_voice(catalog, name)
    if resolved is None:
        return unsupported_result(
            request_id=request_id,
            detail="VOICE_NOT_FOUND",
            spoken=f"I couldn't find an approved voice called {name}.",
        )
    if approved is not None and resolved.id not in approved:
        return unsupported_result(
            request_id=request_id,
            detail="VOICE_NOT_APPROVED",
            spoken=f"The voice called {resolved.name} isn't approved.",
        )
    return SelectApprovedVoice(voice_id=resolved.id), resolved.name


async def _gendered_voice(
    gender: str, request_id: str, catalog, approved: frozenset[str] | None
) -> tuple[SelectApprovedVoice, str] | CommandResult:
    found = await _resolve_gendered_voice(catalog, gender, approved)
    if found is None:
        return unsupported_result(
            request_id=request_id,
            detail="VOICE_GENDER_NOT_FOUND",
            spoken=f"I don't have an approved {gender} voice, so nothing was changed.",
        )
    return SelectApprovedVoice(voice_id=found.id), found.name


async def _resolve_gendered_voice(catalog, gender: str, approved: frozenset[str] | None):
    find = getattr(catalog, "find_by_trait", None)
    if find is None or not approved:
        return None
    try:
        voice = await find("gender", gender, approved)
    except VoiceCatalogError:
        return None
    # Defence in depth: the id must be approved and carry the requested label.
    if voice is None or voice.id not in approved or voice.gender != gender:
        return None
    return voice


async def _resolve_voice(catalog, name: str):
    find = getattr(catalog, "find_by_name", None)
    if find is None:
        return None
    try:
        return await find(name)
    except VoiceCatalogError:
        return None


def _describe(*, request_id: str, action: Action, raw: Any, spoken: str | None) -> CommandResult:
    if not isinstance(raw, dict):
        return unknown_result(request_id=request_id, detail="ACTION_RESULT_INVALID", action=action)
    settings = raw.get("settings")
    if settings is not None:
        return command_result(
            request_id=request_id,
            action=action,
            settings=UserSettings.model_validate(settings),
            changed=bool(raw.get("changed", False)),
            spoken=spoken,
        )
    navigation = raw.get("navigation")
    if navigation in {"history", "memory_explorer"}:
        return command_result(request_id=request_id, action=action, navigation=navigation)
    if isinstance(action, (EndCall, MuteMicrophone, NewConversation)):
        return command_result(request_id=request_id, action=action, spoken=spoken)
    confirmed = raw.get("confirmed")
    return command_result(
        request_id=request_id,
        action=action,
        confirmed=confirmed if isinstance(confirmed, bool) else None,
        spoken=spoken,
    )


def _detail_code(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        code = detail.get("code")
        if isinstance(code, str) and code:
            return code[:100]
    return f"HTTP_{exc.status_code}"


__all__ = [
    "CommandKind",
    "command_request_id",
    "handle_finalized_utterance",
]
