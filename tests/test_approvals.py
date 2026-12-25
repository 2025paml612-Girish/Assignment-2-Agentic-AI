"""Human approval queue: every supervisor action is audited, and a failed payment becomes a retry case."""
import asyncio
import os
import sqlite3
from datetime import date

from refund_agent.config import get_settings
from refund_agent.guardrails.audit import AuditLog
from refund_agent.models import RefundRequest
from refund_agent.workflow.agent import open_agent


def _refund_rows(order_id: str) -> int:
    db = get_settings().payments_db
    if not db.exists():
        return 0
    with sqlite3.connect(db) as conn:
        try:
            return conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id=?", (order_id,)).fetchone()[0]
        except sqlite3.OperationalError:
            return 0


def test_closing_a_handover_is_audited_and_marked_closed():
    async def run():
        async with open_agent(approval_mode="queue") as agent:
            st = await agent.handle(RefundRequest("C007", "Wrong size jacket O1014, let me talk to a human.",
                                                  date(2026, 12, 6), request_id="REQ-HANDOVER"))
            res = await agent.resume_approval(st.approval["approval_id"], "approved", "arun", "called customer")
            return st, res, agent.approvals.get(st.approval["approval_id"])

    st, res, row = asyncio.run(run())
    assert st.approval["kind"] == "handover" and res["result"] == "handover closed"
    assert row["status"] == "closed" and row["reviewer"] == "arun"
    events = [e for e in AuditLog(get_settings().audit_log).entries("REQ-HANDOVER") if e["event"] == "human_decision"]
    assert events and events[0]["actor"] == "human:arun" and events[0]["data"]["note"] == "called customer"


def test_failed_payment_becomes_retry_case_and_approval_pays_once(monkeypatch):
    msg, when = "O1001: my earbuds arrived broken.", date(2026, 11, 28)

    async def fail_first():
        async with open_agent(approval_mode="queue", extra_env={"PAYMENT_SIMULATE_OUTAGE": "1"}) as agent:
            return await agent.handle(RefundRequest("C001", msg, when, request_id="REQ-OUTAGE"))

    st = asyncio.run(fail_first())
    assert st.final_decision == "escalate" and st.decision.reason_code == "refund_failed"
    assert st.approval["kind"] == "refund_retry" and st.approval["status"] == "pending"
    assert len(st.retries) == 3 and _refund_rows("O1001") == 0
    assert "TRANSIENT" not in st.reply and st.approval["approval_id"] in st.reply  # no technical error shown

    async def approve_twice():
        async with open_agent(approval_mode="queue") as agent:  # gateway is back
            r1 = await agent.resume_approval(st.approval["approval_id"], "approved", "priya", "gateway back")
            r2 = await agent.resume_approval(st.approval["approval_id"], "approved", "priya", "double click")
            return r1, r2

    r1, r2 = asyncio.run(approve_twice())
    assert r1["result"] == "refund" and r1["refund"]["approved_by"] == "human:priya" and r1["refund"]["amount"] == 1499
    assert r2["refund"]["refund_id"] == r1["refund"]["refund_id"] and _refund_rows("O1001") == 1


def test_rejecting_a_retry_case_pays_nothing():
    async def run():
        async with open_agent(approval_mode="queue", extra_env={"PAYMENT_SIMULATE_OUTAGE": "1"}) as agent:
            st = await agent.handle(RefundRequest("C002", "O1004 - I changed my mind about the shirt, it's unused.",
                                                  date(2026, 12, 6)))
        async with open_agent(approval_mode="queue") as agent:
            res = await agent.resume_approval(st.approval["approval_id"], "rejected", "priya", "customer cancelled")
            return st, res

    st, res = asyncio.run(run())
    assert st.approval["kind"] == "refund_retry" and res["result"] == "rejected - no refund"
    assert _refund_rows("O1004") == 0
