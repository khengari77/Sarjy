"""Pure Jev UI-command question wording, response validation and decision tree.

One request carries nine small choice questions; code walks the answers.  An
action is produced only when the ``family`` answer and that family's detail answer
are each at least :data:`CONFIDENCE_THRESHOLD` and agree, and ``route`` is not a
confident ``conversation`` (``multiple_commands`` needs a confident route).  The
panel families (help, memory panel, history), Wordle, the call controls and memory
undo have no detail question: a confident family answer is the whole decision.  A
call control (end the call, a new conversation, mute) heard by Jev is never applied
directly: it becomes a :class:`UiConfirmDecision`, and the application asks first and
acts only on "yes"; exact phrases still act at once.  Anything else yields ``None`` so
the turn falls through to the main model.  No provider I/O happens here.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Annotated, Any, Final, Literal

from pydantic import Field

from app.domain.contracts import (
    Action,
    AdjustSpeakingSpeed,
    Contract,
    EndCall,
    MuteMicrophone,
    NewConversation,
    OpenMemoryExplorer,
    SetCaptionsVisible,
    SetMemoryMode,
    SetTheme,
    SetTone,
    ShowConversationHistory,
    ShowHelp,
)
from app.domain.emotion_wheel import TONES, Tone
from app.domain.routing import JEV_MODEL

CONFIDENCE_THRESHOLD: Final = 0.85
MAX_UI_COMMAND_CHARS: Final = 160
MAX_UI_COMMAND_WORDS: Final = 25
SPEED_STEP: Final = 0.1
# memory_op answers that force the matching typed tool on the first model inference; restore is never forced.
FORCED_MEMORY_TOOLS: Final[dict[str, str]] = {
    "remember": "propose_memory",
    "forget": "propose_forget",
    "recall": "recall",
}
# Forget only previews and asks once before anything changes, and recall is read-only, so a
# slightly less certain answer can safely reach their tools. Remember may save without asking
# in auto mode, so it keeps the single UI-command confidence threshold.
FORCED_MEMORY_THRESHOLDS: Final[dict[str, float]] = {
    "remember": CONFIDENCE_THRESHOLD,
    "forget": 0.75,
    "recall": 0.75,
}
MULTIPLE_COMMANDS_SPOKEN: Final = "I can only make one change at a time. Which one should I do first?"
# A confident "open Wordle" answer becomes this command detail; the worker runs the real play.
WORDLE_OPEN_DETAIL: Final = "WORDLE_OPEN"
WORDLE_OPEN_SPOKEN: Final = 'To open today\'s Wordle, say "play Wordle".'
# With random rounds on (WORDLE_RANDOM_ENABLED) a request that names today's puzzle is its own family, so it always
# opens the daily; any other request to play may get a random round once the daily is done (owner, 4 Dec).
WORDLE_OPEN_DAILY_DETAIL: Final = "WORDLE_OPEN_DAILY"
WORDLE_DAILY_FAMILY_CRITERION: Final = (
    "A request to play, open, show or go back to specifically today's daily Wordle puzzle now, even when the word "
    "Wordle is left out because the daily puzzle is clearly meant ('play today's Wordle', 'can we do the daily "
    "Wordle?', 'show me today's puzzle'). Not a random, new or another round."
)
WORDLE_ROUNDS_FAMILY_CRITERION: Final = (
    "A request to start, resume or open a Wordle game now, including a random, new or another round ('let's play "
    "Wordle', 'can we play a random Wordle?'), unless it names today's daily puzzle. Not talk about Wordle, past "
    "games, opinions or questions about it."
)
# While the Wordle popup is open the same request carries one more choice question (owner, 2 Dec: Jev decides what
# the user means, the grammar is only the fallback). A confident answer becomes one of these command details; the
# worker runs the matching game action. "guess" and "other" decide nothing: Jev cannot spell, so a guess stays with
# the guess parser and the model's submit tool.
WORDLE_GAME_DETAILS: Final[dict[str, str]] = {
    "reveal": "WORDLE_REVEAL",
    "reset": "WORDLE_RESET",
    "quit": "WORDLE_CLOSE",
    "status": "WORDLE_STATUS",
    "history": "WORDLE_HISTORY",
    # Random rounds on: another word (today's daily first while it is unfinished).
    "another": "WORDLE_ANOTHER",
}
# Spoken only by a worker that does not know a detail yet: the exact phrase that does the same thing.
WORDLE_GAME_SPOKEN: Final[dict[str, str]] = {
    "reveal": 'For a hint, or the answer once the game is over, say "reveal the Wordle answer".',
    "reset": 'To start today\'s game over, say "restart Wordle".',
    "quit": 'To close the game, say "close Wordle".',
    "status": 'To hear your guesses left, say "how many guesses left".',
    "history": 'To hear your guesses, say "what did I guess".',
    "another": 'For another word, say "play Wordle".',
}
WORDLE_GAME_OPTIONS: Final = ("guess", "reveal", "reset", "quit", "status", "history", "other")
WORDLE_ROUNDS_GAME_OPTIONS: Final = ("guess", "reveal", "reset", "quit", "status", "history", "another", "other")
WORDLE_GAME_QUESTION: Final[dict[str, Any]] = {
    "type": "choice",
    "instructions": (
        "The user is playing the daily Wordle game (guess a five-letter word in six tries) with the assistant right "
        "now. What does the current instruction ask the assistant to do with that game? Judge only the instruction "
        "itself, including casual or indirect phrasing."
    ),
    "criteria": {
        "guess": "Offers a word or spelled letters as a guess ('crane', 'is it sauce', 'c r a n e', 'try plant').",
        "reveal": (
            "Gives up or asks to be told today's answer ('I give up', 'just tell me the word', 'what was the answer')."
        ),
        "reset": "Asks to start today's game over or begin a new game ('new game', 'let's start again', 'wipe the board').",
        "quit": (
            "Asks to stop playing, close or leave the game or go back to chatting ('I'm done with this', 'enough "
            "Wordle', 'let's talk about something else')."
        ),
        "status": (
            "Asks how many guesses or tries are left, or how the game is going ('how many do I have left', 'am I "
            "winning')."
        ),
        "history": "Asks which words were already guessed or what the board shows ('what have I tried so far').",
        "other": (
            "Anything else: chat, a question about the rules or a word's meaning, a hint request, thanks, or an "
            "unclear remark."
        ),
    },
}
# With random rounds on, "reset" keeps the same word and "another" asks for a new one (asked before "other").
WORDLE_ROUNDS_GAME_CRITERIA: Final[dict[str, str]] = {
    "reset": "Asks to start this same game over with the same word ('restart', 'let's start again', 'wipe the board').",
    "another": (
        "Asks for another, new or different word or round ('new game', 'another one', 'give me a different word', "
        "'let's play again')."
    ),
}

# Teach-me mode (LESSONS_ENABLED): asked only while a lesson is active in the chat, like the Wordle game question.
LESSON_OPTIONS: Final = ("stop", "none")
LESSON_QUESTION: Final[dict[str, Any]] = {
    "type": "choice",
    "instructions": (
        "The assistant is teaching the user a lesson in this chat right now, one small piece and one question at a "
        "time. Does the current instruction ask to stop or end the lesson? Judge only the instruction itself, "
        "including casual or indirect phrasing."
    ),
    "criteria": {
        "stop": (
            "Asks to stop, end, finish or pause the lesson, or says they have had enough learning for now ('let's "
            "leave it there', 'I'm done for today', 'can we stop the lesson')."
        ),
        "none": (
            "Anything else: an answer to the lesson's question, a guess, a question about the topic, 'stop, that's "
            "wrong', asking the assistant to stop talking or slow down, or another request."
        ),
    },
}

# Tones (PERSONA_ENABLED): how the assistant talks, from the wheel of emotions (app.domain.emotion_wheel). While tones
# are on the same request carries a ``tone`` family option and this detail question; off, the request is unchanged.
# "unsupported" is a negative tone Sarjy will not take on (answered honestly); "default" is Sarjy's own character.
TONE_OPTIONS: Final = (*TONES, "default", "unsupported", "none")
TONE_FAMILY_CRITERION: Final = (
    "A request to change how the assistant talks: its mood, manner or attitude ('be more serious', 'could you cheer "
    "up a bit?', 'stop joking around', 'be gentler with me', 'go back to your normal self'). Not the sound of its "
    "voice (male, female, a named voice), not how fast it speaks, not the user's own feelings ('I'm so excited'), "
    "not someone else's behaviour ('my boss is too critical'), not a question ('are you serious?'), not a request "
    "for honesty or openness ('be honest with me'), and not edits to the user's own text ('make my email more "
    "positive')."
)
TONE_QUESTION: Final[dict[str, Any]] = {
    "type": "choice",
    "instructions": (
        "Which way of talking does the current instruction ask the assistant to take on from now on, even politely "
        "or indirectly? Judge only the instruction itself. Not the user's own feelings, someone else's behaviour, a "
        "question, the sound or speed of the voice, or edits to the user's own text."
    ),
    "criteria": {
        "serious": "Serious, businesslike, no jokes ('stop joking', 'can you be serious for a second').",
        "joyful": "Happy, cheerful, sunny ('cheer up', 'be happier').",
        "interested": "Curious, interested in details ('be more curious').",
        "proud": "Proud of the user, praising their effort.",
        "accepted": "Supportive, validating, on the user's side ('be more supportive').",
        "powerful": "Confident, decisive, direct recommendations.",
        "peaceful": "Calm, gentle, soothing ('calm down a bit', 'be gentler').",
        "intimate": "Warm and caring like a close friend; never romantic ('be warmer with me').",
        "optimistic": "Positive, looking on the bright side.",
        "excited": "Enthusiastic, energetic, eager ('get excited with me', 'more energy').",
        "amazed": "Full of wonder and amazement.",
        "critical": "Critical, sceptical, honest critique of ideas ('tear my idea apart', 'be tougher on my plan').",
        "default": "Back to the assistant's own usual way of talking ('be yourself again', 'drop the act').",
        "unsupported": (
            "A negative or hurtful way of talking: angry, sad, scared, rude, mean, sarcastic, bored, disgusted "
            "('be mean to me', 'act grumpy')."
        ),
        "none": "Does not ask the assistant to change how it talks.",
    },
}

_SCOPE = (
    "Judge only the current instruction itself. A polite request or an ability question that asks the "
    "assistant to do it ('can you', 'could you', 'would you', 'please', 'bring back', 'go back to') IS a direct "
    "request. Not requests: negations ('don't switch to dark mode'), statements of preference ('I love dark "
    "mode'), quotations, questions about a feature ('is dark mode better for your eyes?', 'what are captions?', "
    "'what is the memory panel?'), someone else's behaviour ('my brother talks too fast') and edits to the user's "
    "own text ('make the text darker in my essay')."
)

QUESTION_OPTIONS: Final[dict[str, tuple[str, ...]]] = {
    "route": ("conversation", "ui_command", "multiple_commands"),
    "family": (
        "theme",
        "captions",
        "speed",
        "voice",
        "wordle",
        "help",
        "memory_panel",
        "history",
        "end_call",
        "new_conversation",
        "mute",
        "memory_mode",
        "memory_undo",
        "none",
    ),
    "theme": ("light", "dark", "system", "none"),
    "captions": ("show", "hide", "none"),
    "speed": ("faster", "slower", "none"),
    "voice": ("male", "female", "named", "other", "none"),
    "memory_op": ("remember", "forget", "recall", "restore", "none"),
    "memory_mode": ("off", "ask", "auto", "default", "none"),
    "answer": ("yes", "no", "other"),
}

UI_QUESTIONS: Final[dict[str, dict[str, Any]]] = {
    "route": {
        "type": "choice",
        "instructions": (
            "Is the current instruction a request, including a polite one such as 'can you ...?', for the assistant to "
            "change one of its own application settings, open the daily Wordle game, show one of its panels (help, "
            "the user's saved memories, past conversations), end this call, start a new chat, mute the user's "
            "microphone, change how memory is saved in this chat or undo its last memory change, right now? " + _SCOPE
        ),
        "criteria": {
            "conversation": (
                "Anything that does not ask the assistant to change a setting, show a panel or control this call now: "
                "chat, statements, opinions, negated or quoted requests, questions about how a feature works ('how do "
                "I end a call?'), past events ('the call ended early yesterday'), other people's behaviour."
            ),
            "ui_command": (
                "One request, direct or polite ('can you make it dark?', 'could you bring back dark mode?'), to change "
                "exactly one setting: the theme, caption visibility, speaking speed or the assistant's voice; a "
                "request to start, resume or open the daily Wordle game; or a request to show or open the help, the "
                "user's saved memories or past conversations; or a request to end this call, start a new chat, mute "
                "the user's microphone, change how memory is saved in this chat or undo the last memory change."
            ),
            "multiple_commands": "Direct requests to change two or more settings in the same instruction.",
        },
    },
    "family": {
        "type": "choice",
        "instructions": "Which setting does the current instruction ask the assistant to change, or does it ask to "
        "open the daily Wordle game, show a panel or control this call, even politely? " + _SCOPE,
        "criteria": {
            "theme": "A request to change the appearance: light or dark mode, brighter or darker, bringing back a theme.",
            "captions": (
                "A request to show, hide or turn on or off captions, subtitles, the transcript or what the assistant "
                "says as text."
            ),
            "speed": "A request to make the assistant speak faster or slower, including a complaint that it is too fast or slow.",
            "voice": "A request to change which voice the assistant speaks with.",
            "wordle": (
                "A request to start, resume or open the daily Wordle game now. Not talk about Wordle, past games, "
                "opinions or questions about it."
            ),
            "help": (
                "A request to show or open the help, the help menu or the list of voice commands. Not a request for "
                "help with some other task ('help me write an email')."
            ),
            "memory_panel": (
                "A request to show or open the user's saved memories, the memory panel or the memory list on screen. "
                "Not a question about what the assistant remembers, and not a request to remember or forget something."
            ),
            "history": (
                "A request to show or open the user's previous conversations or conversation history. Not a request "
                "to start a new conversation and not a question about something said earlier."
            ),
            "end_call": (
                "A request to end, finish or wrap up this call with the assistant now ('let's wrap this up', 'can we "
                "stop the call here?'). Not a question about how to end a call ('how do I end a call?'), a past call "
                "('the call ended early yesterday'), a goodbye or thanks alone, or ending a call with someone else."
            ),
            "new_conversation": (
                "A request to start a new, fresh or blank chat with the assistant now ('let's start a fresh chat'). "
                "Not a new topic in this chat ('new conversation topic: dogs', 'let's talk about something else') and "
                "not a request to show past conversations."
            ),
            "mute": (
                "A request to mute the user's own microphone in this call now ('turn my mic off for a bit'). Not "
                "muting anything else ('I muted the TV'), not a question about muting, and not asking the assistant "
                "to stop talking."
            ),
            "memory_mode": (
                "A request to change whether the assistant saves memories in this chat: turn saving off, ask first, "
                "save automatically, or go back to the user's default setting. Not a request to remember, forget or "
                "recall a specific fact, not a question about how memory works, and not a change for every chat "
                "('by default', 'always', 'for my account')."
            ),
            "memory_undo": (
                "A request to undo or take back the memory change the assistant just made ('undo that last forget', "
                "'put that memory back'). Not undoing anything else ('undo the last change in my essay')."
            ),
            "none": "Does not ask to change any of these settings, show any of these panels or control this call.",
        },
    },
    "theme": {
        "type": "choice",
        "instructions": "Which theme does the current instruction ask the assistant to switch to, even politely or as 'bring back' or 'go back to'? "
        + _SCOPE,
        "criteria": {
            "light": "Asks for light mode, a light, bright theme, or to bring back or go back to it.",
            "dark": "Asks for dark mode, a dark theme, or to bring back or go back to it.",
            "system": "Asks to follow the system or device theme.",
            "none": "Does not ask to change the theme.",
        },
    },
    "captions": {
        "type": "choice",
        "instructions": "Does the current instruction ask, even politely, to show or hide captions? " + _SCOPE,
        "criteria": {
            "show": "Asks to turn captions or subtitles on, show them, or to see what the assistant says.",
            "hide": "Asks to turn captions or subtitles off or hide them.",
            "none": "Does not ask to change captions.",
        },
    },
    "speed": {
        "type": "choice",
        "instructions": "Does the current instruction ask, even politely, for the assistant to speak faster or slower? "
        + _SCOPE,
        "criteria": {
            "faster": "Asks to speak faster, speed up or talk quicker, or says it speaks too slowly.",
            "slower": "Asks to speak slower, slow down or talk more slowly, or says it speaks too fast.",
            "none": "Does not ask to change the assistant's speaking speed.",
        },
    },
    "voice": {
        "type": "choice",
        "instructions": "Which voice does the current instruction ask the assistant to use, even politely? " + _SCOPE,
        "criteria": {
            "male": "Asks for a male or man's voice.",
            "female": "Asks for a female or woman's voice.",
            "named": "Asks for a voice identified by a personal name.",
            "other": "Asks for a voice defined in any other way, such as accent, age or tone.",
            "none": "Does not ask to change the voice.",
        },
    },
    "memory_op": {
        "type": "choice",
        "instructions": (
            "Does the current instruction ask the assistant to save, forget, look up or restore something in its "
            "long-term memory about the user? Judge only the instruction itself."
        ),
        "criteria": {
            "remember": "Asks to remember, save, store, keep in mind or note a fact about the user for later, including a "
            "polite 'could you ...' request. Needs a concrete fact. Not 'remember to <task>', 'remember when ...', 'remember me' with no fact, or reminders.",
            "forget": (
                "Asks the assistant to forget, delete, remove, scrap, drop, erase, disregard or stop using something "
                "it remembers or was told earlier about the user ('scrap what I said about tea', 'wipe everything you "
                "know about me'). Not the figures of speech 'forget it' and 'forget about it', not statements such as "
                "'I forgot my keys', and not reminders ('don't forget to buy milk')."
            ),
            "recall": (
                "Asks what the assistant remembers or knows about the user, or whether it remembers a fact about "
                "the user, or to look up something previously saved."
            ),
            "restore": "Asks to bring back or undo the removal of something that was forgotten.",
            "none": (
                "Not about long-term memory: ordinary questions, chat, reminders for the user's own tasks, statements."
            ),
        },
    },
    "answer": {
        # The answer to an open yes/no question (a call control, a memory change). Asked on every classified turn:
        # it rides the same request, so a question the assistant just asked costs no extra round trip, and code uses
        # it only when a question is actually open and no exact yes/no word matched.
        "type": "choice",
        "instructions": (
            "Suppose the assistant has just asked the user a yes-or-no question, such as 'End the call?', 'Start a new "
            "chat?', 'Should I remember that?' or 'Hide that memory?'. Is the current instruction, on its own, an "
            "answer to that question, and which answer is it? Spoken words are transcribed as heard, with fillers "
            "such as 'um' or 'uh'."
        ),
        "criteria": {
            "yes": "Agrees, confirms or tells the assistant to go ahead ('yeah sure', 'uh yeah go ahead', 'yes do it', "
            "'correct', 'that's right', 'please do', 'sounds good').",
            "no": "Declines, refuses, cancels or puts it off ('nah', 'no that's wrong', 'hmm not now', 'leave it', "
            "'don't bother', 'maybe later').",
            "other": "Not a plain yes or no: a new request or question, chit-chat, or a statement about something "
            "else ('what's the weather', 'tell me a joke', 'I like tea').",
        },
    },
    "memory_mode": {
        "type": "choice",
        "instructions": "How does the current instruction ask the assistant to save memories in this chat, even "
        "politely? " + _SCOPE,
        "criteria": {
            "off": "Asks the assistant to stop saving or remembering things in this chat.",
            "ask": "Asks the assistant to ask the user first before saving anything.",
            "auto": "Asks the assistant to save or remember things automatically again.",
            "default": "Asks to go back to the user's usual or default memory setting.",
            "none": "Does not ask to change how memory is saved in this chat.",
        },
    },
}


class UiAnswer(Contract):
    choice: str = Field(min_length=1, max_length=40)
    probability: float = Field(ge=0.0, le=1.0)


class UiClassification(Contract):
    """Validated answers to all nine questions (plus the optional Wordle and tone ones); immutable."""

    route: UiAnswer
    family: UiAnswer
    theme: UiAnswer
    captions: UiAnswer
    speed: UiAnswer
    voice: UiAnswer
    # Exposed for a follow-up that forces the main model's memory tools; here it only vetoes the memory families.
    memory_op: UiAnswer
    # parse_ui_response always requires it; the default only spares hand-built classifications (tests, simulations)
    # from naming a question they do not exercise, and a 0.0 answer can never act.
    memory_mode: UiAnswer = UiAnswer(choice="none", probability=0.0)
    # The answer to an open yes/no question; the same default rule as memory_mode.
    answer: UiAnswer = UiAnswer(choice="other", probability=0.0)
    # Asked only while the Wordle popup is open (``build_ui_request(..., wordle_open=True)``); ``None`` otherwise.
    wordle_game: UiAnswer | None = None
    # Asked only while tones are on (``build_ui_request(..., tones=True)``); ``None`` otherwise.
    tone: UiAnswer | None = None
    # Asked only while a lesson is active (``build_ui_request(..., lesson_active=True)``); ``None`` otherwise.
    lesson: UiAnswer | None = None


class UiActionDecision(Contract):
    kind: Literal["action"] = "action"
    action: Action


class UiVoiceGenderDecision(Contract):
    kind: Literal["voice_gender"] = "voice_gender"
    gender: Literal["male", "female"]


class UiClarificationDecision(Contract):
    kind: Literal["clarification"] = "clarification"
    spoken: str = MULTIPLE_COMMANDS_SPOKEN


class UiWordleOpenDecision(Contract):
    """Open the daily Wordle: the worker runs the same server play as the play_wordle tool.

    ``daily`` (random rounds on) means the request named today's puzzle, so the daily opens even when it is done.
    """

    kind: Literal["wordle_open"] = "wordle_open"
    daily: bool = False


class UiWordleGameDecision(Contract):
    """A game action Jev heard while the Wordle popup is open; the worker runs the matching game action."""

    kind: Literal["wordle_game"] = "wordle_game"
    action: Literal["reveal", "reset", "quit", "status", "history", "another"]


CallControl = Annotated[EndCall | MuteMicrophone | NewConversation, Field(discriminator="kind")]


class UiConfirmDecision(Contract):
    """A call control Jev heard: never applied directly; the application asks first and acts only on "yes"."""

    kind: Literal["confirm"] = "confirm"
    action: CallControl


class UiToneRefusedDecision(Contract):
    """A negative tone Jev heard (tones on): Sarjy says honestly that it will not take it on; nothing changes."""

    kind: Literal["tone_refused"] = "tone_refused"


class UiMemoryUndoDecision(Contract):
    """Undo the last memory change: the same path as the exact "undo"."""

    kind: Literal["memory_undo"] = "memory_undo"


UiDecision = (
    UiActionDecision
    | UiVoiceGenderDecision
    | UiClarificationDecision
    | UiWordleOpenDecision
    | UiWordleGameDecision
    | UiConfirmDecision
    | UiMemoryUndoDecision
    | UiToneRefusedDecision
)


def build_ui_request(
    instruction: str,
    *,
    wordle_open: bool = False,
    tones: bool = False,
    lesson_active: bool = False,
    rounds: bool = False,
) -> dict[str, Any]:
    """The single systemone request body; a fresh copy on every call.

    With the Wordle popup open the same request also asks :data:`WORDLE_GAME_QUESTION`, with tones on it offers
    the ``tone`` family and asks :data:`TONE_QUESTION`, and during a lesson it asks :data:`LESSON_QUESTION`: no extra
    round trip. With random Wordle rounds on (``rounds``) it offers the ``wordle_daily`` family and the game
    question's ``another`` choice. Off, the body is exactly as before.
    """
    questions = json.loads(json.dumps(UI_QUESTIONS))
    if wordle_open:
        questions["wordle_game"] = json.loads(json.dumps(WORDLE_GAME_QUESTION))
    if rounds:
        _add_round_questions(questions)
    if lesson_active:
        questions["lesson"] = json.loads(json.dumps(LESSON_QUESTION))
    if tones:
        _add_tone_questions(questions)
    return {
        "model": JEV_MODEL,
        "state": {"current_instruction": instruction, "recent_context": [], "context_truncated": False},
        "questions": questions,
    }


def _add_round_questions(questions: dict[str, Any]) -> None:
    """Name "a Wordle game" instead of the daily, offer ``wordle_daily`` after ``wordle``, and ``another`` in game."""
    route = questions["route"]
    route["instructions"] = route["instructions"].replace("open the daily Wordle game", "open a Wordle game", 1)
    route["criteria"]["ui_command"] = route["criteria"]["ui_command"].replace(
        "open the daily Wordle game", "open a Wordle game (today's daily or a random round)", 1
    )
    family_question = questions["family"]
    family_question["instructions"] = family_question["instructions"].replace(
        "open the daily Wordle game", "open a Wordle game", 1
    )
    family = family_question["criteria"]
    family_question["criteria"] = {
        name: criterion
        for key, value in family.items()
        for name, criterion in (
            ((key, WORDLE_ROUNDS_FAMILY_CRITERION), ("wordle_daily", WORDLE_DAILY_FAMILY_CRITERION))
            if key == "wordle"
            else ((key, value),)
        )
    }
    game = questions.get("wordle_game")
    if game is not None:
        game["instructions"] = game["instructions"].replace("playing the daily Wordle game", "playing a Wordle game")
        criteria = game["criteria"]
        other = criteria.pop("other")
        criteria["reset"] = WORDLE_ROUNDS_GAME_CRITERIA["reset"]
        criteria["another"] = WORDLE_ROUNDS_GAME_CRITERIA["another"]
        criteria["other"] = other


def _family_options(*, tones: bool, rounds: bool) -> tuple[str, ...]:
    """The family choices one request offered: ``wordle_daily`` after ``wordle``, ``tone`` before ``none``."""
    options = QUESTION_OPTIONS["family"]
    if rounds:
        at = options.index("wordle") + 1
        options = (*options[:at], "wordle_daily", *options[at:])
    if tones:
        options = (*options[:-1], "tone", options[-1])
    return options


def _add_tone_questions(questions: dict[str, Any]) -> None:
    """Offer the tone family (before ``none``, so the options keep their order), name it in the route, ask the tone."""
    family = questions["family"]["criteria"]
    none = family.pop("none")
    family["tone"] = TONE_FAMILY_CRITERION
    family["none"] = none
    family_question = questions["family"]
    family_question["instructions"] = family_question["instructions"].replace(
        "or does it ask to open", "or does it ask to change how the assistant talks, open", 1
    )
    route = questions["route"]["criteria"]
    route["ui_command"] += " Also a request to change how the assistant talks: its mood, manner or attitude."
    questions["tone"] = json.loads(json.dumps(TONE_QUESTION))


def ui_text_is_eligible(text: str) -> bool:
    """Cheap pre-filter: long utterances are conversation, never commands."""
    stripped = text.strip()
    return bool(stripped) and len(stripped) <= MAX_UI_COMMAND_CHARS and len(stripped.split()) <= MAX_UI_COMMAND_WORDS


def parse_ui_response(
    body: object,
    *,
    wordle_open: bool = False,
    tones: bool = False,
    lesson_active: bool = False,
    rounds: bool = False,
) -> UiClassification | None:
    """Validate a vendor payload; any deviation returns ``None``.

    ``wordle_open`` says the request asked the Wordle game question, ``tones`` the tone question (and offered the
    ``tone`` family), and ``lesson_active`` the lesson question, so those answers are required too. ``rounds`` says
    it offered the ``wordle_daily`` family and the game question's ``another`` choice.
    """
    if not isinstance(body, Mapping) or body.get("model") != JEV_MODEL:
        return None
    answers = body.get("answers")
    if not isinstance(answers, Mapping):
        return None
    parsed: dict[str, UiAnswer] = {}
    for name, options in QUESTION_OPTIONS.items():
        if name == "family":
            options = _family_options(tones=tones, rounds=rounds)
        answer = _parse_answer(answers.get(name), options)
        if answer is None:
            return None
        parsed[name] = answer
    if wordle_open:
        game = _parse_answer(answers.get("wordle_game"), WORDLE_ROUNDS_GAME_OPTIONS if rounds else WORDLE_GAME_OPTIONS)
        if game is None:
            return None
        parsed["wordle_game"] = game
    if tones:
        tone = _parse_answer(answers.get("tone"), TONE_OPTIONS)
        if tone is None:
            return None
        parsed["tone"] = tone
    if lesson_active:
        lesson = _parse_answer(answers.get("lesson"), LESSON_OPTIONS)
        if lesson is None:
            return None
        parsed["lesson"] = lesson
    return UiClassification(**parsed)


def _parse_answer(raw: object, options: tuple[str, ...]) -> UiAnswer | None:
    if not isinstance(raw, Mapping) or raw.get("type") != "choice":
        return None
    choice = raw.get("choice")
    if not isinstance(choice, str) or choice not in options:
        return None
    probabilities = raw.get("probabilities")
    value: object
    if isinstance(probabilities, Mapping):
        if any(key not in options for key in probabilities):
            return None
        value = probabilities.get(choice)
    else:
        value = raw.get("confidence")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
        return None
    return UiAnswer(choice=choice, probability=float(value))


_THEMES: Final[dict[str, Literal["light", "dark", "system"]]] = {
    "light": "light",
    "dark": "dark",
    "system": "system",
}
_GENDERS: Final[dict[str, Literal["male", "female"]]] = {"male": "male", "female": "female"}
# Memory mode by Jev is chat-scoped only; the account default stays exact-only ("turn memory off by default").
_MEMORY_MODES: Final[dict[str, Literal["off", "ask", "auto"] | None]] = {
    "off": "off",
    "ask": "ask",
    "auto": "auto",
    "default": None,
}
# Families answered by a detail question of the same name.
_DETAIL_FAMILIES: Final = ("theme", "captions", "speed", "voice", "memory_mode")
# Families whose action is asked about first: a false positive would end or reset the call, or mute a microphone
# that voice cannot unmute.
CALL_CONTROL_FAMILIES: Final[dict[str, EndCall | MuteMicrophone | NewConversation]] = {
    "end_call": EndCall(),
    "new_conversation": NewConversation(),
    "mute": MuteMicrophone(),
}
# Families a confident memory_op answer vetoes: the forced memory tool must answer "forget my job" instead.
_MEMORY_FAMILIES: Final = ("memory_panel", "memory_mode", "memory_undo")
# Families with no detail question: each opens a panel and changes nothing, so a confident family answer decides.
PANEL_FAMILIES: Final[dict[str, Action]] = {
    "help": ShowHelp(),
    "memory_panel": OpenMemoryExplorer(),
    "history": ShowConversationHistory(),
}


def _confident(answer: UiAnswer) -> bool:
    return answer.probability >= CONFIDENCE_THRESHOLD


def _memory_tool_wanted(memory_op: UiAnswer) -> bool:
    """True when Jev's memory answer would force a memory tool (the same thresholds the worker uses)."""
    threshold = FORCED_MEMORY_THRESHOLDS.get(memory_op.choice)
    return threshold is not None and memory_op.probability >= threshold


def memory_tool_wanted(result: UiClassification | None) -> bool:
    """True when this classification will make the worker force a memory tool (remember, forget or recall)."""
    return result is not None and _memory_tool_wanted(result.memory_op)


def memory_op_is_none(result: UiClassification | None) -> bool:
    """True when Jev is confident the turn is not about long-term memory at all."""
    return result is not None and result.memory_op.choice == "none" and _confident(result.memory_op)


def _detail_decision(family: str, detail: UiAnswer) -> UiDecision | None:
    if not _confident(detail):
        return None
    choice = detail.choice
    if family == "theme" and choice in _THEMES:
        return UiActionDecision(action=SetTheme(theme=_THEMES[choice]))
    if family == "captions" and choice in ("show", "hide"):
        return UiActionDecision(action=SetCaptionsVisible(visible=choice == "show"))
    if family == "speed" and choice in ("faster", "slower"):
        return UiActionDecision(action=AdjustSpeakingSpeed(delta=SPEED_STEP if choice == "faster" else -SPEED_STEP))
    if family == "voice" and choice in _GENDERS:
        return UiVoiceGenderDecision(gender=_GENDERS[choice])
    if family == "memory_mode" and choice in _MEMORY_MODES:
        return UiActionDecision(action=SetMemoryMode(mode=_MEMORY_MODES[choice], scope="chat"))
    return None


_TONE_CHOICES: Final[dict[str, Tone]] = {tone: tone for tone in TONES}


def _tone_decision(tone: UiAnswer | None) -> UiDecision | None:
    """A confident tone answer: set it (``default`` clears it), or refuse a negative one; anything else decides nothing."""
    if tone is None or not _confident(tone):
        return None
    if tone.choice == "unsupported":
        return UiToneRefusedDecision()
    if tone.choice == "default":
        return UiActionDecision(action=SetTone(tone=None))
    chosen = _TONE_CHOICES.get(tone.choice)
    return UiActionDecision(action=SetTone(tone=chosen)) if chosen is not None else None


def evaluate_ui_classification(result: UiClassification) -> UiDecision | None:
    """Walk the tree; ``None`` means fall through to the main model.

    Live evidence showed ``route`` is the weakest answer for polite requests
    ("Can you make it dark?"), so an action needs a confident family and detail
    that agree, and a route that is not a confident ``conversation``.  Only the
    compound clarification still requires a confident route.
    """
    route = result.route
    if result.family.choice in _MEMORY_FAMILIES and _memory_tool_wanted(result.memory_op):
        # "What do you know about me?" must reach recall and "stop remembering my job" forget: a command result, or
        # the one-change-at-a-time question, drops memory_op at the worker, so taking the turn here (even for a
        # compound request) would leave the request unanswered.
        return None
    if route.choice == "multiple_commands":
        return UiClarificationDecision() if _confident(route) else None
    if route.choice == "conversation" and _confident(route):
        return None
    if not _confident(result.family):
        return None
    family = result.family.choice
    if family == "wordle":
        # No detail question: a confident family answer is the whole decision.
        return UiWordleOpenDecision()
    if family == "wordle_daily":
        return UiWordleOpenDecision(daily=True)
    call_control = CALL_CONTROL_FAMILIES.get(family)
    if call_control is not None:
        return UiConfirmDecision(action=call_control)
    if family == "memory_undo":
        return UiMemoryUndoDecision()
    if family == "tone":
        return _tone_decision(result.tone)
    panel = PANEL_FAMILIES.get(family)
    if panel is not None:
        return UiActionDecision(action=panel)
    if family not in _DETAIL_FAMILIES:
        return None
    return _detail_decision(family, getattr(result, family))


def answer_decision(result: UiClassification | None) -> bool | None:
    """Jev's yes (``True``) or no (``False``) to an open question, or ``None`` when it is not a confident plain answer.

    A confident request for some setting, panel or call control is never also an answer ("yes, dark mode" to "End
    the call?"): the caller checks the family against the question it asked.
    """
    if result is None or not _confident(result.answer):
        return None
    return {"yes": True, "no": False}.get(result.answer.choice)


def memory_undo_heard(result: UiClassification | None) -> bool:
    """True when Jev confidently heard a request to take back a memory change (the undo family or a restore)."""
    if result is None:
        return False
    return (result.family.choice == "memory_undo" and _confident(result.family)) or (
        result.memory_op.choice == "restore" and _confident(result.memory_op)
    )


def answered_family(result: UiClassification | None) -> str | None:
    """The family Jev confidently heard in an answer, or ``None`` when it heard no specific request."""
    if result is None or result.family.choice == "none" or not _confident(result.family):
        return None
    return result.family.choice


_WORDLE_ACTIONS: Final[dict[str, Literal["reveal", "reset", "quit", "status", "history", "another"]]] = {
    "reveal": "reveal",
    "reset": "reset",
    "quit": "quit",
    "status": "status",
    "history": "history",
    "another": "another",
}


def evaluate_wordle_game(result: UiClassification) -> UiWordleGameDecision | None:
    """The game action a confident Wordle answer asks for, or ``None`` (no answer, a guess, other or unsure)."""
    game = result.wordle_game
    action = _WORDLE_ACTIONS.get(game.choice) if game is not None and _confident(game) else None
    return None if action is None else UiWordleGameDecision(action=action)


def lesson_stop_heard(result: UiClassification | None) -> bool:
    """Jev is confident the user asked to stop the active lesson."""
    lesson = None if result is None else result.lesson
    return lesson is not None and lesson.choice == "stop" and _confident(lesson)


def ui_decision_record(result: UiClassification, decision: UiDecision | None) -> dict[str, str | float]:
    """Jev's answers and the resulting decision for one turn, for a log line: choices and probabilities, never text."""
    family = result.family.choice
    record: dict[str, str | float] = {
        "route": result.route.choice,
        "route_p": round(result.route.probability, 3),
        "family": family,
        "family_p": round(result.family.probability, 3),
        "memory_op": result.memory_op.choice,
        "memory_op_p": round(result.memory_op.probability, 3),
        "answer": result.answer.choice,
        "answer_p": round(result.answer.probability, 3),
        "decision": "none"
        if decision is None
        else (decision.action.kind if isinstance(decision, (UiActionDecision, UiConfirmDecision)) else decision.kind),
    }
    if result.wordle_game is not None:
        record["wordle_game"] = result.wordle_game.choice
        record["wordle_game_p"] = round(result.wordle_game.probability, 3)
    if isinstance(decision, UiWordleGameDecision):
        record["decision"] = "wordle_" + decision.action
    if isinstance(decision, UiConfirmDecision):
        # The action was not applied: the application asked first.
        record["confirm"] = "asked"
    if family in _DETAIL_FAMILIES:
        detail: UiAnswer = getattr(result, family)
        record["detail"] = detail.choice
        record["detail_p"] = round(detail.probability, 3)
    if result.tone is not None:
        record["tone"] = result.tone.choice
        record["tone_p"] = round(result.tone.probability, 3)
    if result.lesson is not None:
        record["lesson"] = result.lesson.choice
        record["lesson_p"] = round(result.lesson.probability, 3)
    return record
