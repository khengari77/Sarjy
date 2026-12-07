"""A voice changed during a call speaks from the next reply (#112, owner 3 Dec).

The provider boundary is mocked: no synthesis request is made. Each case drives the worker's real ``compile`` path
(or its command path) and inspects what the Deepgram plugin would be told and what the browser would receive.
"""

import asyncio
from types import SimpleNamespace

import httpx
from main import SarjyAgent
from provider_factory import DeepgramVoiceController, built_voice_id

THALIA = "aura-2-thalia-en"
ZEUS = "aura-2-zeus-en"


class RecordingTTS:
    """Stands in for the Deepgram plugin and records update_options calls."""

    def __init__(self):
        self.updates = []

    def update_options(self, **kwargs):
        self.updates.append(kwargs)


def run_turns(*settings_per_turn, started_with=THALIA, server=None):
    """Compile one turn per settings dict; return the TTS updates and what was published to the browser.

    ``server`` is the snapshot's server app state (the API's effective ``saved_voice_id``), when a case needs it.
    """
    turns = iter(settings_per_turn)

    def backend(request):
        assert request.url.path == "/internal/agent/turn/start"
        context = {"model_request": {"settings": next(turns)}}
        if server is not None:
            context["app_state"] = {"server": server}
        return httpx.Response(200, json={"turn_id": "turn-1", "context": context})

    published = []

    async def publish(payload):
        published.append(payload)

    async def run():
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            pipeline = {
                "llm": {"provider": "deepseek_direct"},
                "tts": {"provider": "deepgram_direct", "voice_id": started_with},
            }
            agent = SarjyAgent(client, pipeline, instructions="test", publish=publish)
            tts = RecordingTTS()
            agent._activity = SimpleNamespace(session=SimpleNamespace(tts=tts))
            for index, _ in enumerate(settings_per_turn):
                await agent.compile(SimpleNamespace(id=f"message-{index}", text_content="hello"))
            return tts.updates, published

    return asyncio.run(run())


def test_a_saved_voice_switches_the_live_voice_at_the_next_reply_and_is_confirmed_to_the_browser():
    updates, published = run_turns({"approved_voice_id": ZEUS})
    assert updates == [{"model": ZEUS}]
    assert published == [{"active_voice_id": ZEUS}]


def test_the_voice_already_speaking_is_not_sent_again():
    updates, published = run_turns({"approved_voice_id": THALIA}, {"approved_voice_id": THALIA})
    assert updates == []
    assert published == []


def test_a_switch_happens_once_however_many_turns_follow():
    updates, published = run_turns(
        {"approved_voice_id": ZEUS}, {"approved_voice_id": ZEUS}, {"approved_voice_id": ZEUS}
    )
    assert updates == [{"model": ZEUS}]
    assert published == [{"active_voice_id": ZEUS}]


def test_an_unknown_or_missing_voice_keeps_the_current_voice():
    updates, published = run_turns({"approved_voice_id": "not-a-voice"}, {"approved_voice_id": None}, {})
    assert updates == []
    assert published == []


def test_the_pace_still_applies_after_a_switch():
    updates, _ = run_turns({"approved_voice_id": ZEUS, "speaking_speed": 1.1})
    assert updates == [{"model": ZEUS}, {"speed": 1.1}]


def test_a_voice_command_switches_before_its_confirmation_is_spoken():
    published = []

    async def publish(payload):
        published.append(payload)

    async def run():
        async with httpx.AsyncClient(base_url="http://test") as client:
            pipeline = {
                "llm": {"provider": "deepseek_direct"},
                "tts": {"provider": "deepgram_direct", "voice_id": THALIA},
            }
            agent = SarjyAgent(client, pipeline, instructions="test", publish=publish)
            tts = RecordingTTS()
            agent._activity = SimpleNamespace(session=SimpleNamespace(tts=tts))
            command = {
                "request_id": "cmd-1",
                "kind": "executed",
                "action": "SelectApprovedVoice",
                "settings": {"approved_voice_id": ZEUS, "revision": 2},
                "spoken": "Voice set to Zeus.",
            }
            spoken = await agent._command_speech(command, "turn-1")
            return spoken, tts.updates

    spoken, updates = asyncio.run(run())
    assert spoken == "Voice set to Zeus."
    assert updates == [{"model": ZEUS}]
    # The command result first (the UI saves the choice), then the worker's confirmation that it is speaking.
    assert published[-1] == {"active_voice_id": ZEUS}


def test_the_controller_starts_from_the_voice_the_tts_was_built_with():
    assert built_voice_id({"tts": {"provider": "deepgram_direct", "voice_id": ZEUS}}) == ZEUS
    # An unknown configured voice was replaced by the default when the TTS was built.
    assert built_voice_id({"tts": {"provider": "deepgram_direct", "voice_id": "nope"}}) == THALIA
    controller = DeepgramVoiceController(THALIA)
    tts = RecordingTTS()
    assert controller.apply(tts, ZEUS) == ZEUS
    assert controller.apply(tts, ZEUS) == ZEUS
    assert tts.updates == [{"model": ZEUS}]


def test_choosing_the_server_default_voice_mid_call_switches_to_it():
    # "Server default voice" saves no voice; the API sends the effective one in the server app state.
    updates, published = run_turns({"approved_voice_id": None}, started_with=ZEUS, server={"saved_voice_id": THALIA})
    assert updates == [{"model": THALIA}]
    assert published == [{"active_voice_id": THALIA}]
