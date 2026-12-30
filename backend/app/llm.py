"""LLM access with automatic failover across models and providers.

Gemini (Google AI Studio) is primary by default and Groq is the backup; PRIMARY_PROVIDER
swaps them. Both expose OpenAI-compatible chat endpoints, so one small client covers both.

Each provider has an ordered list of models. A model that fails (overloaded, rate limited,
retired, timed out, invalid JSON) is put on a cooldown and the next model is tried; when a
provider has no usable model left, the request moves to the other provider.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx

from .config import settings

log = logging.getLogger("llm")

DAILY_QUOTA_COOLDOWN = 3 * 3600.0  # Free daily quotas reset once a day.


@dataclass
class Provider:
    name: str
    label: str
    base_url: str
    api_key: str
    models: list[str]
    vision_models: list[str]
    extra_body: dict[str, Any] = field(default_factory=dict)
    cooldown_until: float = 0.0  # Whole provider (e.g. invalid key).
    model_cooldowns: dict[str, float] = field(default_factory=dict)
    model_failures: dict[str, int] = field(default_factory=dict)  # Consecutive, for backoff.
    last_error: str = ""
    last_model: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key) and bool(self.models)

    def model_ready(self, model: str) -> bool:
        return time.monotonic() >= self.model_cooldowns.get(model, 0.0)

    @property
    def available(self) -> bool:
        return (
            self.configured
            and time.monotonic() >= self.cooldown_until
            and any(self.model_ready(m) for m in self.models)
        )

    def candidates(self, vision: bool, include_resting: bool = False) -> list[str]:
        models = self.vision_models if vision else self.models
        return list(models) if include_resting else [m for m in models if self.model_ready(m)]


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str

    def json(self) -> dict[str, Any]:
        return parse_json(self.text)


class LLMError(RuntimeError):
    pass


class ProviderDown(Exception):
    """The provider itself is unusable (bad key), so skip its remaining models."""


# Called as on_event(kind, detail) so the UI can show which provider answered or failed.
EventHook = Callable[[str, dict[str, Any]], Awaitable[None]]


def strip_reasoning(text: str) -> str:
    """Some models (e.g. Qwen) prepend <think>...</think>; callers only want the answer."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def parse_json(text: str) -> dict[str, Any]:
    """Parse a JSON object from a model reply, tolerating code fences and surrounding prose."""
    cleaned = strip_reasoning(text)
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.S)
    if fenced:
        cleaned = fenced.group(1).strip()
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise
        value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("Model reply was JSON but not an object.")
    return value


def image_part(data: bytes, mime: str = "image/png") -> dict[str, Any]:
    encoded = base64.b64encode(data).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}


class LLMRouter:
    def __init__(self) -> None:
        gemini = Provider(
            name="gemini",
            label="Gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
            api_key=settings.google_api_key,
            models=settings.gemini_models,
            vision_models=settings.gemini_models,  # All Gemini models accept images.
            # Gemini 3 models "think" by default; low effort keeps agent steps fast.
            extra_body={"reasoning_effort": "low"},
        )
        groq = Provider(
            name="groq",
            label="Groq",
            base_url="https://api.groq.com/openai/v1",
            api_key=settings.groq_api_key,
            models=settings.groq_models,
            vision_models=[m for m in settings.groq_vision_models if m] or settings.groq_models[:1],
        )
        self.providers = [groq, gemini] if settings.primary_provider == "groq" else [gemini, groq]
        # A model slower than this is treated as overloaded; the next model is usually faster.
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10))

    def status(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        result = []
        for i, p in enumerate(self.providers):
            ready = [m for m in p.models if p.model_ready(m)]
            result.append(
                {
                    "name": p.name,
                    "label": p.label,
                    "role": "primary" if i == 0 else "backup",
                    "configured": p.configured,
                    "available": p.available,
                    "model": p.last_model or (ready[0] if ready else (p.models[0] if p.models else "")),
                    "models": [
                        {"id": m, "cooldown_seconds": max(0, round(p.model_cooldowns.get(m, 0) - now))} for m in p.models
                    ],
                    "vision_model": (p.candidates(vision=True) or p.vision_models or [""])[0],
                    "cooldown_seconds": max(0, round(min([p.model_cooldowns.get(m, 0) for m in p.models] or [0]) - now)),
                    "last_error": p.last_error,
                }
            )
        return result

    async def close(self) -> None:
        await self._client.aclose()

    async def _probe(self, provider: Provider, model: str) -> None:
        """Tiny request to see whether a model is responsive right now."""
        response: httpx.Response | None = None
        try:
            response = await self._client.post(
                f"{provider.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {provider.api_key}"},
                json={"model": model, "messages": [{"role": "user", "content": "Reply OK"}], "max_tokens": 5, **provider.extra_body},
                timeout=15,
            )
            healthy = response.status_code == 200
            reason = "" if healthy else f"HTTP {response.status_code}: {_error_message(response)}"
        except httpx.HTTPError as exc:
            healthy, reason = False, _describe(exc)
        if healthy:
            # A tiny ping can pass while real (large) requests still time out; a model that
            # failed real requests repeatedly waits out its backoff instead.
            if provider.model_failures.get(model, 0) < 2:
                provider.model_cooldowns.pop(model, None)
                provider.model_failures.pop(model, None)
        else:
            # Rest until the next health check (or longer, if real requests backed it off).
            rest = 600.0
            if response is not None and response.status_code == 429 and "perday" in response.text.lower().replace("_", ""):
                rest = DAILY_QUOTA_COOLDOWN
            provider.model_cooldowns[model] = max(provider.model_cooldowns.get(model, 0), time.monotonic() + rest)
            provider.last_error = f"{model}: {reason}"
            log.info("Health check: %s / %s unavailable (%s)", provider.label, model, reason)

    async def health_loop(self, interval: float = 300) -> None:
        """Keep the primary provider's model list current so requests skip unhealthy models.

        Startup probes every primary model; later rounds only re-check resting models. The
        backup provider is not probed, to save its (small) daily request quota.
        """
        primary = next((p for p in self.providers if p.configured), None)
        if not primary:
            return
        targets = list(primary.models)
        while True:
            await asyncio.gather(*(self._probe(primary, m) for m in targets), return_exceptions=True)
            await asyncio.sleep(interval)
            targets = [m for m in primary.models if not primary.model_ready(m)]

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
        vision: bool = False,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        on_event: EventHook | None = None,
    ) -> LLMResult:
        configured = [p for p in self.providers if p.configured]
        if not configured:
            raise LLMError("No AI provider is configured. Set GOOGLE_API_KEY (or GEMINI_API_KEY) and/or GROQ_API_KEY.")

        ordered = [p for p in configured if time.monotonic() >= p.cooldown_until] or configured
        # Healthy models across all providers first. Models resting after a brief problem (overload,
        # bad reply) are a last resort, soonest-ready first; models out of daily quota are skipped.
        healthy = [(p, m) for p in ordered for m in p.candidates(vision)]
        now = time.monotonic()
        resting = sorted(
            (
                (p, m)
                for p in ordered
                for m in p.candidates(vision, include_resting=True)
                if (p, m) not in healthy and p.model_cooldowns.get(m, 0) - now < 3600
            ),
            key=lambda pm: pm[0].model_cooldowns.get(pm[1], 0),
        )
        attempts = healthy + resting
        errors: list[str] = []

        for index, (provider, model) in enumerate(attempts):
            if errors and time.monotonic() < provider.cooldown_until:
                continue  # Provider was disabled earlier in this same request.
            try:
                text = await self._request(provider, model, messages, json_mode, temperature, max_tokens)
                if json_mode:
                    parse_json(text)  # Invalid JSON counts as a model failure.
                else:
                    text = strip_reasoning(text)
                provider.last_error = ""
                provider.last_model = model
                provider.model_failures.pop(model, None)
                if on_event:
                    await on_event("llm", {"provider": provider.label, "model": model})
                return LLMResult(text=text, provider=provider.label, model=model)
            except Exception as exc:  # noqa: BLE001 - every failure triggers failover.
                reason = _describe(exc)
                provider.last_error = f"{model}: {reason}"
                if isinstance(exc, ProviderDown):
                    provider.cooldown_until = time.monotonic() + 300
                else:
                    # A model that keeps failing rests longer each time (x2, capped at 30 min).
                    failures = provider.model_failures.get(model, 0) + 1
                    provider.model_failures[model] = failures
                    base = _cooldown_for(exc)
                    backoff = base if base >= DAILY_QUOTA_COOLDOWN else min(1800.0, base * 2 ** (failures - 1))
                    provider.model_cooldowns[model] = time.monotonic() + backoff
                errors.append(f"{provider.label}/{model}: {reason}")
                log.warning("%s / %s failed: %s", provider.label, model, reason)
                upcoming = next(
                    ((p, m) for p, m in attempts[index + 1 :] if time.monotonic() >= p.cooldown_until), None
                )
                if on_event and upcoming:
                    await on_event(
                        "failover",
                        {
                            "from": f"{provider.label} ({model})",
                            "to": f"{upcoming[0].label} ({upcoming[1]})",
                            "reason": reason,
                        },
                    )

        raise LLMError("All AI providers failed. " + " | ".join(errors[-4:]))

    async def _request(
        self,
        provider: Provider,
        model: str,
        messages: list[dict[str, Any]],
        json_mode: bool,
        temperature: float,
        max_tokens: int,
    ) -> str:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            **provider.extra_body,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        response = await self._client.post(
            f"{provider.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {provider.api_key}"},
            json=body,
        )
        if response.status_code in (401, 403):
            raise ProviderDown(f"HTTP {response.status_code}: invalid or unauthorized API key")
        if response.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {response.status_code}: {_error_message(response)}",
                request=response.request,
                response=response,
            )
        data = response.json()
        content = data["choices"][0]["message"].get("content") or ""
        if not content.strip():
            raise LLMError("Empty response")
        return content


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, list):
            body = body[0]
        return str(body.get("error", {}).get("message", body))[:200]
    except Exception:  # noqa: BLE001
        return response.text[:200]


def _describe(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return str(exc).split("\n")[0][:220]
    if isinstance(exc, httpx.TimeoutException):
        return "Request timed out"
    if isinstance(exc, (json.JSONDecodeError, ValueError)):
        return "Returned invalid JSON"
    return f"{type(exc).__name__}: {exc}"[:220]


def _cooldown_for(exc: Exception) -> float:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 429:
            if "perday" in exc.response.text.lower().replace("_", ""):
                return DAILY_QUOTA_COOLDOWN  # Daily free quota used up: no point retrying for hours.
            retry_after = exc.response.headers.get("retry-after", "")
            try:
                return min(300.0, max(10.0, float(retry_after)))
            except ValueError:
                return 60.0
        if status == 404 or (status == 400 and "model" in str(exc).lower() and "json" not in str(exc).lower()):
            return 6 * 3600.0  # Model retired or not available to this key: re-check a few times a day.
        if status == 400:
            return 15.0  # Usually this one request (e.g. Groq's json_validate_failed).
        if status >= 500:
            return 180.0  # Overloaded ("high demand"): skip it for a few minutes.
        return 30.0
    if isinstance(exc, httpx.TimeoutException):
        return 180.0
    return 15.0  # Invalid JSON / empty reply: brief pause, likely transient.


llm = LLMRouter()
