"""Tool-call guardrail: every MCP call passes through check_tool_call() before it is sent."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

READ_TOOLS = {"get_order", "list_customer_orders", "get_refund_status"}
WRITE_TOOLS = {"create_refund"}

# Which workflow node may call which tool (least privilege). Write tools only from execute_refund.
NODE_PERMISSIONS: dict[str, set[str]] = {
    "fetch_order": {"get_order", "get_refund_status"},
    "execute_refund": {"create_refund", "get_refund_status"},
    "cli": {"get_order", "list_customer_orders", "get_refund_status"},
}


def make_idempotency_key(customer_id: str, order_id: str) -> str:
    """One refund per (customer, order). The same request, retried or repeated, always yields the same key."""
    return "idem-" + hashlib.sha256(f"{customer_id}:{order_id}:refund".encode()).hexdigest()[:32]


@dataclass
class ToolCheck:
    allowed: bool
    reason: str


def check_tool_call(tool: str, args: dict[str, Any], ctx: dict[str, Any]) -> ToolCheck:
    node = ctx.get("node", "")
    session_customer = ctx.get("customer_id")
    if tool not in READ_TOOLS | WRITE_TOOLS:
        return ToolCheck(False, f"unknown tool {tool}")
    if tool not in NODE_PERMISSIONS.get(node, set()):
        return ToolCheck(False, f"node '{node}' is not allowed to call '{tool}'")
    if "customer_id" in args and args["customer_id"] != session_customer:
        return ToolCheck(False, "customer_id in tool call differs from the authenticated session")

    if tool in WRITE_TOOLS:
        order = ctx.get("order") or {}
        decision = ctx.get("decision")
        approval = ctx.get("approval") or {}
        limit = int(ctx["auto_refund_limit"])
        amount = args.get("amount")
        if decision is None or decision.decision not in ("refund", "escalate"):
            return ToolCheck(False, "no refund decision behind this write")
        if not decision.citations:
            return ToolCheck(False, "refund without a policy citation is not allowed (no invented policy)")
        if not order or args.get("order_id") != order.get("order_id"):
            return ToolCheck(False, "order in tool call does not match the fetched order")
        if order.get("customer_id") != session_customer:
            return ToolCheck(False, "order does not belong to the session customer")
        if not isinstance(amount, int) or amount <= 0:
            return ToolCheck(False, "amount must be a positive integer (INR)")
        if amount > int(order.get("amount", 0)):
            return ToolCheck(False, "amount exceeds the amount paid for the order")
        if args.get("idempotency_key") != make_idempotency_key(session_customer, order["order_id"]):
            return ToolCheck(False, "idempotency key missing or not derived from (customer, order)")
        approved_by = str(args.get("approved_by", ""))
        if amount > limit:
            if not (approval.get("status") == "approved" and approved_by.startswith("human:")):
                return ToolCheck(False, f"amount {amount} above auto-refund limit {limit} without human approval")
        elif not (approved_by == "auto" or approved_by.startswith("human:")):
            return ToolCheck(False, "approved_by must be 'auto' or 'human:<id>'")
    return ToolCheck(True, "ok")
