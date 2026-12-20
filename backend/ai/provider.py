"""AI providers for the cleaning, scenario and drafting stages.

Supports four provider modes selected via the ``AI_PROVIDER`` environment
variable (loaded from ``.env`` by :mod:`backend.config`):

  * ``openai`` — OpenAI Chat Completions (needs ``OPENAI_API_KEY`` or ``OPENAI_KEY``)
  * ``gemini`` — Google Gemini generateContent (needs ``GEMINI_API_KEY`` or ``GEMINI_KEY``)
  * ``local``  — offline deterministic provider (default; no key, no network)
  * ``none``   — disable AI entirely (same as local for callers)

AI is used ONLY for:
  1. Cleaning / structuring raw text into the unified JSON schema.
  2. Inferring an asset inventory from a natural-language scenario.
  3. Drafting tailored policy text.

AI NEVER calculates risk scores, probabilities, financial math, or compliance
scores — those are always deterministic Python (see ``backend/risk_engine``).

Every provider exposes ``generate(system, user, *, json_mode=False) -> str``.
``supports_llm`` is True only for providers that can actually call a model; the
cleaner and scenario engine fall back to deterministic logic whenever the LLM
is unavailable or fails.
"""
from __future__ import annotations

import json
import os

from .. import config


class BaseProvider:
    name = "base"
    model = ""
    supports_llm = False

    def generate(self, system: str, user: str, *, json_mode: bool = False) -> str:  # pragma: no cover
        raise NotImplementedError


class DeterministicProvider(BaseProvider):
    """Offline provider: no network, no model. Signals the caller to use the
    deterministic cleaner/drafter instead."""

    name = "local"
    model = ""
    supports_llm = False


class OpenAIProvider(BaseProvider):
    name = "openai"
    supports_llm = True

    def __init__(self, api_key: str, model: str = "gpt-4o-mini",
                 base_url: str | None = None):
        self.api_key = api_key
        self.model = model
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")

    def generate(self, system: str, user: str, *, json_mode: bool = False) -> str:
        import httpx

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=config.AI_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected OpenAI response shape: {exc}") from exc


class GeminiProvider(BaseProvider):
    name = "gemini"
    supports_llm = True

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash"):
        self.api_key = api_key
        self.model = model

    def generate(self, system: str, user: str, *, json_mode: bool = False) -> str:
        import httpx

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        generation_config = {"temperature": 0.2}
        if json_mode:
            generation_config["responseMimeType"] = "application/json"
        resp = httpx.post(
            url,
            headers={"Content-Type": "application/json"},
            json={
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [{"parts": [{"text": user}]}],
                "generationConfig": generation_config,
            },
            timeout=config.AI_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected Gemini response shape: {exc}") from exc


def _openai_key() -> str:
    return (os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_KEY") or "").strip()


def _gemini_key() -> str:
    return (os.getenv("GEMINI_API_KEY") or os.getenv("GEMINI_KEY") or "").strip()


def _openai_model() -> str:
    return (config.AI_MODEL or os.getenv("OPENAI_MODEL", "gpt-4o-mini")).strip()


def _gemini_model() -> str:
    return (config.AI_MODEL or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")).strip()


def get_provider(name: str | None = None) -> BaseProvider:
    """Return the configured provider, or a deterministic fallback.

    If a remote provider is configured but its API key is missing, we fall back
    to the offline deterministic provider so the pipeline always works.
    """
    name = (name or config.AI_PROVIDER or "local").strip().lower()
    if name == "openai":
        key = _openai_key()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        # A custom OpenAI-compatible endpoint may not require a key (e.g. Ollama).
        if key or base_url:
            return OpenAIProvider(key or "not-needed", _openai_model(), base_url)
        return DeterministicProvider()
    if name in ("gemini", "google"):
        key = _gemini_key()
        if key:
            return GeminiProvider(key, _gemini_model())
        return DeterministicProvider()
    return DeterministicProvider()


def get_scenario_provider() -> BaseProvider:
    """Provider used by the scenario-intake feature.

    ``AI_SCENARIO_PROVIDER=auto`` (default) picks the first configured remote
    provider, then falls back to the offline heuristic. This lets the feature
    work out of the box when a key is present in ``.env`` without changing the
    global cleaning provider.
    """
    choice = (config.AI_SCENARIO_PROVIDER or "auto").strip().lower()
    if choice in ("local", "none", "off"):
        return DeterministicProvider()
    if choice in ("openai", "gemini", "google"):
        return get_provider(choice)
    # auto: prefer Gemini, then OpenAI, then offline.
    for candidate in ("gemini", "openai"):
        provider = get_provider(candidate)
        if provider.supports_llm:
            return provider
    return DeterministicProvider()


def provider_status(name: str | None = None) -> dict:
    """Describe a provider without making a network call (for the UI badge)."""
    provider = get_provider(name)
    configured = provider.supports_llm
    if name is None:
        requested = config.AI_PROVIDER
    else:
        requested = (name or "").strip().lower()
    return {
        "name": provider.name,
        "requested": requested,
        "model": provider.model,
        "configured": configured,
        "supports_llm": provider.supports_llm,
        "mode": "llm" if configured else "offline",
    }


def scenario_provider_status() -> dict:
    provider = get_scenario_provider()
    return {
        "name": provider.name,
        "model": provider.model,
        "configured": provider.supports_llm,
        "supports_llm": provider.supports_llm,
        "mode": "llm" if provider.supports_llm else "offline",
        "requested": config.AI_SCENARIO_PROVIDER,
    }


def available_providers() -> dict:
    """Which remote providers have credentials configured."""
    return {
        "openai": bool(_openai_key() or os.getenv("OPENAI_BASE_URL", "").strip()),
        "gemini": bool(_gemini_key()),
    }


def extract_json(text: str):
    """Best-effort extraction of a JSON object from an LLM response."""
    if not text:
        return None
    text = str(text).strip()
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
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                chunk = text[start:i + 1]
                try:
                    return json.loads(chunk)
                except json.JSONDecodeError:
                    return None
    return None
