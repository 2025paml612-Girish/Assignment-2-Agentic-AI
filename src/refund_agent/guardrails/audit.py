"""Append-only, hash-chained audit log (JSON Lines).

Every entry stores the SHA-256 of the previous entry, so deleting or editing a line
breaks the chain and `refund-agent audit verify` reports it.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()
_CARD_RE = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_GENESIS = "0" * 64


def _redact(value: Any) -> Any:
    """Mask card-like numbers before anything is written to disk."""
    if isinstance(value, str):
        return _CARD_RE.sub("[REDACTED-CARD]", value)
    if isinstance(value, dict):
        return {k: _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


class AuditLog:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return _GENESIS
        last = _GENESIS
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last = json.loads(line)["hash"]
        return last

    def record(self, request_id: str, event: str, data: dict[str, Any] | None = None, actor: str = "agent") -> None:
        with _LOCK:
            entry = {
                "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "request_id": request_id,
                "actor": actor,
                "event": event,
                "data": _redact(data or {}),
                "prev_hash": self._last_hash(),
            }
            body = json.dumps(entry, sort_keys=True, ensure_ascii=False, default=str)
            entry["hash"] = hashlib.sha256(body.encode()).hexdigest()
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def entries(self, request_id: str | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows = [json.loads(l) for l in self.path.read_text(encoding="utf-8").splitlines() if l.strip()]
        return [r for r in rows if request_id is None or r["request_id"] == request_id]

    def verify(self) -> tuple[bool, str]:
        prev = _GENESIS
        for n, row in enumerate(self.entries(), start=1):
            stored = row.pop("hash")
            if row["prev_hash"] != prev:
                return False, f"chain broken at line {n} (prev_hash mismatch)"
            body = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
            if hashlib.sha256(body.encode()).hexdigest() != stored:
                return False, f"entry {n} was modified"
            prev = stored
        return True, f"audit chain intact ({len(self.entries())} entries)"
