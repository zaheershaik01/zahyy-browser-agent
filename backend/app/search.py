"""Live web search so answers come from the internet, not only from model training data.

Order: Tavily (if TAVILY_API_KEY), SearXNG (if SEARXNG_URL, open source meta-search),
then DuckDuckGo/Bing through the keyless `ddgs` library.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from .config import settings

log = logging.getLogger("search")


async def web_search(query: str, max_results: int = 6) -> tuple[str, list[dict]]:
    """Return (engine_name, results) where each result has title, url and snippet."""
    engines = []
    if settings.tavily_api_key:
        engines.append(("Tavily", _tavily))
    if settings.searxng_url:
        engines.append(("SearXNG", _searxng))
    engines.append(("DuckDuckGo", _ddgs))

    errors = []
    for name, engine in engines:
        try:
            results = [r for r in await engine(query, max_results) if r["url"].startswith("http")]
            if results:
                return name, results[:max_results]
            errors.append(f"{name}: no results")
        except Exception as exc:  # noqa: BLE001
            log.warning("Search engine %s failed: %s", name, exc)
            errors.append(f"{name}: {exc}")
    raise RuntimeError("Web search failed. " + "; ".join(errors))


async def _tavily(query: str, max_results: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            "https://api.tavily.com/search",
            json={"api_key": settings.tavily_api_key, "query": query, "max_results": max_results},
        )
        response.raise_for_status()
        return [
            {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
            for r in response.json().get("results", [])
        ]


async def _searxng(query: str, max_results: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            settings.searxng_url.rstrip("/") + "/search", params={"q": query, "format": "json"}
        )
        response.raise_for_status()
        return [
            {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
            for r in response.json().get("results", [])[:max_results]
        ]


# Individual engines rate-limit or return nothing intermittently, so try several in turn.
DDGS_BACKENDS = ["auto", "bing", "google", "yahoo", "yandex", "duckduckgo", "brave"]


async def _ddgs(query: str, max_results: int) -> list[dict]:
    def run() -> list[dict]:
        from ddgs import DDGS

        for backend in DDGS_BACKENDS:
            try:
                raw = DDGS(timeout=10).text(query, max_results=max_results + 4, backend=backend)
            except Exception as exc:  # noqa: BLE001
                log.info("ddgs backend %s failed: %s", backend, exc)
                continue
            # Some engines return redirect paths instead of real URLs; only keep absolute links.
            results = [
                {"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")}
                for r in raw
                if str(r.get("href", "")).startswith("http")
            ]
            if results:
                return results
        return []

    return await asyncio.to_thread(run)
