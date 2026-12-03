"""Jev's answer to an open question, and refusals that run only after Jev (plan R2, owner 2 Dec).

"yeah sure" to "End the call?" missed the exact yes words and dropped the question. The turn's one Jev request now
also answers yes / no / other; an exact word still acts at once, Jev decides the rest, and the word sets stay the
fallback when Jev is missing. The memory refusals and the bare "undo" run only after Jev's memory answers.
"""

import asyncio

import app.services.commands as commands_module
import pytest
import test_call_confirmations
from app.domain.ui_routing import (
    QUESTION_OPTIONS,
    UI_QUESTIONS,
    UiAnswer,
    UiClassification,
    answer_decision,
    answered_family,
    build_ui_request,
    memory_undo_heard,
)
from test_call_confirmations import END, dispatched_kinds

call = test_call_confirmations.call  # the shared one-voice-session fixture


def heard(answer="other", family="none", memory_op="none", route="ui_command", p=0.97):
    def choice(value):
        return UiAnswer(choice=value, probability=p)

    return UiClassification(
        route=choice(route),
        family=choice(family),
        theme=choice("none"),
        captions=choice("none"),
        speed=choice("none"),
        voice=choice("none"),
        memory_op=choice(memory_op),
        memory_mode=choice("none"),
        answer=choice(answer),
    )


# The question itself ----------------------------------------------------------------------------------------------


def test_the_answer_question_rides_the_one_ui_request():
    assert QUESTION_OPTIONS["answer"] == ("yes", "no", "other")
    request = build_ui_request("yeah sure")
    assert set(request["questions"]) == set(QUESTION_OPTIONS) and "answer" in UI_QUESTIONS
    assert set(UI_QUESTIONS["answer"]["criteria"]) == {"yes", "no", "other"}


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (heard("yes"), True),
        (heard("no"), False),
        (heard("other"), None),
        (heard("yes", p=0.5), None),  # unsure is no answer
        (None, None),  # Jev missing
    ],
)
def test_only_a_confident_yes_or_no_is_an_answer(result, expected):
    assert answer_decision(result) is expected


def test_the_family_heard_with_an_answer_is_reported_only_when_confident():
    assert answered_family(heard("yes", family="mute")) == "mute"
    assert answered_family(heard("yes", family="none")) is None
    assert answered_family(heard("yes", family="mute", p=0.5)) is None
    assert memory_undo_heard(heard(family="memory_undo")) and memory_undo_heard(heard(memory_op="restore"))
    assert not memory_undo_heard(heard()) and not memory_undo_heard(None)


# Call questions -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["yeah sure", "uh yeah go ahead", "correct"])
def test_jev_yes_confirms_a_call_question_the_exact_words_miss(call, text):
    call.classifier.answers[text] = heard("yes", family="none", route="conversation")
    assert call.say(END)["detail"] == "CONFIRM_END_CALL"
    confirmed = call.say(text)
    assert confirmed["kind"] == "executed" and confirmed["action"] == "EndCall"
    assert dispatched_kinds(call) == ["EndCall"]
    # One Jev request per turn: the ask turn and the answer turn, nothing extra.
    assert call.classifier.calls == [END, text]


@pytest.mark.parametrize("text", ["nah", "hmm not now"])
def test_jev_no_declines_a_call_question(call, text):
    call.classifier.answers[text] = heard("no", family="none", route="conversation")
    call.say(END)
    declined = call.say(text)
    assert declined["kind"] == "unchanged" and declined["detail"] == "CONFIRM_DECLINED"
    assert dispatched_kinds(call) == []


def test_without_jev_the_exact_words_are_the_fallback(call):
    call.say(END)

    async def failing(*, request_id, instruction):
        raise RuntimeError("jev down")

    call.classifier.classify = failing
    assert call.say("yeah sure") is None
    assert call.questions() == [("superseded",)]
    assert dispatched_kinds(call) == []


def test_a_yes_that_names_another_call_control_never_confirms(call):
    call.classifier.answers["yeah, mute me"] = heard("yes", family="mute")
    call.say(END)
    # The end-call question is dropped; Jev's mute request asks its own question.
    assert call.say("yeah, mute me")["detail"] == "CONFIRM_MUTE"
    assert dispatched_kinds(call) == []
    assert call.questions() == [("superseded",), ("proposed",)]


def test_an_unrelated_question_drops_the_call_question(call):
    call.classifier.answers["what's the weather in Cairo"] = heard("other", route="conversation")
    call.say(END)
    assert call.say("what's the weather in Cairo") is None
    assert call.questions() == [("superseded",)]


def test_with_no_question_open_a_jev_yes_is_ordinary_speech(call):
    call.classifier.answers["yeah sure"] = heard("yes", route="conversation")
    assert call.say("yeah sure") is None
    assert dispatched_kinds(call) == []


def test_command_returns_jevs_answer_for_the_workers_own_question(call):
    call.classifier.answers["yeah sure"] = heard("yes", route="conversation")
    turn = call.start("yeah sure")
    # The worker reads the answer for its own question from the peek, which applies nothing.
    body = call.client.post("/internal/agent/command/peek", headers=call.headers, json={"turn_id": turn}).json()
    assert body["answer"] == {"choice": "yes", "probability": 0.97}


# Memory consent -----------------------------------------------------------------------------------------------------


def test_memory_consent_asks_jev_only_through_decide_and_drops_an_answer_naming_a_request(monkeypatch):
    seen = {}

    async def resolve(db, *, owner_id, conversation_id, confirmed, request_id, secret, decide=None):
        seen["confirmed"] = confirmed
        seen["decided"] = await decide() if decide is not None else "no decide"
        return None

    monkeypatch.setattr(commands_module, "resolve_confirmation", resolve)

    async def run(text, answer):
        async def heard_answer():
            return answer

        return await commands_module._handle_memory_confirmation(
            None, owner_id="o", conversation_id="c", request_id="r", text=text, secret="s", heard=heard_answer
        )

    asyncio.run(run("yeah sure", (True, None)))
    assert seen == {"confirmed": None, "decided": True}
    asyncio.run(run("yes, dark mode", (True, "theme")))
    assert seen == {"confirmed": None, "decided": None}
    # An exact word needs no Jev answer: the decision is already made.
    asyncio.run(run("yes", (False, None)))
    assert seen["confirmed"] is True


# Refusals after Jev -------------------------------------------------------------------------------------------------


def test_a_recipe_edit_reaches_the_model_when_jev_is_sure_it_is_not_memory(call):
    text = "remove the onions from that recipe"
    call.classifier.answers[text] = heard(route="conversation", memory_op="none")
    assert call.say(text) is None


def test_a_memory_question_reaches_the_forced_recall_tool(call):
    text = "what do you remember about me"
    call.classifier.answers[text] = heard(route="conversation", memory_op="recall")
    turn = call.start(text)
    body = call.client.post("/internal/agent/command", headers=call.headers, json={"turn_id": turn}).json()
    assert body["command"] is None
    assert body["memory_op"]["choice"] == "recall"


def test_without_jev_the_memory_refusal_stays(call):
    async def failing(*, request_id, instruction):
        raise RuntimeError("jev down")

    call.classifier.classify = failing
    refused = call.say("remove the onions from that recipe")
    assert refused["detail"] == "MEMORY_MUTATION_UNSUPPORTED"


def test_an_unsure_jev_keeps_the_refusal(call):
    text = "delete my name"
    call.classifier.answers[text] = heard(route="conversation", memory_op="none", p=0.5)
    assert call.say(text)["detail"] == "MEMORY_MUTATION_UNSUPPORTED"


# A bare "undo" ------------------------------------------------------------------------------------------------------


def test_undo_after_a_theme_change_does_not_touch_memories(call):
    assert call.say("dark mode")["kind"] == "executed"
    call.classifier.answers["undo that"] = heard(family="none")
    undone = call.say("undo that")
    assert undone["detail"] == "UNDO_NOT_A_MEMORY_CHANGE"
    assert "setting" in undone["spoken"]


def test_after_a_setting_change_even_a_jev_memory_undo_does_not_touch_memories(call):
    # Review of #437: Jev sees only "undo that", so the chat's record of the later theme change decides.
    assert call.say("dark mode")["kind"] == "executed"
    call.classifier.answers["undo that"] = heard(family="memory_undo")
    assert call.say("undo that")["detail"] == "UNDO_NOT_A_MEMORY_CHANGE"


def test_with_nothing_after_the_hide_a_jev_memory_undo_runs_the_undo(call):
    call.classifier.answers["undo that"] = heard(family="memory_undo")
    assert call.say("undo that")["detail"] != "UNDO_NOT_A_MEMORY_CHANGE"


def test_undo_with_no_setting_change_keeps_the_memory_undo(call):
    call.classifier.answers["undo"] = heard(family="none")
    assert call.say("undo")["detail"] != "UNDO_NOT_A_MEMORY_CHANGE"
