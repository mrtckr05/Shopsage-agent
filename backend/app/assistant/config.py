"""Assistant settings, read from environment variables (and .env in the project root)."""

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv

from ..db import ROOT

load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    provider: str          # "gemini" or "ollama"
    gemini_api_key: str | None
    gemini_model: str
    gemini_fallback_models: tuple[str, ...]  # tried in order when the main model is overloaded
    ollama_url: str
    ollama_model: str
    ollama_think: bool
    max_steps: int         # model calls per user message (tool rounds + final answer)
    temperature: float
    seed: int | None       # fixed sampling seed for more repeatable runs (evaluation)


@lru_cache
def get_settings() -> Settings:
    env = os.environ.get
    return Settings(
        provider=env("LLM_PROVIDER", "gemini").lower(),
        gemini_api_key=env("GEMINI_API_KEY") or env("GOOGLE_API_KEY"),
        gemini_model=env("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        gemini_fallback_models=tuple(
            m.strip() for m in env("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-2.5-flash").split(",") if m.strip()
        ),
        ollama_url=env("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        ollama_model=env("OLLAMA_MODEL", "qwen3:8b"),
        ollama_think=env("OLLAMA_THINK", "false").lower() == "true",
        max_steps=int(env("ASSISTANT_MAX_STEPS", "8")),
        temperature=float(env("ASSISTANT_TEMPERATURE", "0.2")),
        seed=int(env("ASSISTANT_SEED")) if env("ASSISTANT_SEED") else None,
    )
