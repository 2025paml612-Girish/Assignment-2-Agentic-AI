"""Optional LLM adapter.

The agent works fully offline with deterministic rules (default LLM_PROVIDER=none).
If LLM_PROVIDER=openai or anthropic and the matching API key is set, the LLM is used for
two narrow jobs only: (1) understanding the complaint, (2) rewriting a weak retrieval query.
The LLM never decides refunds and never writes policy text: decisions come from the
policy engine, replies come from templates with citations. Any LLM failure falls back to rules.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from .config import get_settings

_DEFAULT_MODELS = {"openai": "gpt-4o-mini", "anthropic": "claude-haiku-4-5"}


def llm_enabled() -> bool:
    s = get_settings()
    if s.llm_provider == "openai":
        return bool(os.environ.get("OPENAI_API_KEY"))
    if s.llm_provider == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    return False


def complete_json(system: str, user: str, timeout: float = 20.0) -> dict[str, Any] | None:
    """Ask the configured LLM for a JSON object. Returns None on any problem."""
    if not llm_enabled():
        return None
    s = get_settings()
    model = s.llm_model or _DEFAULT_MODELS[s.llm_provider]
    try:
        if s.llm_provider == "openai":
            r = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                json={"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=timeout,
            )
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"]
        else:
            r = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                json={"model": model, "max_tokens": 300, "temperature": 0, "system": system,
                      "messages": [{"role": "user", "content": user}]},
                timeout=timeout,
            )
            r.raise_for_status()
            text = "".join(b.get("text", "") for b in r.json()["content"])
        match = re.search(r"\{.*\}", text, re.S)
        return json.loads(match.group(0)) if match else None
    except Exception:  # network, auth, parsing: fall back to rules
        return None
