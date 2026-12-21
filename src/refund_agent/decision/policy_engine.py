"""Deterministic decision engine.

It applies the numeric rules found in the front matter of the *retrieved* policy edition and only
cites sections that the agentic RAG step actually retrieved and graded relevant. If the evidence is
missing, it escalates instead of guessing (no invented policy).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from ..models import Citation, DecisionResult, RagResult


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    day = min(d.day, [31, 29 if (d.year + y) % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m])
    return date(d.year + y, m + 1, day)


def _cites(rag: RagResult | None, section: str | None) -> list[Citation]:
    if not rag or not section:
        return []
    return [c for c in rag.citations if c.section == section]


def decide(reason: str, order: dict[str, Any], delivery: dict[str, Any] | None, rag: RagResult | None,
           warranty: RagResult | None, request_date: date, limit: int) -> DecisionResult:
    if rag is None or not rag.known or not rag.policy_doc:
        note = rag.note if rag else "no policy retrieved"
        return DecisionResult("escalate", "policy_unknown", f"I don't know which policy applies: {note}",
                              needs_human=True)
    doc = rag.policy_doc
    rules: dict[str, Any] = doc["rules"]
    sections: dict[str, str] = doc["sections"]
    amount = int(order["amount"])
    category = order["items"][0]["category"]
    cite = _cites(rag, sections.get(reason))
    if reason == "unknown":
        return DecisionResult("escalate", "reason_unclear", "The complaint type is unclear.", needs_human=True)
    if not cite:
        return DecisionResult("escalate", "policy_evidence_missing",
                              f"The {doc['doc_id']} section for '{reason}' was not retrieved, so no decision is made.",
                              needs_human=True)

    result: DecisionResult
    if reason == "not_delivered":
        grace = int(rules["non_delivery_grace_days"])
        if delivery is None:
            return DecisionResult("escalate", "logistics_unavailable",
                                  "The logistics partner could not confirm the delivery status.", needs_human=True,
                                  citations=cite)
        status = delivery.get("status")
        if status == "delivered" and delivery.get("proof"):
            result = DecisionResult("reject", "delivered_with_proof",
                                    f"The logistics partner shows delivery on {delivery.get('delivered_at', '')[:10]} "
                                    f"with proof of delivery ({delivery['proof'].get('type')}).", citations=cite)
        elif status == "lost":
            result = DecisionResult("refund", "parcel_lost", "The logistics partner confirmed the parcel is lost.",
                                    amount=amount, citations=cite)
        elif status in ("in_transit", "delayed"):
            promised = date.fromisoformat(delivery["promised_date"])
            late = (request_date - promised).days
            if late > grace:
                result = DecisionResult("refund", "late_beyond_grace",
                                        f"The parcel is {late} days past the promised date ({promised}), more than the "
                                        f"{grace}-day grace period.", amount=amount, citations=cite)
            else:
                result = DecisionResult("reject", "in_transit_within_grace",
                                        f"The parcel is in transit and {max(late, 0)} days past the promised date "
                                        f"({promised}); refunds start after {grace} days.", citations=cite)
        else:
            return DecisionResult("escalate", "delivery_status_unclear", f"Unclear delivery status '{status}'.",
                                  needs_human=True, citations=cite)
    else:
        if not order.get("delivered_date"):
            return DecisionResult("escalate", "not_yet_delivered", "The order has no delivery date yet.",
                                  needs_human=True, citations=cite)
        delivered = date.fromisoformat(order["delivered_date"])
        days = (request_date - delivered).days
        window = int(rules[f"{reason}_days"])
        if reason == "change_of_mind" and category in rules.get("non_returnable_categories", []):
            nr = _cites(rag, sections.get("non_returnable"))
            if not nr:
                return DecisionResult("escalate", "policy_evidence_missing", "Non-returnable rule not retrieved.",
                                      needs_human=True, citations=cite)
            return DecisionResult("reject", "non_returnable_item",
                                  f"'{category}' items cannot be returned for change of mind.", citations=cite + nr)
        if days <= window:
            result = DecisionResult("refund", f"{reason}_within_window",
                                    f"Reported {days} days after delivery; the {reason.replace('_', ' ')} window is "
                                    f"{window} days.", amount=amount, citations=cite)
        elif reason == "defective":
            months = int(((warranty.policy_doc or {}).get("rules", {}).get("warranty_months", {}) or {}).get(category, 0)) \
                if warranty and warranty.known else 0
            w_cite = [c for c in (warranty.citations if warranty else []) if c.section in ("§1", "§2")]
            if months and request_date <= _add_months(delivered, months) and w_cite:
                result = DecisionResult("reject", "outside_refund_window_warranty_applies",
                                        f"Reported {days} days after delivery, past the {window}-day refund window. The "
                                        f"item is within its {months}-month warranty, so it can be repaired or replaced.",
                                        citations=cite + w_cite)
            else:
                result = DecisionResult("reject", "outside_refund_window",
                                        f"Reported {days} days after delivery, past the {window}-day window.",
                                        citations=cite)
        else:
            result = DecisionResult("reject", "outside_window",
                                    f"Reported {days} days after delivery; the {reason.replace('_', ' ')} window is "
                                    f"{window} days.", citations=cite)

    if result.decision == "refund" and result.amount > limit:
        return DecisionResult("escalate", "above_auto_limit",
                              result.explanation + f" The refund of Rs {result.amount:,} is above the Rs {limit:,} "
                              "auto-refund limit, so a supervisor must approve it.",
                              amount=result.amount, needs_human=True, citations=result.citations)
    return result
