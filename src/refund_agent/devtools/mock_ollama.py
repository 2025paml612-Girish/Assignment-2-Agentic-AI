"""A stand-in Ollama server for tests and demos. It is NOT a language model.

It implements the parts of the real Ollama HTTP API that the agent uses
  GET  /api/tags      list installed models
  GET  /api/version   server version
  POST /api/chat      non-streaming chat with format="json" or a JSON Schema
and answers /api/chat with a fixed, broader phrase list than the agent's own keyword rules
(e.g. "came in pieces", "never showed up"). That lets the whole LLM path (HTTP call,
structured output, validation, fallback) be tested on machines where real Ollama is not
installed. With real Ollama running, point OLLAMA_BASE_URL at it instead.

    uv run refund-agent mock-ollama --port 11434
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

MODEL = "llama3.2:latest"
REQUESTS: list[dict[str, Any]] = []  # every /api/chat body received, for tests

_PHRASES = [
    ("not_delivered", ["never showed up", "not arrived", "never arrived", "hasn't arrived", "has not arrived",
                       "not received", "never received", "lost", "where is my", "still waiting", "not delivered"]),
    ("wrong_item", ["wrong", "not the one i ordered", "different colour", "different color", "different size"]),
    ("defective", ["doesn't switch on", "does not switch on", "won't switch on", "stopped working", "not working",
                   "faulty", "defective", "dead", "won't charge", "doesn't work"]),
    ("damaged", ["in pieces", "came apart", "fell apart", "broken", "cracked", "smashed", "dented", "torn", "damaged",
                 "shattered", "crushed"]),
    ("change_of_mind", ["changed my mind", "don't want", "do not want", "don't like", "no longer need", "return it"]),
]


def _classify(text: str) -> dict[str, Any]:
    low = text.lower()
    reason = next((r for r, ps in _PHRASES if any(p in low for p in ps)), "unknown")
    m = re.search(r"\b[Oo0][- ]?(\d{4})\b", text) or re.search(r"\border\D{0,12}(\d{4})\b", text, re.I)
    wants_human = bool(re.search(r"\b(human|person|agent|supervisor)\b", low))
    intent = "human_handover" if wants_human else ("refund_request" if (m or reason != "unknown") else "product_question")
    return {"intent": intent, "order_id": f"O{m.group(1)}" if m else None, "reason": reason}


async def tags(_: Request) -> JSONResponse:
    return JSONResponse({"models": [{"name": MODEL, "model": MODEL, "size": 0,
                                     "details": {"family": "mock", "parameter_size": "0B"}}]})


async def version(_: Request) -> JSONResponse:
    return JSONResponse({"version": "mock-0.1"})


async def chat(request: Request) -> JSONResponse:
    body = await request.json()
    REQUESTS.append(body)
    if body.get("stream", True) is not False:
        return JSONResponse({"error": "mock supports stream=false only"}, status_code=400)
    model = body.get("model", "")
    if model not in (MODEL, MODEL.split(":")[0]):
        return JSONResponse({"error": f"model '{model}' not found, try pulling it first"}, status_code=404)
    system = next((m["content"] for m in body["messages"] if m["role"] == "system"), "")
    user = next((m["content"] for m in reversed(body["messages"]) if m["role"] == "user"), "")
    if "search query" in system.lower():
        content = json.dumps({"query": re.sub(r"Complaint:|Issue type:", "", user).strip()})
    else:
        content = json.dumps(_classify(user))
    return JSONResponse({"model": model, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                         "message": {"role": "assistant", "content": content}, "done": True,
                         "done_reason": "stop", "total_duration": 1_000_000, "eval_count": 20})


def create_app() -> Starlette:
    return Starlette(routes=[Route("/api/tags", tags), Route("/api/version", version),
                             Route("/api/chat", chat, methods=["POST"])])


def serve(port: int = 11434) -> None:
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


def start_in_thread(port: int) -> str:
    """Start the mock in a background thread and return its base URL (used by tests and evidence)."""
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True, name="mock-ollama").start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(url + "/api/version", timeout=0.3).raise_for_status()
            return url
        except Exception:
            time.sleep(0.05)
    raise RuntimeError("mock ollama did not start")
