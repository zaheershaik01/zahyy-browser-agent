"""Runtime settings, read once from environment variables (and an optional .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip().strip('"').strip("'")


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _list(name: str, default: str) -> list[str]:
    return [item.strip() for item in _env(name, default).split(",") if item.strip()]


def _bool(name: str, default: bool) -> bool:
    value = _env(name, str(default)).lower()
    return value in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # Which provider is tried first. Gemini is the default: its free tier allows far more
    # tokens per minute than Groq's (8K TPM / 100 requests per day per model at the time of
    # writing), and one agent step is ~3-5K tokens.
    primary_provider: str = field(default_factory=lambda: _env("PRIMARY_PROVIDER", "gemini").lower())

    # Google AI Studio (Gemini, via its OpenAI-compatible endpoint). Models are tried in order;
    # an overloaded model is skipped for a few minutes and the next one is used.
    google_api_key: str = field(default_factory=lambda: _env("GOOGLE_API_KEY") or _env("GEMINI_API_KEY"))
    gemini_models: list[str] = field(
        default_factory=lambda: _list(
            "GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite"
        )
    )

    # Groq (OpenAI-compatible API). Very fast, low free-tier token limits.
    groq_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY"))
    groq_models: list[str] = field(default_factory=lambda: _list("GROQ_MODELS", "qwen/qwen3.8-27b,openai/gpt-oss-120b"))
    # Groq models that accept images (others are skipped for vision requests).
    groq_vision_models: list[str] = field(default_factory=lambda: _list("GROQ_VISION_MODELS", "qwen/qwen3.8-27b"))

    # Optional search providers. DuckDuckGo/Bing via `ddgs` is used when neither is set.
    tavily_api_key: str = field(default_factory=lambda: _env("TAVILY_API_KEY"))
    searxng_url: str = field(default_factory=lambda: _env("SEARXNG_URL"))

    # Agent and browser limits.
    max_steps: int = field(default_factory=lambda: _int("AGENT_MAX_STEPS", 30))
    headless: bool = field(default_factory=lambda: _bool("BROWSER_HEADLESS", True))
    # LOW_MEMORY=true fits 512 MB hosts (Render/Koyeb free): one browser session, leaner Chromium,
    # no fonts/video in the agent's browser, and OCR models loaded only while a document is read.
    low_memory: bool = field(default_factory=lambda: _bool("LOW_MEMORY", False))
    max_sessions: int = field(default_factory=lambda: _int("MAX_BROWSER_SESSIONS", 1 if _bool("LOW_MEMORY", False) else 4))
    session_idle_seconds: int = field(default_factory=lambda: _int("SESSION_IDLE_SECONDS", 900))
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 15))

    # Deployment protection. When set, every API/WebSocket call must send this key.
    access_key: str = field(default_factory=lambda: _env("APP_ACCESS_KEY"))
    allow_private_network: bool = field(default_factory=lambda: _bool("ALLOW_PRIVATE_NETWORK", False))
    # Public demos: protect the free AI quota and stop the agent submitting forms without the user's OK.
    daily_tasks_per_visitor: int = field(default_factory=lambda: _int("DAILY_TASKS_PER_VISITOR", 40))  # 0 = no limit
    max_connections_per_visitor: int = field(default_factory=lambda: _int("MAX_CONNECTIONS_PER_VISITOR", 3))
    force_approval: bool = field(default_factory=lambda: _bool("FORCE_APPROVAL", False))
    cors_origins: list[str] = field(
        default_factory=lambda: [o.strip() for o in _env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
    )

    # How the agent's own browser reaches this server (for the built-in /demo practice form).
    self_origin: str = field(
        default_factory=lambda: _env("SELF_ORIGIN", f"http://127.0.0.1:{_env('PORT', '8765')}").rstrip("/")
    )

    frontend_dist: Path = field(default_factory=lambda: ROOT_DIR / "frontend" / "dist")


settings = Settings()
