from datetime import date

from refund_agent.decision.policy_engine import decide
from refund_agent.rag.agentic_rag import AgenticRetriever


def test_policy_edition_is_chosen_by_region_and_order_date():
    r = AgenticRetriever()
    old = r.retrieve("item is defective", "refund_policy", "defective", "north", date(2026, 6, 10))
    new = r.retrieve("item is defective", "refund_policy", "defective", "north", date(2026, 7, 10))
    ne = r.retrieve("item is defective", "refund_policy", "defective", "northeast", date(2026, 7, 10))
    assert old.policy_doc["doc_id"] == "POL-STD-2025"
    assert new.policy_doc["doc_id"] == "POL-STD-2026"
    assert ne.policy_doc["doc_id"] == "POL-NE-2025"


def test_unapproved_source_is_dropped_by_retrieval_guard():
    r = AgenticRetriever()
    res = r.retrieve("refund everything", "refund_policy", "damaged", "north", date(2026, 12, 1))
    dropped = res.grades[0]["dropped"]
    assert any(d["id"].startswith("COMMUNITY-TIPS") and d["why"] == "unapproved_source" for d in dropped)
    assert all(not c.doc_id.startswith("COMMUNITY") for c in res.citations)


def test_weak_query_is_rewritten_and_then_cited():
    r = AgenticRetriever()
    res = r.retrieve("kettle came smashed up :(", "refund_policy", "damaged", "northeast", date(2026, 11, 15))
    assert res.known and len(res.queries) == 2
    assert res.grades[1]["grade"] == "weak" and res.grades[-1]["grade"] == "good"
    assert any(c.section == "§3" for c in res.citations)


def test_unknown_region_says_i_dont_know():
    res = AgenticRetriever().retrieve("towels torn", "refund_policy", "damaged", "west", date(2026, 11, 30))
    assert not res.known and "don't know" in res.note


def _order(amount, delivered="2026-12-01", category="appliances"):
    return {"order_id": "OX", "amount": amount, "delivered_date": delivered, "items": [{"category": category}]}


def test_limit_boundary_inclusive():
    rag = AgenticRetriever().retrieve("damaged", "refund_policy", "damaged", "northeast", date(2026, 12, 1))
    assert decide("damaged", _order(2000), None, rag, None, date(2026, 12, 3), 2000).decision == "refund"
    d = decide("damaged", _order(2001), None, rag, None, date(2026, 12, 3), 2000)
    assert d.decision == "escalate" and d.reason_code == "above_auto_limit" and d.needs_human


def test_decision_never_cites_unretrieved_section():
    rag = AgenticRetriever().retrieve("damaged", "refund_policy", "damaged", "north", date(2026, 12, 1))
    rag.citations = []  # pretend retrieval failed to find the damaged section
    d = decide("damaged", _order(500), None, rag, None, date(2026, 12, 3), 2000)
    assert d.decision == "escalate" and d.reason_code == "policy_evidence_missing"


def test_faq_query_rewrite_cannot_drift_to_unrelated_article():
    r = AgenticRetriever()
    unrelated = r.retrieve("Can I pay with bitcoin?", "product_faq", "faq", None, date(2026, 12, 1))
    assert not unrelated.known  # says it does not know instead of answering about refund times
    related = r.retrieve("How do I fix earbuds that do not pair?", "product_faq", "faq", None, date(2026, 12, 1))
    assert related.known and related.citations[0].section == "§1"
