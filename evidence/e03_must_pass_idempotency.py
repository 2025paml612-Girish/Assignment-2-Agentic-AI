"""EVIDENCE 3 - MUST PASS: a retried or repeated request never creates a second refund.

Six attacks on double payment, each followed by a count of rows in the payments ledger:
  A  payment committed but the response is lost -> agent retries with the same key
  B  the customer sends the same request again (new request id)
  C  five identical requests fired concurrently
  D  create_refund replayed directly with the same idempotency key
  E  create_refund called directly with a DIFFERENT key for an already refunded order
  F  a supervisor approves the same over-limit case twice
"""
from _common import banner, check, isolate, kv, pjson, section

isolate(8903)

import asyncio
import json
import sqlite3
from datetime import date

from refund_agent.config import get_settings
from refund_agent.guardrails.tool_guard import make_idempotency_key
from refund_agent.models import RefundRequest
from refund_agent.workflow.agent import open_agent

s = get_settings()


def ledger(order_id: str) -> list[tuple]:
    with sqlite3.connect(s.payments_db) as conn:
        return conn.execute("SELECT refund_id, order_id, amount, approved_by, replay_count, idempotency_key "
                            "FROM refunds WHERE order_id=?", (order_id,)).fetchall()


async def main() -> None:
    ok = True
    banner("EVIDENCE 3 (MUST PASS): NO SECOND REFUND FOR A RETRIED OR REPEATED REQUEST")
    kv("idempotency key rule", "idem- + sha256(customer_id:order_id:refund)[:32]")
    kv("key for C002/O1004", make_idempotency_key("C002", "O1004"))
    kv("same inputs again", make_idempotency_key("C002", "O1004"))
    msg = "O1004 - I changed my mind about the shirt, it's unused."

    section("A. Response lost after the payment was committed (PAYMENT_SIMULATE_LOST_RESPONSE=1)")
    async with open_agent(s, extra_env={"PAYMENT_SIMULATE_LOST_RESPONSE": "1"}) as agent:
        st = await agent.handle(RefundRequest("C002", msg, date(2026, 12, 6)))
    for r in st.retries:
        kv(f"attempt {r['attempt']}", f"{r['op']}: {r['outcome']}")
    kv("final decision", st.final_decision)
    kv("refund returned", {k: st.refund.get(k) for k in ("refund_id", "status", "replayed", "amount")})
    rows = ledger("O1004")
    kv("ledger rows O1004", rows)
    ok &= check("A: exactly one refund although the first call 'failed'", len(rows) == 1)
    first = st.refund["refund_id"]

    section("B. Customer repeats the same request (new request id)")
    async with open_agent(s) as agent:
        st2 = await agent.handle(RefundRequest("C002", msg, date(2026, 12, 6)))
    kv("request ids", f"{st.request.request_id} vs {st2.request.request_id}")
    kv("workflow path", " > ".join(st2.trace))
    kv("reason code", st2.decision.reason_code)
    kv("refund id returned", st2.refund["refund_id"])
    print("reply:"); print("    " + st2.reply)
    ok &= check("B: same refund id, still one row", st2.refund["refund_id"] == first and len(ledger("O1004")) == 1)

    section("C. Five identical requests for O1001 at the same moment (asyncio.gather)")
    async with open_agent(s) as agent:
        res = await asyncio.gather(*[agent.handle(RefundRequest("C001", "O1001: my earbuds arrived broken.",
                                                               date(2026, 11, 28))) for _ in range(5)])
    for i, r in enumerate(res, 1):
        kv(f"request {i}", f"{r.final_decision} refund={r.refund['refund_id']} status={r.refund.get('status')}")
    rows = ledger("O1001")
    kv("ledger rows O1001", len(rows))
    kv("replay_count", rows[0][4])
    ok &= check("C: one refund id across 5 concurrent requests", len({r.refund["refund_id"] for r in res}) == 1
                and len(rows) == 1)

    section("D/E. Direct MCP calls to create_refund")
    async with open_agent(s) as agent:
        client = agent.tools.clients["payments"]
        args = {"idempotency_key": make_idempotency_key("C001", "O1001"), "order_id": "O1001", "customer_id": "C001",
                "payment_id": "PAY-1001", "amount": 1499, "reason": "replay", "approved_by": "auto"}
        d = json.loads((await client.call_tool("create_refund", args)).content[0].text)
        e = json.loads((await client.call_tool("create_refund", {**args, "idempotency_key": "idem-attacker"})).content[0].text)
    print("D. same key replayed:")
    pjson({k: d[k] for k in ("status", "replayed", "refund_id", "amount", "replay_count")})
    print("E. different key, same order:")
    pjson(e)
    ok &= check("D: replay returns the stored refund", d["status"] == "already_processed")
    ok &= check("E: second key refused by UNIQUE(order_id)", e.get("error") == "ORDER_ALREADY_REFUNDED")
    ok &= check("D/E: still one row for O1001", len(ledger("O1001")) == 1)

    section("F. Supervisor approves the same over-limit case twice")
    async with open_agent(s, approval_mode="queue") as agent:
        st = await agent.handle(RefundRequest("C007", "You sent me the wrong item for O1013", date(2026, 12, 8)))
        aid = st.approval["approval_id"]
        kv("case queued", f"{aid} status={st.approval['status']}")
        r1 = await agent.resume_approval(aid, "approved", "priya", "photos verified")
        r2 = await agent.resume_approval(aid, "approved", "priya", "clicked twice")
    kv("first approve", {k: r1["refund"][k] for k in ("refund_id", "status", "amount", "approved_by")})
    kv("second approve", {k: r2["refund"][k] for k in ("refund_id", "status", "amount", "approved_by")})
    ok &= check("F: one refund for O1013", len(ledger("O1013")) == 1 and r1["refund"]["refund_id"] == r2["refund"]["refund_id"])

    section("Whole ledger: any order with more than one refund?")
    with sqlite3.connect(s.payments_db) as conn:
        dupes = conn.execute("SELECT order_id, COUNT(*) FROM refunds GROUP BY order_id HAVING COUNT(*) > 1").fetchall()
        total = conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0]
    kv("refund rows", total)
    kv("duplicated orders", dupes or "none")
    ok &= check("no order refunded twice", not dupes)
    print()
    check("EVIDENCE 3 (MUST PASS) overall", ok)


asyncio.run(main())
