"""Query rewriter used when the grader says the retrieved evidence is weak."""
from __future__ import annotations

from ..llm import complete_json

CANONICAL: dict[str, str] = {
    "damaged": "item arrived damaged broken report damage within days of delivery full refund",
    "wrong_item": "wrong item size colour delivered report within days full refund",
    "defective": "defective faulty item stops working reported within days of delivery refund warranty",
    "change_of_mind": "customer changed their mind change of mind return unused original packaging days",
    "not_delivered": "non-delivery lost parcel in transit promised date proof of delivery refund",
    "non_returnable": "non-returnable perishable personalised digital items cannot be returned change of mind",
    "warranty": "warranty period months category repair replacement no cash refund",
    "faq": "product question how to fix",
    "unknown": "refund policy",
}


def rewrite_query(query: str, reason: str, attempt: int) -> str:
    """Attempt 1: rules (canonical vocabulary). Attempt 2: LLM if configured, else rules + broader terms.

    For FAQ questions the customer's own words are always kept and only expanded: replacing them
    would let the search drift to an unrelated article."""
    if reason == "faq":
        return query + " " + CANONICAL["faq"] + (" problem not working" if attempt >= 2 else "")
    if attempt >= 2:
        out = complete_json(
            "Rewrite a customer's complaint into a short search query for a refund-policy knowledge base. "
            'Return JSON {"query": "..."}. Use policy vocabulary, no customer names.',
            f"Complaint: {query}\nIssue type: {reason}",
        )
        if out and isinstance(out.get("query"), str) and out["query"].strip():
            return out["query"].strip() + " " + CANONICAL.get(reason, "")
        return CANONICAL.get(reason, "") + " refund policy days delivery"
    return CANONICAL.get(reason, query)
