"""The help pop-up's phrase list (packages/contracts/command-phrases.json) must match what the parsers really do."""

import json
from pathlib import Path

import pytest
from app.domain.commands import (
    memory_undo_requested,
    parse_chat_rename,
    parse_exact_command,
    parse_voice_gender,
    unsupported_command,
)
from app.domain.memory_capture import parse_capture

CATALOG = Path(__file__).resolve().parent.parent / "packages" / "contracts" / "command-phrases.json"
KINDS = {"exact", "voice", "remember", "forget", "undo", "rename", "conversational"}


def _phrases():
    catalog = json.loads(CATALOG.read_text())
    for section in catalog["sections"]:
        for phrase in section["phrases"]:
            yield pytest.param(phrase, id=f"{section['id']}:{phrase['text']}")


def test_every_section_has_english_and_arabic_labels_and_phrases():
    catalog = json.loads(CATALOG.read_text())
    assert catalog["sections"]
    for section in catalog["sections"]:
        assert section["label"]["en"].strip() and section["label"]["ar"].strip()
        assert section["phrases"]
        for phrase in section["phrases"]:
            assert phrase["kind"] in KINDS, phrase


@pytest.mark.parametrize("phrase", list(_phrases()))
def test_each_listed_phrase_does_what_the_pop_up_promises(phrase):
    text, kind = phrase["text"], phrase["kind"]
    # Nothing the pop-up lists may be answered with "I can't do that by voice".
    assert unsupported_command(text) is None, f"{text!r} is refused as unsupported"
    if kind == "exact":
        action = parse_exact_command(text)
        assert action is not None and type(action).__name__ == phrase["action"], (text, action)
    elif kind == "voice":
        assert parse_voice_gender(text) == phrase["action"]
    elif kind == "remember":
        assert parse_capture(text) is not None
    elif kind == "forget":
        # Forget reaches the model's forget tool (Jev's memory_op); no deterministic parser may catch it.
        assert parse_exact_command(text) is None
    elif kind == "undo":
        assert memory_undo_requested(text)
    elif kind == "rename":
        assert parse_chat_rename(text), text
    else:
        # Conversational phrases reach the model (weather, Wordle, recall): no deterministic parser may catch them.
        assert parse_exact_command(text) is None
        assert not memory_undo_requested(text)
        assert parse_voice_gender(text) is None


def test_what_do_you_remember_is_not_listed_because_it_is_refused_today():
    """It matches MEMORY_SEARCH_UNSUPPORTED, so the pop-up lists a recall phrase that reaches the model instead."""
    assert unsupported_command("what do you remember?") is not None
    texts = {phrase.values[0]["text"] for phrase in _phrases()}
    assert "what do you remember?" not in texts
