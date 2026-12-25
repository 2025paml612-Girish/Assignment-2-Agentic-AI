"""MCP server #2 - Payment server (WRITE tool + one read tool).

create_refund is the only write tool. It is idempotent: the same idempotency_key always returns
the same refund and never pays twice. A second, different key for an already refunded order is
refused too (UNIQUE(order_id)), so a repeated request with a new key cannot double pay either.

Set PAYMENT_SIMULATE_OUTAGE=1 to make every create_refund call fail before anything is written (the
agent then queues a 'refund_retry' case for a supervisor).
Set PAYMENT_SIMULATE_LOST_RESPONSE=1 to simulate a gateway timeout that happens AFTER the refund is
committed (the worst case for double refunds). The agent's bounded retry then resends the same key.

Run standalone:  uv run python -m refund_agent.mcp_servers.payment_server
"""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from ..config import get_settings

WRITE_IDEMPOTENT = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

server = MCPServer(
    name="payment-server",
    version="1.0.0",
    instructions="create_refund (write, idempotent by idempotency_key) and get_refund_status (read).",
    log_level="CRITICAL",  # keep stderr quiet; every call is already in the agent's audit log
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments (
  payment_id TEXT PRIMARY KEY, order_id TEXT UNIQUE NOT NULL, customer_id TEXT NOT NULL, amount INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS refunds (
  refund_id TEXT PRIMARY KEY, idempotency_key TEXT UNIQUE NOT NULL, order_id TEXT UNIQUE NOT NULL,
  customer_id TEXT NOT NULL, payment_id TEXT NOT NULL, amount INTEGER NOT NULL, reason TEXT,
  approved_by TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, replay_count INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS simulated_failures (idempotency_key TEXT PRIMARY KEY);
"""


def _db() -> sqlite3.Connection:
    s = get_settings()
    conn = sqlite3.connect(s.payments_db, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    orders = json.loads(s.orders_file.read_text(encoding="utf-8"))["orders"]
    conn.executemany("INSERT OR IGNORE INTO payments VALUES (?,?,?,?)",
                     [(o["payment_id"], o["order_id"], o["customer_id"], o["amount"]) for o in orders])
    return conn


def _row(r: sqlite3.Row) -> dict[str, Any]:
    return {k: r[k] for k in r.keys()}


@server.tool(annotations=WRITE_IDEMPOTENT)
def create_refund(idempotency_key: str, order_id: str, customer_id: str, payment_id: str,
                  amount: int, reason: str, approved_by: str) -> dict[str, Any]:
    """Create a refund. Safe to retry: the same idempotency_key returns the original refund
    (status 'already_processed') instead of paying again."""
    limit = get_settings().auto_refund_limit_inr
    if os.environ.get("PAYMENT_SIMULATE_OUTAGE") == "1":
        # Demo/test switch: the gateway is down BEFORE anything is written, on every call.
        raise ToolError("TRANSIENT: payment gateway unavailable (simulated outage)")
    with closing(_db()) as conn:
        conn.execute("BEGIN IMMEDIATE")  # serialise writers: no race can create two refunds
        try:
            existing = conn.execute("SELECT * FROM refunds WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if existing:
                conn.execute("UPDATE refunds SET replay_count=replay_count+1 WHERE idempotency_key=?", (idempotency_key,))
                conn.execute("COMMIT")
                return {**_row(existing), "refund_status": existing["status"], "status": "already_processed", "replayed": True}
            if conn.execute("SELECT 1 FROM refunds WHERE order_id=?", (order_id,)).fetchone():
                conn.execute("ROLLBACK")
                return {"status": "refused", "error": "ORDER_ALREADY_REFUNDED"}
            pay = conn.execute("SELECT * FROM payments WHERE payment_id=? AND order_id=? AND customer_id=?",
                               (payment_id, order_id, customer_id)).fetchone()
            if not pay:
                conn.execute("ROLLBACK")
                return {"status": "refused", "error": "PAYMENT_NOT_FOUND"}
            if amount <= 0 or amount > pay["amount"]:
                conn.execute("ROLLBACK")
                return {"status": "refused", "error": "AMOUNT_EXCEEDS_PAYMENT"}
            if amount > limit and not approved_by.startswith("human:"):
                conn.execute("ROLLBACK")
                return {"status": "refused", "error": "ABOVE_AUTO_LIMIT_NEEDS_HUMAN"}
            refund_id = "RF-" + uuid.uuid4().hex[:10].upper()
            conn.execute(
                "INSERT INTO refunds (refund_id,idempotency_key,order_id,customer_id,payment_id,amount,reason,"
                "approved_by,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (refund_id, idempotency_key, order_id, customer_id, payment_id, amount, reason, approved_by,
                 "succeeded", datetime.now(timezone.utc).isoformat(timespec="seconds")))
            simulate = os.environ.get("PAYMENT_SIMULATE_LOST_RESPONSE") == "1" and not conn.execute(
                "SELECT 1 FROM simulated_failures WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if simulate:
                conn.execute("INSERT INTO simulated_failures VALUES (?)", (idempotency_key,))
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    if simulate:
        raise ToolError("TRANSIENT: payment gateway timeout (refund was committed, response lost)")
    return {"status": "created", "replayed": False, "refund_id": refund_id, "order_id": order_id,
            "customer_id": customer_id, "amount": amount, "approved_by": approved_by, "idempotency_key": idempotency_key}


@server.tool(annotations=READ_ONLY)
def get_refund_status(order_id: str, customer_id: str) -> dict[str, Any]:
    """Return the refund for an order (if any). Only the owner can see it."""
    with closing(_db()) as conn:
        r = conn.execute("SELECT * FROM refunds WHERE order_id=? AND customer_id=?", (order_id, customer_id)).fetchone()
    return {"refunded": bool(r), "refund": _row(r) if r else None}


if __name__ == "__main__":
    server.run("stdio")
