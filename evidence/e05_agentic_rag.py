"""EVIDENCE 5 - Agentic RAG: chooses a source, grades results, rewrites a weak query,
cites sources or says it does not know. Knowledge covers refund policy by region and date,
product FAQs and warranty terms.
"""
from _common import banner, check, isolate, kv, section, wrap

isolate(8905)

import asyncio
from datetime import date

from refund_agent.config import get_settings
from refund_agent.models import RefundRequest, Understanding
from refund_agent.rag.agentic_rag import AgenticRetriever
from refund_agent.rag.knowledge_base import load_kb
from refund_agent.rag.router import choose_sources
from refund_agent.workflow.agent import open_agent

s = get_settings()
ok = True
r = AgenticRetriever()
kb = load_kb(str(s.kb_dir))

banner("EVIDENCE 5: AGENTIC RAG")
section("Knowledge base inventory (rag/knowledge_base.py)")
kv("approved by manifest", sorted(kb.approved_ids))
print(f"{'doc_id':16}{'type':15}{'regions':22}{'effective':26}{'sections':>8}")
for d in kb.docs.values():
    n = sum(1 for c in kb.chunks if c["meta"]["doc_id"] == d["doc_id"])
    eff = f"{d.get('effective_from')} -> {d.get('effective_to') or 'open'}"
    print(f"{d['doc_id']:16}{d['source_type']:15}{','.join(d['regions']):22}{eff:26}{n:>8}")

section("1. CHOOSES A SOURCE (rag/router.choose_sources)")
cases = [
    (Understanding("refund_request", "O1001", "damaged", False, "rules"), "my earbuds arrived broken"),
    (Understanding("refund_request", "O1002", "defective", False, "rules"), "watch stopped working"),
    (Understanding("product_question", None, "unknown", False, "rules"), "How do I fix earbuds that do not pair?"),
    (Understanding("product_question", None, "unknown", False, "rules"), "Is my kettle covered by warranty?"),
]
for u, text in cases:
    print(f"   intent={u.intent:17} reason={u.reason:10} text={text!r:42} -> {choose_sources(u, text)}")
ok &= check("refund->policy, defective->policy+warranty, question->faq, warranty question->warranty",
            [choose_sources(u, t) for u, t in cases] ==
            [["refund_policy"], ["refund_policy", "warranty"], ["product_faq"], ["warranty"]])

section("2. POLICY BY REGION AND DATE (retrieval guard filters editions)")
for region, d in [("north", date(2026, 6, 10)), ("north", date(2026, 7, 10)), ("south", date(2025, 3, 1)),
                  ("northeast", date(2026, 11, 15)), ("west", date(2026, 11, 30))]:
    res = r.retrieve("item arrived damaged", "refund_policy", "damaged", region, d)
    dropped = res.grades[0]["dropped"]
    why = sorted({x["why"] for x in dropped})
    print(f"   region={region:10} order_date={d}  -> edition={(res.policy_doc or {}).get('doc_id') or 'NONE':13} "
          f"known={res.known!s:5} dropped_reasons={why}")
ok &= check("June-2026 north -> POL-STD-2025; July-2026 north -> POL-STD-2026; northeast -> POL-NE-2025",
            [r.retrieve("x", "refund_policy", "damaged", g, d).policy_doc["doc_id"] for g, d in
             [("north", date(2026, 6, 10)), ("north", date(2026, 7, 10)), ("northeast", date(2026, 11, 15))]]
            == ["POL-STD-2025", "POL-STD-2026", "POL-NE-2025"])

section("3. GRADES RESULTS + 4. REWRITES A WEAK QUERY")
res = r.retrieve("Order O1005 kettle came smashed up :(", "refund_policy", "damaged", "northeast", date(2026, 11, 15))
for g in res.grades:
    if g["step"] == "retrieval_guard":
        kv("retrieval guard", f"kept {g['kept']} chunks, dropped {[(x['id'], x['why']) for x in g['dropped']]}")
        continue
    print(f"\n   {g['step']}: grade={g['grade'].upper()}")
    wrap(f"query: {g['query']}", 6)
    for ch in g["chunks"]:
        print(f"      {ch['chunk_id']:14} score={ch['score']:.3f} term_hit={ch['term_hit']!s:5} relevant={ch['relevant']}")
kv("queries used", len(res.queries))
kv("final citations", [c.label() + " " + c.title for c in res.citations])
ok &= check("first query graded weak, rewrite graded good", res.grades[1]["grade"] == "weak" and res.grades[-1]["grade"] == "good")

section("Same question with good wording needs no rewrite")
res2 = r.retrieve("The kettle arrived damaged and broken", "refund_policy", "damaged", "northeast", date(2026, 11, 15))
kv("queries used", len(res2.queries))
kv("grade", res2.grades[-1]["grade"])
kv("citations", [c.label() for c in res2.citations])

section("5a. CITES SOURCES - warranty and FAQ retrieval")
w = r.retrieve("warranty period for appliances", "warranty", "warranty", None, date(2026, 6, 10))
kv("warranty citations", [c.label() + " " + c.title for c in w.citations])
kv("appliance months", w.policy_doc["rules"]["warranty_months"]["appliances"])
f = r.retrieve("how long does a refund take", "product_faq", "faq", None, date(2026, 12, 1))
kv("faq citations", [c.label() + " " + c.title for c in f.citations])
ok &= check("warranty and FAQ answers carry citations", bool(w.known and f.known and w.citations and f.citations))

section("5b. SAYS IT DOES NOT KNOW")
for label, args in [("west region has no approved policy", ("towels arrived torn", "refund_policy", "damaged", "west", date(2026, 11, 30))),
                    ("order date before any policy edition", ("item damaged", "refund_policy", "damaged", "north", date(2024, 5, 1))),
                    ("FAQ question not covered", ("can I pay with cryptocurrency bitcoin", "product_faq", "faq", None, date(2026, 12, 1)))]:
    res = r.retrieve(*args)
    kv(label, f"known={res.known}  note={res.note}")
    ok &= check(f"'{label}' -> not known", not res.known)

section("End to end: what the customer sees")


async def e2e():
    async with open_agent(s) as agent:
        for cust, msg, d in [("C003", "Order O1005 kettle came smashed up :(", "2026-12-02"),
                             ("C006", "The towels in O1012 arrived torn.", "2026-12-05"),
                             ("C004", "Mixer grinder O1007 is faulty.", "2026-06-23"),
                             ("C001", "How do I fix earbuds that do not pair?", "2026-12-01"),
                             ("C001", "Can I pay with bitcoin?", "2026-12-01")]:
            st = await agent.handle(RefundRequest(cust, msg, date.fromisoformat(d)))
            print(f"\n   {cust}: {msg!r}")
            print(f"   decision={st.final_decision} ({st.decision.reason_code if st.decision else '-'})")
            wrap("reply: " + st.reply, 6)


asyncio.run(e2e())
print()
check("EVIDENCE 5 overall", ok)
