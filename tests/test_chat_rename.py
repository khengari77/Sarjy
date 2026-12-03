"""Renaming a chat (#42): by voice or typed command in the chat, and from the sidebar."""

import pytest
from action_harness import say
from app.domain.commands import parse_chat_rename
from fastapi.testclient import TestClient
from test_finalized_commands import app_for, chat


def titles(client):
    return {row["id"]: row["title"] for row in client.get("/v1/conversations").json()}


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("Rename this chat to Paris trip.", "Paris trip"),
        ('Okay, can you rename this conversation to "Budget 2027" please?', "Budget 2027"),
        ("Let's call this chat Weekend plans", "Weekend plans"),
        ("call this chat Groceries for me", "Groceries for me"),  # only courtesy words leave the end of a title
        ("change the chat's name to Work", "Work"),
        ("change the name of this chat to Q4 ideas", "Q4 ideas"),
        ("let's rename this chat to Dinner", "Dinner"),
        ("rename this chat", ""),  # asked, but no name given
    ],
)
def test_rename_phrases_give_the_title_the_user_said(text, title):
    assert parse_chat_rename(text) == title


@pytest.mark.parametrize(
    "text",
    [
        "let's call it a day",
        "call my mom",
        "what should I rename this chat to",
        "I renamed my dog to Max",
        "rename my file to notes",
        "let's call this chat done",
        "call this conversation off",
        "let's call this chat a wrap",
    ],
)
def test_ordinary_speech_that_mentions_names_is_not_a_rename(text):
    assert parse_chat_rename(text) is None


def test_a_spoken_rename_renames_the_chat_in_the_call_and_says_so(tmp_path):
    app, _ = app_for(tmp_path)
    with TestClient(app) as client:
        conversation = chat(client)
        other = chat(client)

        reply = say(client, conversation, "Rename this chat to Paris trip", request="r1").json()

        assert reply["handled"] is True
        result = reply["result"]
        assert (result["kind"], result["action"], result["changed"]) == ("executed", "RenameConversation", True)
        assert result["spoken"] == "Done. This chat is now called Paris trip."
        assert titles(client)[conversation] == "Paris trip"
        assert titles(client)[other] == "New conversation"  # only the chat being talked in

        again = say(client, conversation, "rename this chat to Paris trip", request="r2").json()["result"]
        assert (again["kind"], again["changed"]) == ("unchanged", False)
        assert again["spoken"] == "This chat is already called Paris trip."


def test_rename_without_a_name_asks_for_one_and_changes_nothing(tmp_path):
    app, _ = app_for(tmp_path)
    with TestClient(app) as client:
        conversation = chat(client)

        result = say(client, conversation, "rename this chat", request="r1").json()["result"]

        assert result["kind"] == "unsupported"
        assert result["detail"] == "CHAT_TITLE_REQUIRED"
        assert result["spoken"].startswith("What should I call it?")
        assert titles(client)[conversation] == "New conversation"


def test_a_rename_never_changes_the_conversation_revision(tmp_path):
    """The title is not in the model's context, so a call's frozen turn must not look stale after a rename."""
    app, _ = app_for(tmp_path)
    with TestClient(app) as client:
        conversation = chat(client)
        before = next(row for row in client.get("/v1/conversations").json() if row["id"] == conversation)

        client.put(f"/v1/conversations/{conversation}/title", json={"title": "Plans"})

        after = next(row for row in client.get("/v1/conversations").json() if row["id"] == conversation)
        assert after["title"] == "Plans"
        assert after["revision"] == before["revision"]


def test_the_sidebar_renames_one_of_the_users_own_chats(tmp_path):
    app, _ = app_for(tmp_path)
    with TestClient(app) as client:
        conversation = chat(client)

        response = client.put(f"/v1/conversations/{conversation}/title", json={"title": "  Trip\n to   Rome  "})

        assert response.status_code == 200
        assert response.json()["title"] == "Trip to Rome"
        assert titles(client)[conversation] == "Trip to Rome"
        long = client.put(f"/v1/conversations/{conversation}/title", json={"title": "x" * 300})
        assert len(long.json()["title"]) == 120


def test_the_sidebar_refuses_an_empty_title_and_another_users_chat(tmp_path):
    app, _ = app_for(tmp_path)
    with TestClient(app) as owner, TestClient(app) as stranger:
        conversation = chat(owner)
        chat(stranger)

        blank = owner.put(f"/v1/conversations/{conversation}/title", json={"title": " \n\t "})
        assert blank.status_code == 422
        assert blank.json()["detail"]["code"] == "CHAT_TITLE_REQUIRED"
        assert owner.put(f"/v1/conversations/{conversation}/title", json={"title": ""}).status_code == 422

        foreign = stranger.put(f"/v1/conversations/{conversation}/title", json={"title": "Mine now"})
        assert foreign.status_code == 404
        assert titles(owner)[conversation] == "New conversation"


def test_a_rename_is_an_app_command_so_automatic_memory_skips_it():
    """The observer and the temporary-fact pass skip every app command; a rename must be one (#42)."""
    from app.domain.commands import is_app_command

    assert is_app_command("rename this chat to my sister's wedding")
    assert is_app_command("rename this chat")
    assert is_app_command("dark mode")
    assert not is_app_command("my sister's wedding is in June")


def test_a_rename_spends_no_early_jev_request():
    """``/command`` answers a rename by its phrase, so turn/start must not start a Jev classification for it."""
    from app.services.command_classification import should_classify_early

    assert not should_classify_early("rename this chat to Paris trip")
    assert should_classify_early("could you make it a bit darker in here")
