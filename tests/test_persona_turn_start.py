"""Turn start with PERSONA_ENABLED: which prompt the model is sent for each switch, memory mode and popup state.

The automatic-memory rule (facts mentioned in passing are left to the background observer) is sent only when the
persona is on, the observer can run (its flag and Jev) and the chat is in Automatic mode outside Wordle.
"""

import pytest
from app.domain.persona import AUTOMATIC_MEMORY_RULE, PERSONA
from fastapi.testclient import TestClient
from test_memory_capture import configured
from test_memory_observer_route import FakeJev, answers, app_for, chat_with, enabled, start

FACT = "I just moved to Benghazi for a new job."


@pytest.fixture(autouse=True)
def _no_provider_network(monkeypatch):
    from app.services import memory_producer, titles

    async def no_title(*_args, **_kwargs):
        return None

    async def no_facts(*_args, **_kwargs):
        return []

    monkeypatch.setattr(titles, "fetch_title", no_title)
    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", no_facts)


def _instructions(tmp_path, *, persona: bool, observer: bool, jev: bool = True, mode: str = "auto", **extra) -> str:
    file, base = configured(tmp_path)
    settings_value = enabled(base, persona_enabled=persona, memory_observer_enabled=observer)
    with TestClient(app_for(settings_value, FakeJev(answers()) if jev else None)) as client:
        headers = chat_with(client, file, mode)
        body = start(client, headers, FACT, **extra)
    request = body["context"]["model_request"]
    assert request["messages"][0]["content"] == request["instructions"]
    return request["instructions"]


def test_switch_off_sends_no_persona_and_no_rule(tmp_path):
    text = _instructions(tmp_path, persona=False, observer=True)
    assert PERSONA["en"] not in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_switch_on_with_the_observer_in_automatic_mode_sends_both(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=True)
    assert PERSONA["en"] in text
    # The rule follows the static prompt so the cached start of the prompt is the same in every mode.
    assert text.endswith(f"\n\n{AUTOMATIC_MEMORY_RULE['en']}")


def test_without_the_observer_facts_still_go_through_the_save_tool(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=False)
    assert PERSONA["en"] in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_without_jev_the_observer_cannot_run_so_no_rule(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=True, jev=False)
    assert PERSONA["en"] in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


@pytest.mark.parametrize("mode", ["ask", "off"])
def test_other_memory_modes_keep_the_earlier_memory_rules(tmp_path, mode):
    text = _instructions(tmp_path, persona=True, observer=True, mode=mode)
    assert PERSONA["en"] in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_wordle_mode_gets_neither(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=True, wordle_open=True)
    assert PERSONA["en"] not in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_the_static_start_is_identical_with_and_without_the_rule(tmp_path):
    """Automatic and Ask chats share the same cached start: the rule only ever adds to the end."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    automatic = _instructions(tmp_path / "a", persona=True, observer=True, mode="auto")
    asking = _instructions(tmp_path / "b", persona=True, observer=True, mode="ask")
    assert automatic.startswith(asking.split("\n\n", 1)[0])
