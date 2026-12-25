"""Human approval step (human-in-the-loop).

Modes (APPROVAL_MODE or --approval):
  queue        : store the case as PENDING and tell the customer a specialist will review it (default)
  interactive  : ask the operator in the terminal right now (y/n)
  auto-approve / auto-reject : for demos and tests only
A queued case is resumed later with `refund-agent approvals approve <id> --reviewer <name>`.

Case kinds:
  refund_approval  an eligible refund above the auto-refund limit (approve = pay, reject = no payment)
  refund_retry     a decided refund whose payment failed or was refused (approve = retry the payment with
                   the same idempotency key, reject = no payment)
  handover         anything else a person must handle (approve or reject = close the case)
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """CREATE TABLE IF NOT EXISTS approvals (
  approval_id TEXT PRIMARY KEY, request_id TEXT, customer_id TEXT, order_id TEXT, amount INTEGER,
  kind TEXT, reason_code TEXT, summary TEXT, status TEXT, reviewer TEXT, note TEXT,
  created_at TEXT, decided_at TEXT, context TEXT)"""


class ApprovalStore:
    def __init__(self, path: Path):
        self.path = path

    def _db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute(SCHEMA)
        return conn

    def create(self, *, request_id: str, customer_id: str, order_id: str | None, amount: int, kind: str,
               reason_code: str, summary: str, context: dict[str, Any]) -> dict[str, Any]:
        with closing(self._db()) as conn, conn:
            # Same customer + order + kind already pending: reuse it (repeat requests do not pile up).
            row = conn.execute("SELECT * FROM approvals WHERE customer_id=? AND order_id IS ? AND kind=? AND status='pending'",
                               (customer_id, order_id, kind)).fetchone()
            if row:
                return dict(row)
            aid = "APR-" + uuid.uuid4().hex[:8].upper()
            conn.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (aid, request_id, customer_id, order_id, amount, kind, reason_code, summary, "pending", None,
                          None, datetime.now(timezone.utc).isoformat(timespec="seconds"), None,
                          json.dumps(context, default=str)))
            return dict(conn.execute("SELECT * FROM approvals WHERE approval_id=?", (aid,)).fetchone())

    def decide(self, approval_id: str, status: str, reviewer: str, note: str = "") -> dict[str, Any]:
        assert status in ("approved", "rejected", "closed")  # closed = a handover that a person handled
        with closing(self._db()) as conn, conn:
            row = conn.execute("SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
            if row is None:
                raise KeyError(approval_id)
            if row["status"] != "pending":
                return dict(row)
            conn.execute("UPDATE approvals SET status=?, reviewer=?, note=?, decided_at=? WHERE approval_id=?",
                         (status, reviewer, note, datetime.now(timezone.utc).isoformat(timespec="seconds"), approval_id))
            return dict(conn.execute("SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone())

    def get(self, approval_id: str) -> dict[str, Any] | None:
        with closing(self._db()) as conn:
            row = conn.execute("SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
            return dict(row) if row else None

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        with closing(self._db()) as conn:
            q = "SELECT * FROM approvals" + (" WHERE status=?" if status else "") + " ORDER BY created_at"
            return [dict(r) for r in conn.execute(q, (status,) if status else ())]
