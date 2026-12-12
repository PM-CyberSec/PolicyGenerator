"""AI providers for the cleaning and drafting stages.

Supports three providers selected via the ``AI_PROVIDER`` environment variable:

  * ``openai`` — OpenAI Chat Completions (needs ``OPENAI_API_KEY``)
  * ``gemini`` — Google Gemini generateContent (needs ``GEMINI_API_KEY``)
  * ``local``  — offline deterministic provider (default; no key, no network)

AI is used ONLY for:
  1. Cleaning / structuring raw text into the unified JSON schema.
  2. Drafting tailored policy text.

AI NEVER calculates risk scores, probabilities, financial math, or compliance
scores — those are always deterministic Python (see ``backend/risk_engine``).

Every provider exposes ``generate(system, user) -> str``. ``supports_llm`` is
True only for providers that can actually call a model; the cleaner falls back
to the deterministic parser whenever the LLM is unavailable or fails.
"""
from __future__ import annotations

import json
import os

from .. import config


class BaseProvider:
    name = "base"
    supports_llm = False

    def generate(self, system: str, user: str) -> str:  # pragma: no cover
        raise NotImplementedError


class DeterministicProvider(BaseProvider):
    """Offline provider: no network, no model. Signals the caller to use the
    deterministic cleaner/drafter instead."""

    name = "local"
    supports_llm = False


class OpenAIProvider(BaseProvider):
    name = "openai"
    supports_llm = True

    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        self.api_key = api_key
        self.model = model

    def generate(self, system: str, user: str) -> str:
        import httpx
        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.2,
            },
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


class GeminiProvider(BaseProvider):
    name = "gemini"
    supports_llm = True

    def __init__(self, api_key: str, model: str = "gemini-1.5-flash"):
        self.api_key = api_key
        self.model = model

    def generate(self, system: str, user: str) -> str:
        import httpx
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        resp = httpx.post(
            url,
            headers={"Content-Type": "application/json"},
            json={
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [{"parts": [{"text": user}]}],
                "generationConfig": {"temperature": 0.2},
            },
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]


def get_provider() -> BaseProvider:
    """Return the configured provider, or a deterministic fallback.

    If a remote provider is configured but its API key is missing, we fall back
    to the offline deterministic provider so the pipeline always works.
    """
    name = (config.AI_PROVIDER or "local").lower()
    if name == "openai":
        key = os.getenv("OPENAI_API_KEY")
        if key:
            return OpenAIProvider(key, os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
        return DeterministicProvider()
    if name in ("gemini", "google"):
        key = os.getenv("GEMINI_API_KEY")
        if key:
            return GeminiProvider(key, os.getenv("GEMINI_MODEL", "gemini-1.5-flash"))
        return DeterministicProvider()
    return DeterministicProvider()


def extract_json(text: str):
    """Best-effort extraction of a JSON object from an LLM response."""
    if not text:
        return None
    text = text.strip()
    # Strip markdown code fences.
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    # Find the first balanced {...} block.
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                chunk = text[start:i + 1]
                try:
                    return json.loads(chunk)
                except json.JSONDecodeError:
                    return None
    return None