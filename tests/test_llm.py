"""Optional LLM path (Ollama) and order-id parsing.

The Ollama tests run against refund_agent.devtools.mock_ollama, which implements the real Ollama
HTTP API (/api/tags, /api/chat) but is not a model. They prove the HTTP contract, the validation of
the LLM answer and the fallback to rules; model quality itself is measured with `refund-agent eval --llm ollama`.
"""
import asyncio
import time
from datetime import date

import pytest

from refund_agent import llm
from refund_agent.devtools import mock_ollama
from refund_agent.models import RefundRequest
from refund_agent.nlu.understand import find_order_id, understand
from refund_agent.workflow.agent import open_agent

MOCK_PORT = 8797
_MOCK_URL = None


@pytest.fixture
def ollama(monkeypatch):
    global _MOCK_URL
    if _MOCK_URL is None:
        _MOCK_URL = mock_ollama.start_in_thread(MOCK_PORT)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", _MOCK_URL)
    llm._ollama_health["checked_at"] = 0.0
    mock_ollama.REQUESTS.clear()
    return _MOCK_URL


def test_order_id_accepts_zero_typo_and_order_word():
    assert find_order_id("My order 01011 has not arrived yet.") == "O1011"
    assert find_order_id("order #1011 never arrived") == "O1011"
    assert find_order_id("order no. 1011 is lost") == "O1011"
    assert find_order_id("o-1002 is faulty") == "O1002"
    assert find_order_id("refund Rs 50000 on 2026-12-10") is None
    u = understand("My order 01011 has not arrived yet.", False)
    assert (u.order_id, u.reason, u.method) == ("O1011", "not_delivered", "rules")


def test_ollama_answer_is_used_and_request_is_structured(ollama):
    u = understand("My kettle from order 01005 came in pieces.", False)
    assert u.method.startswith("llm:ollama/llama3.2") and u.reason == "damaged" and u.order_id == "O1005"
    body = mock_ollama.REQUESTS[-1]
    assert body["stream"] is False and body["options"]["temperature"] == 0
    assert body["format"]["properties"]["reason"]["enum"][0] == "damaged"  # JSON Schema structured output


def test_llm_answer_is_validated(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: {
        "intent": "refund_request", "order_id": "O9999", "reason": "refund_everything"})
    u = understand("my parcel arrived broken", False)
    assert u.order_id is None            # invented order id rejected: 9999 is not in the text
    assert u.reason == "damaged"         # invalid reason replaced by the rule result
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: {
        "intent": "refund_request", "order_id": None, "reason": "damaged"})
    assert understand("O1001 broken, let me talk to a human", True).intent == "human_handover"


def test_falls_back_quickly_when_ollama_is_down(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    llm._ollama_health["checked_at"] = 0.0
    t0 = time.perf_counter()
    u = understand("O1001 arrived broken", False)
    assert time.perf_counter() - t0 < 3
    assert u.reason == "damaged" and u.method.startswith("rules (LLM ollama/llama3.2 unavailable")


def test_model_not_pulled_is_reported(ollama, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "mistral")
    llm._ollama_health["checked_at"] = 0.0
    st = llm.status()
    assert st["reachable_and_model_ready"] is False and "ollama pull mistral" in st["detail"]


def test_llm_improves_understanding_but_policy_still_decides(ollama, monkeypatch, tmp_path):
    msg = "My kettle from order O1005 came in pieces, the lid is gone."

    async def run():
        async with open_agent(approval_mode="queue") as agent:
            return await agent.handle(RefundRequest("C003", msg, date(2026, 12, 2)))

    with_llm = asyncio.run(run())
    assert with_llm.final_decision == "refund" and with_llm.decision.reason_code == "damaged_within_window"
    assert any(c.label() == "[POL-NE-2025 §3]" for c in with_llm.decision.citations)
    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.setenv("REFUND_RUNTIME_DIR", str(tmp_path / "rules_only"))  # fresh ledger for the 2nd run
    rules_only = asyncio.run(run())
    assert rules_only.final_decision == "escalate" and rules_only.decision.reason_code == "reason_unclear"
