"""Optional LLM adapter: none | ollama (local) | openai | anthropic.

The agent works fully offline with deterministic rules (default LLM_PROVIDER=none).
When a provider is configured, the LLM is used for two narrow jobs only:
  (1) understanding the complaint (intent, order id, reason), and
  (2) rewriting a weak retrieval query (second rewrite attempt).
The LLM never decides refunds, never sets amounts and never writes policy text: decisions come
from the policy engine, replies from templates with citations. Any LLM failure (server down,
model not pulled, timeout, bad JSON) falls back to the rule-based path, and the reason is kept
in last_error() so the CLI and the audit log can show it.

Ollama runs the model on your own machine (http://localhost:11434 by default), so no API key
is needed and customer messages never leave the laptop.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx

from .config import get_settings

DEFAULT_MODELS = {"ollama": "llama3.2", "openai": "gpt-4o-mini", "anthropic": "claude-haiku-5-5"}
PROVIDERS = ("none", "ollama", "openai", "anthropic")

_last_error: str | None = None
# Ollama health is probed once and cached, so a stopped server costs ~2 s once, not on every message.
_ollama_health: dict[str, Any] = {"checked_at": 0.0, "ok": False, "detail": "", "models": []}
_HEALTH_TTL_S = 60.0


def _set_error(msg: str | None) -> None:
    global _last_error
    _last_error = msg


def last_error() -> str | None:
    """Why the most recent LLM call fell back to rules (None if it succeeded)."""
    return _last_error


def provider() -> str:
    p = get_settings().llm_provider
    return p if p in PROVIDERS else "none"


def model_name() -> str:
    s = get_settings()
    return s.llm_model or DEFAULT_MODELS.get(provider(), "")


def describe() -> str:
    """Short label used in traces, e.g. 'ollama/llama3.2'."""
    return "none" if provider() == "none" else f"{provider()}/{model_name()}"


# --------------------------------------------------------------------------- Ollama
def _model_matches(wanted: str, available: list[str]) -> bool:
    """'llama3.2' matches 'llama3.2:latest'; 'qwen2.5:3b' must match exactly."""
    base = wanted if ":" in wanted else wanted + ":latest"
    return wanted in available or base in available


def ollama_health(force: bool = False) -> dict[str, Any]:
    """Is the Ollama server reachable and is the configured model pulled? (cached for 60 s)"""
    now = time.time()
    if not force and now - _ollama_health["checked_at"] < _HEALTH_TTL_S:
        return _ollama_health
    base = get_settings().ollama_base_url.rstrip("/")
    result: dict[str, Any] = {"checked_at": now, "ok": False, "detail": "", "models": []}
    try:
        r = httpx.get(f"{base}/api/tags", timeout=2.0)
        r.raise_for_status()
        models = [m.get("name") or m.get("model", "") for m in r.json().get("models", [])]
        result["models"] = models
        if _model_matches(model_name(), models):
            result["ok"], result["detail"] = True, f"Ollama reachable at {base}, model {model_name()} available"
        else:
            result["detail"] = (f"Ollama reachable at {base} but model '{model_name()}' is not pulled. "
                                f"Run: ollama pull {model_name()}")
    except Exception as exc:
        result["detail"] = f"Ollama not reachable at {base} ({type(exc).__name__}). Start it with: ollama serve"
    _ollama_health.update(result)
    return _ollama_health


def _ollama_chat(system: str, user: str, schema: dict[str, Any] | None, timeout: float) -> str:
    s = get_settings()
    body: dict[str, Any] = {
        "model": model_name(),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "format": schema or "json",  # JSON Schema = structured output; "json" = any JSON object
        "options": {"temperature": 0, "seed": 7},
        "keep_alive": s.ollama_keep_alive,
    }
    r = httpx.post(f"{s.ollama_base_url.rstrip('/')}/api/chat", json=body, timeout=timeout)
    r.raise_for_status()
    return r.json()["message"]["content"]


# --------------------------------------------------------------------------- public API
def llm_enabled() -> bool:
    p = provider()
    if p == "openai":
        return bool(os.environ.get("OPENAI_API_KEY"))
    if p == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    if p == "ollama":
        health = ollama_health()
        if not health["ok"]:
            _set_error(health["detail"])
        return bool(health["ok"])
    return False


def complete_json(system: str, user: str, schema: dict[str, Any] | None = None,
                  timeout: float | None = None) -> dict[str, Any] | None:
    """Ask the configured LLM for a JSON object. Returns None (and records last_error) on any problem."""
    if not llm_enabled():
        if provider() == "none":
            _set_error(None)
        elif provider() in ("openai", "anthropic"):
            _set_error(f"{provider().upper()}_API_KEY is not set")
        return None
    s = get_settings()
    timeout = timeout or s.llm_timeout_s
    p = provider()
    try:
        if p == "ollama":
            text = _ollama_chat(system, user, schema, timeout)
        elif p == "openai":
            r = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                json={"model": model_name(), "temperature": 0, "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=timeout,
            )
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"]
        else:  # anthropic
            r = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                json={"model": model_name(), "max_tokens": 300, "temperature": 0, "system": system,
                      "messages": [{"role": "user", "content": user}]},
                timeout=timeout,
            )
            r.raise_for_status()
            text = "".join(b.get("text", "") for b in r.json()["content"])
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            _set_error(f"{describe()} returned no JSON object")
            return None
        out = json.loads(match.group(0))
        _set_error(None)
        return out if isinstance(out, dict) else None
    except Exception as exc:  # network, auth, timeout, parsing: fall back to rules
        _set_error(f"{describe()} call failed: {type(exc).__name__}: {str(exc)[:120]}")
        if p == "ollama":  # re-probe on the next call instead of trusting a stale 'ok'
            _ollama_health["checked_at"] = 0.0
        return None


def status() -> dict[str, Any]:
    """Everything `refund-agent llm-check` prints."""
    s = get_settings()
    info: dict[str, Any] = {"provider": provider(), "model": model_name() or "-", "timeout_s": s.llm_timeout_s}
    if provider() == "ollama":
        h = ollama_health(force=True)
        info.update({"base_url": s.ollama_base_url, "reachable_and_model_ready": h["ok"], "detail": h["detail"],
                     "models_on_server": h["models"]})
    elif provider() in ("openai", "anthropic"):
        info["api_key_set"] = llm_enabled()
    info["enabled"] = llm_enabled()
    return info
