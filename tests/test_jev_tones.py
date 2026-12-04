"""Tones through Jev (PERSONA_ENABLED): the tone family and question ride the turn's one Jev request.

Exact rows (app.domain.commands.parse_tone_command) answer the common phrasings at once; Jev decides every other
wording. With tones off the Jev request is exactly what it was before tones existed.
"""

import asyncio
import json

import httpx
import pytest
from app.domain.contracts import SetTone
from app.domain.emotion_wheel import TONES
from app.domain.routing import JEV_MODEL
from app.domain.ui_routing import (
    QUESTION_OPTIONS,
    TONE_OPTIONS,
    UI_QUESTIONS,
    UiActionDecision,
    UiAnswer,
    UiClassification,
    UiToneRefusedDecision,
    build_ui_request,
    evaluate_ui_classification,
    parse_ui_response,
    ui_decision_record,
)
from app.services.command_classification import should_classify_early
from app.services.jev_ui import JevUiClient
from fastapi.testclient import TestClient
from test_tones import tone_app
from test_voice_ui_commands import chat, voice

HIGH = 0.97


def heard(family="tone", tone="serious", *, route="ui_command", p=HIGH, tone_p=HIGH, route_p=None):
    def answer(choice, probability=p):
        return UiAnswer(choice=choice, probability=probability)

    return UiClassification(
        route=answer(route, p if route_p is None else route_p),
        family=answer(family),
        theme=answer("none"),
        captions=answer("none"),
        speed=answer("none"),
        voice=answer("none"),
        memory_op=answer("none"),
        tone=None if tone is None else answer(tone, tone_p),
    )


def payload(*, tones: bool, family="tone", tone="serious"):
    chosen = {
        "route": "ui_command",
        "family": family,
        "theme": "none",
        "captions": "none",
        "speed": "none",
        "voice": "none",
        "memory_op": "none",
        "memory_mode": "none",
        "answer": "other",
    }
    options = dict(QUESTION_OPTIONS)
    if tones:
        options["family"] = (*QUESTION_OPTIONS["family"][:-1], "tone", "none")
        options["tone"] = TONE_OPTIONS
        chosen["tone"] = tone
    answers = {}
    for name, selected in chosen.items():
        rest = [option for option in options[name] if option != selected]
        probabilities = {selected: 0.96, **{option: 0.04 / len(rest) for option in rest}}
        answers[name] = {"type": "choice", "choice": selected, "confidence": 0.9, "probabilities": probabilities}
    return {"model": JEV_MODEL, "answers": answers}


def test_with_tones_off_the_jev_request_is_exactly_as_before():
    body = build_ui_request("be more serious")
    assert body == build_ui_request("be more serious", tones=False)
    assert body["questions"] == UI_QUESTIONS
    assert "tone" not in body["questions"] and "tone" not in body["questions"]["family"]["criteria"]


def test_with_tones_on_the_same_request_offers_the_family_and_asks_the_tone():
    body = build_ui_request("could you cheer up a bit?", tones=True)
    family = body["questions"]["family"]
    assert list(family["criteria"])[-2:] == ["tone", "none"]
    assert "change how the assistant talks" in family["instructions"]
    assert "how the assistant talks" in body["questions"]["route"]["criteria"]["ui_command"]
    assert tuple(body["questions"]["tone"]["criteria"]) == TONE_OPTIONS
    assert set(TONES) < set(TONE_OPTIONS)
    # The shared question table is never changed by building a request.
    assert "tone" not in UI_QUESTIONS["family"]["criteria"] and "tone" not in UI_QUESTIONS


def test_the_tone_answer_is_required_with_tones_on_and_the_tone_family_rejected_with_them_off():
    on = parse_ui_response(payload(tones=True, tone="joyful"), tones=True)
    assert on is not None and on.family.choice == "tone" and on.tone is not None and on.tone.choice == "joyful"
    missing = payload(tones=True)
    del missing["answers"]["tone"]
    assert parse_ui_response(missing, tones=True) is None
    assert parse_ui_response(payload(tones=True), tones=False) is None
    off = parse_ui_response(payload(tones=False, family="none"))
    assert off is not None and off.tone is None


@pytest.mark.parametrize(
    "result,expected",
    [
        (heard(tone="critical"), UiActionDecision(action=SetTone(tone="critical"))),
        (heard(tone="peaceful", route="conversation", route_p=0.6), UiActionDecision(action=SetTone(tone="peaceful"))),
        (heard(tone="default"), UiActionDecision(action=SetTone(tone=None))),
        (heard(tone="unsupported"), UiToneRefusedDecision()),
        (heard(tone="none"), None),
        (heard(tone="joyful", tone_p=0.84), None),
        (heard(tone="joyful", p=0.84, tone_p=HIGH), None),
        (heard(tone="joyful", route="conversation"), None),
        (heard(tone=None), None),
    ],
)
def test_a_tone_needs_a_confident_family_and_tone_and_no_confident_conversation(result, expected):
    assert evaluate_ui_classification(result) == expected


def test_the_logged_decision_carries_the_tone_answer_but_no_text():
    result = heard(tone="excited")
    record = ui_decision_record(result, evaluate_ui_classification(result))
    assert record["family"] == "tone" and record["tone"] == "excited" and record["tone_p"] == HIGH
    assert record["decision"] == "SetTone"
    assert "tone" not in ui_decision_record(heard(family="none", tone=None), None)


def test_a_tone_row_spends_no_early_jev_request_only_while_tones_are_on():
    assert should_classify_early("be more serious") is True
    assert should_classify_early("be more serious", tones=True) is False
    assert should_classify_early("could you cheer up a bit?", tones=True) is True


def test_the_client_asks_the_tone_question_in_the_same_single_request():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=payload(tones=True, tone="excited"))

    async def allow(_request):
        return True

    async def run():
        client = JevUiClient("k", allow, transport=httpx.MockTransport(handler), tones=True)
        return await client.classify(request_id="r1", instruction="get excited with me")

    result = asyncio.run(run())
    assert len(sent) == 1 and "tone" in sent[0]["questions"]
    assert result is not None and evaluate_ui_classification(result) == UiActionDecision(action=SetTone(tone="excited"))


class ToneJev:
    """Answers every instruction with one tone classification; records what it was asked."""

    def __init__(self, result):
        self.result = result
        self.calls = []

    async def classify(self, *, request_id, instruction, wordle_open=False):
        self.calls.append(instruction)
        return self.result


def test_jev_sets_a_tone_the_exact_rows_do_not_know(tmp_path):
    app, _ = tone_app(tmp_path, persona=True)
    jev = ToneJev(heard(tone="joyful"))
    app.state.ui_classifier = jev
    with TestClient(app) as client:
        conversation = chat(client)
        result = voice(client, conversation, "Could you cheer up a bit?").json()["result"]
        assert result["action"] == "SetTone" and result["settings"]["tone"] == "joyful"
        assert result["spoken"] == "Okay, joyful from my next reply."
        assert client.get("/v1/settings").json()["tone"] == "joyful"
        # An exact row is answered without asking Jev at all.
        jev.calls.clear()
        exact = voice(client, conversation, "Be more critical.", request="r2").json()["result"]
        assert exact["settings"]["tone"] == "critical" and jev.calls == []


def test_jev_refuses_a_negative_tone_honestly_and_changes_nothing(tmp_path):
    app, _ = tone_app(tmp_path, persona=True)
    app.state.ui_classifier = ToneJev(heard(tone="unsupported"))
    with TestClient(app) as client:
        conversation = chat(client)
        result = voice(client, conversation, "Can you act all grumpy at me?").json()["result"]
        assert result["kind"] == "unsupported" and result["detail"] == "TONE_UNSUPPORTED"
        assert result["spoken"] == "I can't take on that tone, but I can be peaceful, joyful, interested or serious."
        assert "tone" not in client.get("/v1/settings").json()
