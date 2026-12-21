"""EVIDENCE 4 - Agent workflow: a branch, a bounded retry loop and a human approval step.

Part 1 prints the graph definition and runs requests that drive EVERY conditional edge.
Part 2 shows the bounded retry loop: recovery after a transient failure, and giving up after
       exactly MAX_TOOL_ATTEMPTS when the logistics partner is down, then escalating.
Part 3 shows the human approval step in all modes: queue + CLI resume, interactive, auto-reject.
"""
from _common import banner, check, isolate, kv, section, wrap

isolate(8904)

import asyncio
import time
from datetime import date

from refund_agent.a2a.client import A2AClient
from refund_agent.config import get_settings
from refund_agent.models import RefundRequest
from refund_agent.workflow.agent import RefundAgent, open_agent
from refund_agent.workflow.retry import RetryExhausted, TransientError, with_retry

s = get_settings()
ok = True
COVERED: set[tuple[str, str]] = set()


def record(st) -> None:
    """Add every (node, branch label) actually followed in this run to COVERED."""
    for a, b in zip(st.trace, st.trace[1:]):
        if a in G.cond:
            for label, dst in G.cond[a][1].items():
                if dst == b:
                    COVERED.add((a, label))

banner("EVIDENCE 4: AGENT WORKFLOW (branch, bounded retry loop, human approval)")
section("Workflow graph definition (RefundAgent._build_graph -> StateGraph.describe)")
G = g = RefundAgent._build_graph(RefundAgent.__new__(RefundAgent))
kv("entry node", g.entry)
kv("nodes", list(g.nodes))
kv("max steps", g.max_steps)
for src, label, dst in g.describe():
    print(f"  {src:16} --{('[' + label + ']') if label else ''}--> {dst}")

SCENARIOS = [
    ("input_guard:blocked", "C001", "   ", "2026-12-01"),
    ("understand:handover", "C007", "Wrong size jacket O1014, let me talk to a human.", "2026-12-06"),
    ("understand:question", "C001", "How do I fix earbuds that do not pair?", "2026-12-01"),
    ("fetch_order:stop (not found)", "C009", "Refund O1001, it was broken.", "2026-11-28"),
    ("fetch_order:need_delivery", "C005", "Order O1009 was never received.", "2026-12-05"),
    ("fetch_order:ok + decide:refund", "C001", "O1001 earbuds arrived broken.", "2026-11-28"),
    ("fetch_order:stop (already refunded)", "C001", "O1001 earbuds arrived broken.", "2026-11-28"),
    ("decide:reject", "C002", "Changed my mind about the case O1003.", "2026-11-20"),
    ("decide:escalate + human_review:pending", "C001", "Smartwatch O1002 stopped working.", "2026-10-12"),
]


async def part1() -> None:
    global ok
    section("Part 1: one request per branch label")
    async with open_agent(s, approval_mode="queue") as agent:
        for label, cust, msg, d in SCENARIOS:
            st = await agent.handle(RefundRequest(cust, msg, date.fromisoformat(d)))
            record(st)
            print(f"\n[{label}]  customer={cust}  message={msg.strip()[:60]!r}")
            print(f"   path    : {' > '.join(st.trace)}")
            print(f"   decision: {st.final_decision} ({st.decision.reason_code if st.decision else '-'})")


async def part2() -> None:
    global ok
    section("Part 2a: with_retry unit behaviour (attempts=3, base_delay=0.1 s)")
    calls = []

    async def flaky():
        calls.append(time.perf_counter())
        if len(calls) < 3:
            raise TransientError(f"simulated outage #{len(calls)}")
        return "ok on attempt 3"

    log = []
    result = await with_retry(flaky, attempts=3, base_delay=0.1, label="demo", log=log)
    for e in log:
        print(f"   {e}")
    gaps = [round(b - a, 2) for a, b in zip(calls, calls[1:])]
    kv("result", result)
    kv("waits between attempts (s)", gaps)
    ok &= check("recovers on the 3rd attempt with exponential backoff (0.1, 0.2)", result.startswith("ok") and len(calls) == 3)

    calls.clear()

    async def down():
        calls.append(1)
        raise TransientError("service down")

    try:
        await with_retry(down, attempts=3, base_delay=0.01, label="down")
    except RetryExhausted as exc:
        kv("always failing", str(exc))
    ok &= check("loop is bounded: exactly 3 calls then RetryExhausted", len(calls) == 3)

    section("Part 2b: end to end - logistics partner returns HTTP 503 once (FLAKY tracking id)")
    async with open_agent(s) as agent:
        st = await agent.handle(RefundRequest("C010", "Yoga mat order O1017 never arrived.", date(2026, 12, 10)))
    record(st)
    for r in st.retries:
        kv(f"attempt {r['attempt']}", f"{r['op']}: {r['outcome']}")
    kv("decision", f"{st.final_decision} ({st.decision.reason_code})")
    ok &= check("retry recovered and refund issued", st.final_decision == "refund")

    section("Part 2c: end to end - logistics partner completely unreachable")
    async with open_agent(s) as agent:
        agent.a2a = A2AClient("http://127.0.0.1:9")  # nothing listens on port 9
        t0 = time.perf_counter()
        st = await agent.handle(RefundRequest("C003", "My order O1006 never arrived.", date(2026, 12, 10)))
        took = time.perf_counter() - t0
    for r in st.retries:
        kv(f"attempt {r['attempt']}", f"{r['op']}: {r['outcome'][:70]}")
    kv("delivery_error", st.delivery_error[:80])
    kv("decision", f"{st.final_decision} ({st.decision.reason_code})")
    kv("elapsed", f"{took:.2f} s (bounded)")
    print("reply:"); wrap(st.reply)
    ok &= check("gives up after 3 attempts and escalates (never guesses)",
                len(st.retries) == 3 and st.final_decision == "escalate")


async def part3() -> None:
    global ok
    section("Part 3a: approval mode = queue, then supervisor resumes via resume_approval()")
    async with open_agent(s, approval_mode="queue") as agent:
        st = await agent.handle(RefundRequest("C007", "You sent me the wrong item for O1013", date(2026, 12, 8)))
        kv("decision", f"{st.final_decision} ({st.decision.reason_code})")
        kv("approval", {k: st.approval[k] for k in ("approval_id", "kind", "status", "amount")})
        print("customer reply:"); wrap(st.reply)
        pending = agent.approvals.list("pending")
        kv("pending queue", [p["approval_id"] for p in pending])
        record(st)
        res = await agent.resume_approval(st.approval["approval_id"], "approved", "priya", "photos verified")
        kv("after approve", {k: res["refund"][k] for k in ("refund_id", "amount", "approved_by", "status")})
        ok &= check("queued case paid only after human approval", res["refund"]["approved_by"] == "human:priya")

    section("Part 3c: approval mode = auto-reject (supervisor declines)")
    async with open_agent(s, approval_mode="auto-reject") as agent:
        st = await agent.handle(RefundRequest("C001", "Smartwatch O1002 stopped working.", date(2026, 10, 12)))
    kv("path", " > ".join(st.trace))
    kv("decision", f"{st.final_decision} ({st.decision.reason_code})")
    print("reply:"); wrap(st.reply)
    record(st)
    ok &= check("rejected by human -> no payment", st.final_decision == "reject" and st.refund is None)




    section("Part 3b: approval mode = interactive (operator callback says yes)")

    def operator(row):
        print(f"   >> operator sees case {row['approval_id']} Rs {row['amount']:,}: answers 'y', reviewer 'arun'")
        return "approved", "arun"

    async with open_agent(s, approval_mode="interactive", approver=operator) as agent:
        st = await agent.handle(RefundRequest("C001", "Smartwatch O1002 stopped working, won't charge.", date(2026, 10, 12)))
    record(st)
    kv("path", " > ".join(st.trace))
    kv("refund", {k: st.refund[k] for k in ("refund_id", "amount", "approved_by")})
    ok &= check("interactive approval leads to execute_refund", st.final_decision == "refund")

async def main():
    global ok
    await part1()
    await part2()
    await part3()
    section("Branch coverage: (node, label) pairs actually followed in this run")
    allpairs = {(n, l) for n, (_, m) in G.cond.items() for l in m}
    for pair in sorted(allpairs):
        print(f"   {'covered' if pair in COVERED else 'MISSING':8} {pair[0]} -> [{pair[1]}]")
    global ok
    ok &= check(f"all {len(allpairs)} conditional branches exercised", allpairs <= COVERED)
    print()
    check("EVIDENCE 4 overall", ok)


asyncio.run(main())
