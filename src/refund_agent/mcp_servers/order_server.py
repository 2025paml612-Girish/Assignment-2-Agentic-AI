"""MCP server #1 - Order server (READ-ONLY).

Tools: get_order, list_customer_orders. Every tool is annotated readOnlyHint=True and
enforces ownership: a customer can only ever see their own orders.
Run standalone:  uv run python -m refund_agent.mcp_servers.order_server
"""
from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from ..config import get_settings

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

server = MCPServer(
    name="order-server",
    version="1.0.0",
    instructions="Read-only access to customer orders. Ownership is enforced on every call.",
)


def _load() -> dict[str, Any]:
    return json.loads(get_settings().orders_file.read_text(encoding="utf-8"))


@server.tool(annotations=READ_ONLY)
def get_order(order_id: str, customer_id: str) -> dict[str, Any]:
    """Return one order. Returns NOT_FOUND if it does not exist OR belongs to another customer
    (the two cases are indistinguishable on purpose, so no data leaks)."""
    data = _load()
    order = next((o for o in data["orders"] if o["order_id"] == order_id.upper()), None)
    if order is None or order["customer_id"] != customer_id:
        return {"found": False, "error": "NOT_FOUND"}
    return {"found": True, "order": order, "customer_name": data["customers"][customer_id]["name"]}


@server.tool(annotations=READ_ONLY)
def list_customer_orders(customer_id: str) -> dict[str, Any]:
    """List order ids, dates and amounts for the given customer only."""
    data = _load()
    rows = [{"order_id": o["order_id"], "order_date": o["order_date"], "amount": o["amount"], "status": o["status"]}
            for o in data["orders"] if o["customer_id"] == customer_id]
    return {"customer_id": customer_id, "orders": rows}


if __name__ == "__main__":
    server.run("stdio")
