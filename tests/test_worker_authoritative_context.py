import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from app.domain.context import prompt_sha256
from livekit.agents import llm
from main import SarjyAgent
from test_generation import request


@pytest.mark.parametrize("provider", ["openai_direct", "deepseek_direct"])
@pytest.mark.parametrize("denied", [False, True])
def test_worker_replaces_stale_history_and_reserves_for_the_provider(monkeypatch, denied, provider):
    observed, order = [], []

    class Provider:
        @asynccontextmanager
        async def chat(self, *, chat_ctx, **kwargs):
            observed.extend(item.text_content for item in chat_ctx.items)
            order.append("provider")

            async def chunks():
                if provider == "deepseek_direct":
                    from stream_completion import completion_state

                    state = completion_state.get()
                    if state is not None:
                        state.done, state.reason = True, "stop"
                yield llm.ChatChunk(id="r", delta=llm.ChoiceDelta(content="output"))

            yield chunks()

    monkeypatch.setattr(
        SarjyAgent, "session", property(lambda self: SimpleNamespace(current_speech=None, llm=Provider()))
    )

    async def run():
        def backend(http_request):
            if http_request.url.path.endswith("/reserve"):
                order.append("reserve")
                return httpx.Response(429 if denied else 200, json={})
            messages = [item.model_dump() for item in request().messages]
            return httpx.Response(
                200,
                json={
                    "turn_id": "turn",
                    "context": {
                        "model_request": request().model_dump(mode="json"),
                        "revision": 7,
                        "messages": messages,
                        "canonical_prompt_sha256": prompt_sha256(messages),
                    },
                },
            )

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": provider}, "max_output_tokens": 128}, "Rules")
            context = llm.ChatContext()
            context.add_message(role="assistant", content="Excluded stale city")
            context.add_message(role="user", content="Weather?")
            chunks = [chunk async for chunk in agent.llm_node(context, [], None)]
            assert chunks[0].delta.content == "output"
            for _ in range(5):
                await asyncio.sleep(0)
            # One reservation was sent for the model call whether or not it was refused.
            assert order.count("reserve") == 1
            if denied:
                # The refusal arrived after the model started; the next call raises it.
                with pytest.raises(httpx.HTTPStatusError):
                    await agent.reserve("openai" if provider == "openai_direct" else "deepseek")

    asyncio.run(run())
    assert observed == ["Protected rules", "Permitted memory: Tripoli; version 2", "Weather?"]
