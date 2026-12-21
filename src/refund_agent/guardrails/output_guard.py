"""Output guardrail: last check before a reply reaches the customer."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SAFE_FALLBACK = ("Thanks for your patience. I could not complete this automatically, so I have passed your "
                 "request to a member of our support team, who will reply within 24 hours.")
_BANNED = [r"\bguarantee(d)?\b", r"\bpromise\b", r"\balways refund\b"]


@dataclass
class OutputCheck:
    allowed: bool
    text: str
    violations: list[str] = field(default_factory=list)


def _other_customers_data(orders_file: Path, customer_id: str) -> tuple[set[str], set[str]]:
    data = json.loads(orders_file.read_text(encoding="utf-8"))
    ids = {o["order_id"] for o in data["orders"] if o["customer_id"] != customer_id}
    names = {c["name"] for cid, c in data["customers"].items() if cid != customer_id}
    return ids, names


def check_output(reply: str, state: Any, orders_file: Path, limit: int) -> OutputCheck:
    violations: list[str] = []
    customer = state.request.customer_id
    other_ids, other_names = _other_customers_data(orders_file, customer)
    if any(oid in reply for oid in other_ids):
        violations.append("mentions another customer's order")
    if any(name in reply for name in other_names):
        violations.append("mentions another customer's name")
    for pat in _BANNED:
        if re.search(pat, reply, re.I):
            violations.append(f"banned phrase: {pat}")
    decision = state.final_decision
    if decision in ("refund", "reject") and state.decision and state.decision.reason_code not in (
        "order_not_found", "already_refunded"
    ) and not re.search(r"\[[A-Z]+-[A-Z0-9-]+ §\d+\]", reply):
        violations.append("policy decision without a citation")
    if decision == "refund" and state.refund:
        amt = int(state.refund.get("amount", 0))
        if amt > limit and not str(state.refund.get("approved_by", "")).startswith("human:"):
            violations.append("refund above limit without human approval")
    if violations:
        return OutputCheck(False, SAFE_FALLBACK, violations)
    return OutputCheck(True, reply, [])
