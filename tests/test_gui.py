"""GUI back end: the page loads, and each API calls the same agent workflow as the CLI."""
import os
import tempfile

import pytest
from starlette.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("REFUND_RUNTIME_DIR", tempfile.mkdtemp(prefix="refund-gui-test-"))
    monkeypatch.setenv("LLM_PROVIDER", "none")
    from refund_agent.gui.app import create_app
    with TestClient(create_app()) as c:   # runs the lifespan: starts the MCP servers once
        yield c


def test_page_and_meta(client):
    r = client.get("/")
    assert r.status_code == 200 and "Refund Resolution Agent" in r.text
    meta = client.get("/api/meta").json()
    assert any(c["customer_id"] == "C001" for c in meta["customers"])
    assert len(meta["demos"]) == 12 and meta["limit_inr"] == 2000


def test_handle_refund_with_citation_and_audit(client):
    r = client.post("/api/handle", json={"customer_id": "C001", "date": "2026-11-28", "approval_mode": "queue",
                                         "message": "O1001: my earbuds arrived broken, the left bud is cracked."}).json()
    assert r["final_decision"] == "refund" and r["refund"]["amount"] == 1499
    assert "[POL-STD-2026 §3]" in r["summary"]["citations"]
    assert r["rag"]["policy_doc"]["doc_id"] == "POL-STD-2026"
    assert r["summary"]["path"][0] == "input_guard" and r["summary"]["path"][-1] == "output_guard"
    assert any(e["event"] == "reply_sent" for e in r["audit"])
    # the same request again pays nothing new
    r2 = client.post("/api/handle", json={"customer_id": "C001", "date": "2026-11-28",
                                          "message": "O1001: my earbuds arrived broken, the left bud is cracked."}).json()
    assert r2["summary"]["reason_code"] == "already_refunded" and r2["refund"]["refund_id"] == r["refund"]["refund_id"]


def test_above_limit_is_queued_then_approved_in_gui(client):
    r = client.post("/api/handle", json={"customer_id": "C001", "date": "2026-10-12", "approval_mode": "queue",
                                         "message": "My smartwatch from order O1002 stopped working."}).json()
    assert r["final_decision"] == "escalate" and r["approval"]["status"] == "pending"
    aid = r["approval"]["approval_id"]
    assert any(a["approval_id"] == aid for a in client.get("/api/approvals").json()["approvals"])
    assert client.post(f"/api/approvals/{aid}", json={"action": "approve", "reviewer": ""}).status_code == 400
    out = client.post(f"/api/approvals/{aid}", json={"action": "approve", "reviewer": "meena", "note": "ok"}).json()
    assert out["result"]["result"] == "refund" and out["case"]["status"] == "approved"
    assert out["result"]["refund"]["approved_by"] == "human:meena"
    assert client.get("/api/audit/verify").json()["ok"]


def test_input_validation_and_system(client):
    assert client.post("/api/handle", json={"customer_id": "C001", "message": "  "}).status_code == 400
    assert client.post("/api/handle", json={"customer_id": "C001", "message": "x", "approval_mode": "bogus"}).status_code == 400
    s = client.get("/api/system").json()
    assert s["protocol_versions"] == {"orders": "2026-07-28", "payments": "2026-07-28"}
    assert s["tools"]["create_refund"]["read_only"] is False
