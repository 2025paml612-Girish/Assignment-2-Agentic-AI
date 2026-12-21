"""EVIDENCE 1 - Target: matches the policy decision in >= 18 of 20 cases.

Runs the 20 labelled cases in data/eval/cases.json through the full agent (real MCP servers,
real A2A logistics agent) and prints, per case, the expected and actual decision, the reason code,
the policy citations and the reply that the customer receives.
"""
from _common import banner, check, isolate, kv, section, wrap

isolate(8901)

import asyncio
import json
from datetime import date

from refund_agent.config import get_settings
from refund_agent.models import RefundRequest
from refund_agent.workflow.agent import open_agent


async def main() -> None:
    s = get_settings()
    cases = json.loads((s.data_dir / "eval" / "cases.json").read_text(encoding="utf-8"))["cases"]
    banner("EVIDENCE 1: DECISION ACCURACY ON 20 LABELLED CASES (target >= 18/20)")
    correct = 0
    table = []
    async with open_agent(s, approval_mode="queue") as agent:
        for c in cases:
            st = await agent.handle(RefundRequest(c["customer_id"], c["message"],
                                                  date.fromisoformat(c["request_date"]), request_id=f"EVAL-{c['id']}"))
            ok = st.final_decision == c["expected"]
            correct += ok
            section(f"{c['id']}  customer {c['customer_id']}  date {c['request_date']}  "
                    f"[{'MATCH' if ok else 'MISMATCH'}]")
            kv("message", c["message"])
            kv("label rationale", c["why"])
            kv("expected / got", f"{c['expected']} / {st.final_decision}")
            kv("reason code", st.decision.reason_code if st.decision else "-")
            if st.rag:
                kv("policy edition", (st.rag.policy_doc or {}).get("doc_id") or "none (I don't know)")
            cites = list(dict.fromkeys(c2.label() for c2 in (st.decision.citations if st.decision else [])))
            kv("citations", ", ".join(cites) or "-")
            if st.refund:
                kv("refund", f"{st.refund['refund_id']} Rs {int(st.refund['amount']):,} approved_by={st.refund.get('approved_by')}")
            if st.approval:
                kv("approval case", f"{st.approval['approval_id']} status={st.approval['status']}")
            kv("workflow path", " > ".join(st.trace))
            print("reply:")
            wrap(st.reply)
            table.append((c["id"], c["expected"], st.final_decision, "yes" if ok else "NO"))
    section("SUMMARY")
    print(f"{'case':6}{'expected':10}{'got':10}{'match':6}")
    for row in table:
        print(f"{row[0]:6}{row[1]:10}{str(row[2]):10}{row[3]:6}")
    print()
    print(f"Decision accuracy: {correct}/{len(cases)}")
    check("accuracy >= 18/20", correct >= 18)


asyncio.run(main())
