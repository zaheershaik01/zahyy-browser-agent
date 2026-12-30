import asyncio

import httpx

from app.llm import LLMRouter, Provider


def _router(handler) -> LLMRouter:
    router = LLMRouter()
    router.providers = [
        Provider("gemini", "Gemini", "https://gemini.test", "k1", ["big", "lite"], ["big", "lite"]),
        Provider("groq", "Groq", "https://groq.test", "k2", ["fast"], ["fast"]),
    ]
    router._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return router


def _reply(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def test_falls_back_to_next_model_then_next_provider():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = __import__("json").loads(request.content)["model"]
        calls.append(model)
        if model == "big":
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        if model == "lite":
            return httpx.Response(429, headers={"retry-after": "20"}, json={"error": {"message": "quota"}})
        return _reply('{"ok": true}')

    router = _router(handler)
    events = []

    async def on_event(kind, detail):
        events.append((kind, detail))

    result = asyncio.run(router.chat([{"role": "user", "content": "hi json"}], json_mode=True, on_event=on_event))
    assert (result.provider, result.model) == ("Groq", "fast")
    assert calls == ["big", "lite", "fast"]
    assert [e[0] for e in events] == ["failover", "failover", "llm"]

    # The failed models now rest, so the next request goes straight to the healthy one.
    calls.clear()
    asyncio.run(router.chat([{"role": "user", "content": "again json"}], json_mode=True))
    assert calls == ["fast"]


def test_invalid_key_skips_whole_provider():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "gemini.test":
            return httpx.Response(401, json={"error": {"message": "bad key"}})
        return _reply("hello")

    result = asyncio.run(_router(handler).chat([{"role": "user", "content": "hi"}]))
    assert result.provider == "Groq"
    assert calls == ["gemini.test", "groq.test"]  # Gemini's second model was not tried.


def test_reasoning_tags_are_stripped():
    result = asyncio.run(_router(lambda r: _reply("<think>hmm</think>Answer")).chat([{"role": "user", "content": "q"}]))
    assert result.text == "Answer"


def test_resting_models_are_a_last_resort_but_daily_quota_is_skipped():
    calls = []
    state = {"round": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        model = __import__("json").loads(request.content)["model"]
        calls.append(model)
        if model == "big":
            return httpx.Response(429, json={"error": {"message": "quota", "details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}})
        if model == "lite" and state["round"] == 1:
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        if model == "fast" and state["round"] == 2:
            return httpx.Response(429, json={"error": {"message": "tokens per minute"}})
        return _reply("ok")

    router = _router(handler)
    asyncio.run(router.chat([{"role": "user", "content": "hi"}]))
    assert calls == ["big", "lite", "fast"]

    # Round 2: the only healthy model fails, so the briefly resting "lite" is retried,
    # while "big" (out of daily quota) is not.
    calls.clear()
    state["round"] = 2
    result = asyncio.run(router.chat([{"role": "user", "content": "again"}]))
    assert calls == ["fast", "lite"]
    assert result.model == "lite"
