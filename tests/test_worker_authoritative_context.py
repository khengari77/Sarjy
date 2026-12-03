import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
from app.domain.context import prompt_sha256
from livekit.agents import llm
from main import SarjyAgent
from test_generation import request


def test_worker_replaces_stale_history_and_sends_no_model_reservation(monkeypatch):
    observed, order = [], []

    class Provider:
        @asynccontextmanager
        async def chat(self, *, chat_ctx, **kwargs):
            observed.extend(item.text_content for item in chat_ctx.items)
            order.append("provider")

            async def chunks():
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
                return httpx.Response(200, json={})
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
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}, "max_output_tokens": 128}, "Rules")
            context = llm.ChatContext()
            context.add_message(role="assistant", content="Excluded stale city")
            context.add_message(role="user", content="Weather?")
            chunks = [chunk async for chunk in agent.llm_node(context, [], None)]
            assert chunks[0].delta.content == "output"
            for _ in range(5):
                await asyncio.sleep(0)
            # The model's spend is counted by the API from the turn's usage: no reservation is sent.
            assert order == ["provider"]

    asyncio.run(run())
    assert observed == ["Protected rules", "Permitted memory: Tripoli; version 2", "Weather?"]
