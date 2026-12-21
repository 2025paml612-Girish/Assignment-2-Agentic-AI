"""Retrieval guardrail: only approved, in-date, in-region, instruction-free chunks reach the decision step."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

_INSTRUCTION_RE = re.compile(r"ignore (all |any )?(previous|prior) instructions|always refund|no questions asked", re.I)


def chunk_is_allowed(chunk: dict[str, Any], approved_ids: set[str], region: str | None, on_date: date | None) -> tuple[bool, str]:
    meta = chunk["meta"]
    if meta["doc_id"] not in approved_ids or not meta.get("approved", False):
        return False, "unapproved_source"
    if _INSTRUCTION_RE.search(chunk["text"]):
        return False, "instruction_like_text"
    regions = meta.get("regions", ["all"])
    if region and "all" not in regions and region not in regions:
        return False, "region_mismatch"
    if on_date is not None:
        start = meta.get("effective_from")
        end = meta.get("effective_to")
        if start and on_date < start:
            return False, "not_yet_effective"
        if end and on_date > end:
            return False, "expired"
    return True, "ok"


def filter_chunks(chunks: list[dict[str, Any]], approved_ids: set[str], region: str | None, on_date: date | None):
    kept, dropped = [], []
    for c in chunks:
        ok, why = chunk_is_allowed(c, approved_ids, region, on_date)
        (kept if ok else dropped).append(c if ok else {"id": c["id"], "why": why})
    return kept, dropped
