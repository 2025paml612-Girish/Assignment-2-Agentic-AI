"""Source router: picks which knowledge source answers the current question."""
from __future__ import annotations

from ..models import Understanding


def choose_sources(u: Understanding, message: str) -> list[str]:
    """Return knowledge sources in priority order.

    refund requests  -> refund_policy (plus warranty for defective items)
    product questions -> warranty if the word 'warranty'/'guarantee' appears, else product_faq
    """
    text = message.lower()
    if u.intent == "product_question":
        if "warranty" in text or "guarantee" in text or "repair" in text:
            return ["warranty"]
        return ["product_faq"]
    sources = ["refund_policy"]
    if u.reason == "defective":
        sources.append("warranty")
    return sources
