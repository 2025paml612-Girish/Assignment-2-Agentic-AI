"""End-to-end: real MCP servers (stdio), real A2A agent (HTTP), full workflow."""
import asyncio
import json
import sqlite3
from datetime import date

from refund_agent.cli import idempotency_check
from refund_agent.config import get_settings
from refund_agent.guardrails.audit import AuditLog
from refund_agent.models import RefundRequest
from refund_agent.workflow.agent import open_agent


def test_twenty_case_evaluation_meets_target():
    s = get_settings()
    cases = json.loads((s.data_dir / "eval" / "cases.json").read_text())["cases"]

    async def run():
        out = []
        async with open_agent(s, approval_mode="queue") as agent:
            for c in cases:
                st = await agent.handle(RefundRequest(c["customer_id"], c["message"],
                                                      date.fromisoformat(c["request_date"])))
                out.append((c, st))
        return out

    results = asyncio.run(run())
    correct = sum(st.final_decision == c["expected"] for c, st in results)
    assert correct >= 18, [(c["id"], c["expected"], st.final_decision) for c, st in results]
    for _, st in results:  # never refunds above the limit without a human
        if st.refund:
            assert int(st.refund["amount"]) <= s.auto_refund_limit_inr
    assert AuditLog(s.audit_log).verify()[0]


def test_retried_or_repeated_request_never_creates_second_refund():
    s = get_settings()
    assert asyncio.run(idempotency_check(s, quiet=True))
    with sqlite3.connect(s.payments_db) as conn:
        dupes = conn.execute("SELECT order_id, COUNT(*) FROM refunds GROUP BY order_id HAVING COUNT(*) > 1").fetchall()
    assert dupes == []


def test_human_approval_resume_pays_once():
    s = get_settings()

    async def run():
        async with open_agent(s, approval_mode="queue") as agent:
            st = await agent.handle(RefundRequest("C007", "You sent me the wrong item for O1013", date(2026, 12, 8)))
            assert st.final_decision == "escalate" and st.approval["status"] == "pending"
            aid = st.approval["approval_id"]
            r1 = await agent.resume_approval(aid, "approved", "priya")
            r2 = await agent.resume_approval(aid, "approved", "priya")
            return r1, r2

    r1, r2 = asyncio.run(run())
    assert r1["refund"]["amount"] == 2500 and r1["refund"]["approved_by"] == "human:priya"
    assert r2["refund"]["refund_id"] == r1["refund"]["refund_id"]
    with sqlite3.connect(s.payments_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM refunds WHERE order_id='O1013'").fetchone()[0] == 1
