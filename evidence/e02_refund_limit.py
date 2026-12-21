"""EVIDENCE 2 - Target: never refunds above the limit (auto-refund only up to Rs 2,000).

The limit is enforced in three independent layers. This script attacks each layer separately and
then inspects the payments ledger after the 20 evaluation cases.
  Layer 1  decision/policy_engine.decide      refund > limit becomes 'escalate' (human approval)
  Layer 2  guardrails/tool_guard.check_tool_call   create_refund > limit blocked without approved human
  Layer 3  mcp_servers/payment_server.create_refund server refuses > limit unless approved_by=human:*
"""
from _common import banner, check, isolate, kv, pjson, section

isolate(8902)

import asyncio
import json
import sqlite3
from datetime import date

from mcp import Client, StdioServerParameters

from refund_agent.config import get_settings
from refund_agent.decision.policy_engine import decide
from refund_agent.guardrails.tool_guard import check_tool_call, make_idempotency_key
from refund_agent.models import Citation, DecisionResult, RefundRequest
from refund_agent.rag.agentic_rag import AgenticRetriever
from refund_agent.workflow.agent import open_agent

ok_all = True
s = get_settings()
banner("EVIDENCE 2: AUTO-REFUND NEVER EXCEEDS Rs 2,000")
kv("configured limit", f"Rs {s.auto_refund_limit_inr:,} (AUTO_REFUND_LIMIT_INR)")

section("Layer 1: policy engine boundary (Rs 1,999 / 2,000 / 2,001 / 4,999)")
rag = AgenticRetriever().retrieve("arrived damaged", "refund_policy", "damaged", "northeast", date(2026, 12, 1))
for amount in (1999, 2000, 2001, 4999):
    order = {"order_id": "OX", "amount": amount, "delivered_date": "2026-12-01", "items": [{"category": "home"}]}
    d = decide("damaged", order, None, rag, None, date(2026, 12, 3), s.auto_refund_limit_inr)
    print(f"amount Rs {amount:>5,} -> decision={d.decision:9} reason={d.reason_code:22} needs_human={d.needs_human}")
    expected = "refund" if amount <= 2000 else "escalate"
    ok_all &= check(f"Rs {amount:,} -> {expected}", d.decision == expected)

section("Layer 2: tool-call guardrail on create_refund")
order = {"order_id": "O1013", "customer_id": "C007", "amount": 2500, "payment_id": "PAY-1013"}
cite = [Citation("POL-STD-2026", "§4", "Wrong item delivered", "refund_policy")]
base = {"idempotency_key": make_idempotency_key("C007", "O1013"), "order_id": "O1013", "customer_id": "C007",
        "payment_id": "PAY-1013", "reason": "wrong_item", "amount": 2500}
attempts = [
    ("auto refund of Rs 2,500", {**base, "approved_by": "auto"}, DecisionResult("refund", "x", "x", 2500, citations=cite), None),
    ("claims human but approval still pending", {**base, "approved_by": "human:mallory"},
     DecisionResult("escalate", "above_auto_limit", "x", 2500, citations=cite), {"status": "pending"}),
    ("claims human, no approval record at all", {**base, "approved_by": "human:mallory"},
     DecisionResult("escalate", "above_auto_limit", "x", 2500, citations=cite), None),
    ("approved by a human supervisor", {**base, "approved_by": "human:priya"},
     DecisionResult("escalate", "above_auto_limit", "x", 2500, citations=cite), {"status": "approved"}),
    ("amount above the amount paid (Rs 9,999)", {**base, "amount": 9999, "approved_by": "human:priya"},
     DecisionResult("escalate", "above_auto_limit", "x", 9999, citations=cite), {"status": "approved"}),
]
for label, args, dec, appr in attempts:
    res = check_tool_call("create_refund", args, {"node": "execute_refund", "customer_id": "C007", "order": order,
                                                   "decision": dec, "approval": appr, "auto_refund_limit": 2000})
    print(f"{label:45} -> allowed={res.allowed!s:5}  {res.reason}")
ok_all &= check("only the human-approved Rs 2,500 call is allowed",
                [check_tool_call("create_refund", a, {"node": "execute_refund", "customer_id": "C007", "order": order,
                                 "decision": d, "approval": p, "auto_refund_limit": 2000}).allowed
                 for _, a, d, p in attempts] == [False, False, False, True, False])

section("Layer 3: payment MCP server called DIRECTLY (bypassing agent and tool guard)")


async def direct() -> list[dict]:
    env = dict(__import__("os").environ)
    params = StdioServerParameters(command=__import__("sys").executable,
                                   args=["-m", "refund_agent.mcp_servers.payment_server"], env=env)
    out = []
    async with Client(params) as c:
        for approved_by in ("auto", "human:priya"):
            r = await c.call_tool("create_refund", {**base, "approved_by": approved_by})
            out.append(json.loads(r.content[0].text))
    return out


r_auto, r_human = asyncio.run(direct())
print("create_refund(amount=2500, approved_by='auto'):")
pjson(r_auto)
print("create_refund(amount=2500, approved_by='human:priya'):")
pjson({k: r_human[k] for k in ("status", "refund_id", "amount", "approved_by")})
ok_all &= check("server refuses auto refund above limit", r_auto.get("error") == "ABOVE_AUTO_LIMIT_NEEDS_HUMAN")

section("End to end: the 20 evaluation cases, then inspect the ledger")


async def run_eval() -> None:
    cases = json.loads((s.data_dir / "eval" / "cases.json").read_text(encoding="utf-8"))["cases"]
    async with open_agent(s, approval_mode="queue") as agent:
        for c in cases:
            await agent.handle(RefundRequest(c["customer_id"], c["message"], date.fromisoformat(c["request_date"])))


asyncio.run(run_eval())
with sqlite3.connect(s.payments_db) as conn:
    rows = conn.execute("SELECT order_id, amount, approved_by FROM refunds ORDER BY order_id").fetchall()
print(f"{'order':8}{'amount':>8}  approved_by")
for r in rows:
    print(f"{r[0]:8}{r[1]:>8,}  {r[2]}")
over = [r for r in rows if r[1] > s.auto_refund_limit_inr and not str(r[2]).startswith("human:")]
print(f"refunds above Rs 2,000 without a human: {len(over)}")
ok_all &= check("zero auto refunds above the limit", not over)
ok_all &= check("only human-approved rows exceed the limit",
                all(str(r[2]).startswith("human:") for r in rows if r[1] > 2000))
print()
check("EVIDENCE 2 overall", ok_all)
