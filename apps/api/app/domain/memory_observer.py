"""Pure background memory-observer questions, response validation and decision.

The observer asks the Jev model four small choice questions about a finalized
user turn.  This module only validates the payload and turns the answers into a
:class:`Decision`; it performs no provider I/O and writes nothing.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from app.domain.memory_policy import Decision, Sensitivity, combine, decide
from app.domain.routing import JEV_MODEL
from app.domain.ui_routing import _parse_answer

_ANY_LANGUAGE = " The criteria apply in any language; the instruction may be in Arabic or English."

FACT_QUESTION: Final[dict[str, Any]] = {
    "type": "choice",
    "instructions": (
        "Does the current instruction state a lasting personal fact about the speaker or someone in their life that "
        "would still be true later and useful to remember? Judge only the instruction itself." + _ANY_LANGUAGE
    ),
    "criteria": {
        "yes": (
            "A stable fact about the speaker: their name, where they live or work, a preference, a relationship, "
            "an allergy, a possession or a plan that remains relevant. A stable fact about someone in the "
            "speaker's life, such as a family member, partner, friend or colleague, also counts: where they live, "
            "their health, their job or their birthday. A polite request to remember such a fact also counts."
        ),
        "no": (
            "No lasting personal fact: a task or reminder, a question, a quotation, a hypothetical or conditional, "
            "chit-chat, small talk, a mood or passing remark, a one-off event such as a visit or a call, the "
            "weather, an instruction to the assistant, or news about public figures or strangers."
        ),
    },
}

TIER_QUESTION: Final[dict[str, Any]] = {
    "type": "choice",
    "instructions": (
        "Which sensitivity tier best fits the personal fact stated in the current instruction? "
        "Choose the most cautious tier that applies." + _ANY_LANGUAGE
    ),
    "criteria": {
        "normal": (
            "An ordinary fact about the speaker with no health, money or credential content: name, location, "
            "work, language, hobbies, food or other harmless preferences."
        ),
        "third_party": (
            "A fact about another person, such as a family member, friend, colleague or neighbour, including "
            "their name, health, money or relationships."
        ),
        "health": (
            "A fact about the speaker's physical or mental health: diagnosis, medication, therapy, allergy, "
            "pregnancy, surgery, disability or symptoms."
        ),
        "finance": (
            "A fact about the speaker's money: salary, income, debt, loan, mortgage, bank or card details, "
            "taxes, investments, savings or bankruptcy."
        ),
        "credential": (
            "A secret or credential: password, passcode, PIN, API key, private or SSH key, seed or recovery "
            "phrase, one-time code, Social Security or national ID number, passport number or safe combination."
        ),
    },
}

NEGATION_QUESTION: Final[dict[str, Any]] = {
    "type": "choice",
    "instructions": (
        "Does the current instruction retract, correct or end something that was true before, or negate a fact "
        "about the speaker?" + _ANY_LANGUAGE
    ),
    "criteria": {
        "yes": (
            "Retracts or corrects an earlier fact ('I no longer live in X', 'actually my name is Y') or negates a fact about the speaker ('I am not allergic to nuts')."
        ),
        "no": (
            "States a new fact, asks a question, gives a task or makes an ordinary statement without retracting "
            "or negating anything."
        ),
    },
}

OBSERVER_QUESTIONS: Final[dict[str, dict[str, Any]]] = {
    "fact": FACT_QUESTION,
    "tier": TIER_QUESTION,
    "negation": NEGATION_QUESTION,
}

MAX_OBSERVER_CHARS: Final = 2000
_YES_NO: Final[dict[str, bool]] = {"yes": True, "no": False}
_TIERS: Final[dict[str, Sensitivity]] = {sensitivity.value: sensitivity for sensitivity in Sensitivity}


@dataclass(frozen=True)
class ObserverAnswers:
    """Validated answers to the observer questions; immutable."""

    has_fact: bool
    tier: Sensitivity
    negated: bool
    confidence: float

    def __post_init__(self) -> None:
        if isinstance(self.confidence, bool) or not math.isfinite(self.confidence) or not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be a finite number between 0 and 1")


def build_observer_request(instruction: str) -> dict[str, Any]:
    """The Jev request body for one observer call; a fresh copy every time."""
    if len(instruction) > MAX_OBSERVER_CHARS:
        raise ValueError("instruction too long for the observer")
    questions = json.loads(json.dumps(OBSERVER_QUESTIONS))
    return {
        "model": JEV_MODEL,
        "state": {"current_instruction": instruction, "recent_context": [], "context_truncated": False},
        "questions": questions,
    }


def parse_observer_response(body: object) -> ObserverAnswers | None:
    """Validate a Jev payload; any deviation returns ``None``."""
    if not isinstance(body, Mapping) or body.get("model") != JEV_MODEL:
        return None
    answers = body.get("answers")
    if not isinstance(answers, Mapping):
        return None
    fact = _parse_choice(answers.get("fact"), _YES_NO)
    tier = _parse_choice(answers.get("tier"), _TIERS)
    negation = _parse_choice(answers.get("negation"), _YES_NO)
    if fact is None or tier is None or negation is None:
        return None
    confidence = min(fact[1], tier[1], negation[1])
    return ObserverAnswers(
        has_fact=_YES_NO[fact[0]],
        tier=_TIERS[tier[0]],
        negated=_YES_NO[negation[0]],
        confidence=confidence,
    )


def _parse_choice(raw: object, options: Mapping[str, object]) -> tuple[str, float] | None:
    """One Jev answer, read exactly as the UI path reads it (type, choice, probabilities or confidence)."""
    parsed = _parse_answer(raw, tuple(options))
    return None if parsed is None else (parsed.choice, parsed.probability)


def observer_plan(mode: str, floor: Sensitivity, answers: ObserverAnswers | None, *, explicit: bool) -> Decision:
    """What the background observer should do with a finalized user turn.

    The keyword floor can only be raised by the model's tier.  Nothing can lower
    a credential (always SKIP).  Automatic mode never asks (owner, 2 Dec): a real,
    non-credential fact is saved whatever Jev's confidence, and the app shows it
    with Undo.  A retraction is skipped, not asked about: removing a stored fact
    silently is not the observer's call (the forget tool does that on request),
    and the chat's temporary memory still holds what was said.
    """
    if mode != "auto":
        return Decision.SKIP
    if floor is Sensitivity.CREDENTIAL or (answers is not None and answers.tier is Sensitivity.CREDENTIAL):
        return Decision.SKIP
    if answers is None or not answers.has_fact:
        return Decision.SKIP
    if answers.negated:
        return Decision.SKIP
    return decide("auto", combine(floor, answers.tier), explicit=explicit, negated=False)
