import asyncio

import httpx

from refund_agent.a2a.client import A2AClient
from refund_agent.a2a.logistics_agent import ensure_running
from refund_agent.config import get_settings
from refund_agent.workflow.retry import TransientError, with_retry


def test_agent_card_is_a2a_1_0():
    s = get_settings()
    ensure_running(s)
    card = httpx.get(s.logistics_base_url + "/.well-known/agent-card.json").json()
    iface = card["supportedInterfaces"][0]
    assert iface["protocolBinding"] == "JSONRPC" and iface["protocolVersion"] == "1.0"
    assert card["skills"][0]["id"] == "delivery_status"


def test_task_lifecycle_returns_proof_of_delivery():
    s = get_settings()
    ensure_running(s)
    res = asyncio.run(A2AClient(s.logistics_base_url).delivery_status("TRK-1009", "O1009"))
    assert res["state"] == "TASK_STATE_COMPLETED" and res["status"] == "delivered" and res["proof"]


def test_bounded_retry_recovers_from_503():
    s = get_settings()
    ensure_running(s)
    client = A2AClient(s.logistics_base_url)
    log = []
    res = asyncio.run(with_retry(lambda: client.delivery_status("TRK-FLAKY-1017", "O1017"),
                                 attempts=3, base_delay=0.01, label="a2a", log=log))
    assert res["status"] == "lost"
    assert log[0]["outcome"].startswith("transient") and log[-1]["outcome"] == "ok"


def test_retry_is_bounded():
    calls = []

    async def always_fails():
        calls.append(1)
        raise TransientError("down")

    try:
        asyncio.run(with_retry(always_fails, attempts=3, base_delay=0.0, label="x"))
    except Exception as exc:
        assert "3 attempts" in str(exc)
    assert len(calls) == 3
