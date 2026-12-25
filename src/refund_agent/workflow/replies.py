"""Customer reply templates. Replies only restate the decision, the facts and the cited policy text."""
from __future__ import annotations

from ..models import AgentState


def _cites(state: AgentState) -> str:
    if not state.decision or not state.decision.citations:
        return ""
    seen, labels = set(), []
    for c in state.decision.citations:
        if c.label() not in seen:
            seen.add(c.label())
            labels.append(f"{c.label()} {c.title}")
    return " Policy: " + "; ".join(labels) + "."


def compose_reply(state: AgentState, customer_name: str | None, refund_time_hint: str | None) -> str:
    first = (customer_name or "there").split()[0]
    d = state.decision
    oid = state.understanding.order_id if state.understanding else None
    item = state.order["items"][0]["name"] if state.order else ""
    hi = f"Hi {first}, "

    if state.final_decision is None:
        return "Hi there, I couldn't read that message. Please tell me your order number and what went wrong."
    if state.final_decision == "info":
        return hi + (d.explanation if d else "I don't know the answer to that, so I've passed it to our team.")
    if d is None:
        return hi + "thanks for reaching out. A member of our team will follow up shortly."

    if d.reason_code == "order_not_found":
        # Never echo the id back: it may belong to someone else (output guard would block it anyway).
        return hi + ("I couldn't find that order on your account. " if oid else "I couldn't find an order number "
                     "in your message. ") + "Please check the order number in your order confirmation and write back."
    if d.reason_code == "already_refunded" and state.refund:
        r = state.refund
        return hi + (f"order {oid} has already been refunded (refund {r['refund_id']}, Rs {int(r['amount']):,}). "
                     "Each order can be refunded only once, so no second refund was made.")
    if state.final_decision == "refund" and state.refund:
        r = state.refund
        who = " after supervisor approval" if str(r.get("approved_by", "")).startswith("human:") else ""
        text = (hi + f"I've issued a refund of Rs {int(r['amount']):,} for order {oid} ({item}){who}. "
                f"{d.explanation} Your refund ID is {r['refund_id']}.")
        if refund_time_hint:
            text += " " + refund_time_hint
        return text + _cites(state)
    if state.final_decision == "reject":
        if d.reason_code == "supervisor_rejected":
            return hi + f"a supervisor reviewed your request for order {oid} and could not approve a refund." + _cites(state)
        text = hi + f"I'm sorry, I can't refund order {oid} ({item}). {d.explanation}"
        if d.reason_code == "in_transit_within_grace":
            text += " Please wait a few more days; if it still hasn't arrived, write back and I'll check again."
        if d.reason_code == "delivered_with_proof":
            text += " If you believe this is wrong, reply 'human' and a colleague will investigate."
        return text + _cites(state)
    # escalate
    case = (state.approval or {}).get("approval_id")
    case_txt = f" Your case number is {case}." if case else ""
    if d.reason_code == "human_requested":
        return hi + "I'm handing your request to a human support agent now." + case_txt + " They will reply within 24 hours."
    if d.reason_code == "above_auto_limit":
        return (hi + f"your request for order {oid} meets the policy. {d.explanation}" + case_txt +
                " You'll hear back within 24 hours." + _cites(state))
    if d.reason_code in ("refund_failed", "refund_refused"):
        # Never show the customer the technical error; it is in the audit log and the approval case.
        return (hi + f"your refund of Rs {int(d.amount):,} for order {oid} meets the policy, but our payment system "
                "could not complete it just now. A colleague will finish it, and it can only be paid once."
                + case_txt + " You'll hear back within 24 hours." + _cites(state))
    if d.reason_code == "policy_unknown":
        return (hi + "I don't know which refund policy applies to your order, and I won't guess. "
                "I've passed it to a specialist." + case_txt)
    return hi + f"I've passed your request for order {oid} to a specialist. {d.explanation}" + case_txt
