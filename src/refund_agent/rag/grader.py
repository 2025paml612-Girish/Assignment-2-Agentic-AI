"""Relevance grader for retrieved chunks.

A chunk is relevant when (a) its normalised BM25 score clears the threshold and
(b) it mentions at least one canonical term for the customer's issue.
The overall grade is 'good' only if the chunk that the policy maps to this issue
(e.g. damaged -> §3) is among the relevant ones; otherwise 'weak'.
"""
from __future__ import annotations

from typing import Any

from .bm25 import tokenize

REASON_TERMS: dict[str, list[str]] = {
    "damaged": ["damaged", "broken", "damage"],
    "wrong_item": ["wrong", "size", "colour"],
    "defective": ["defective", "faulty", "stops working"],
    "change_of_mind": ["changed their mind", "change of mind", "unused"],
    "not_delivered": ["lost", "transit", "promised date", "proof of delivery"],
    "non_returnable": ["perishable", "personalised", "digital"],
    "warranty": ["warranty", "months", "repair", "replacement"],
    "faq": [],
    "unknown": [],
}


def normalise(score: float) -> float:
    return score / (score + 3.0) if score > 0 else 0.0


def grade_chunks(scored: list[tuple[dict[str, Any], float]], reason: str, threshold: float,
                 anchor: set[str] | None = None) -> list[dict[str, Any]]:
    """anchor = content words of the customer's ORIGINAL question. For sources without issue terms
    (FAQs) a chunk must share at least one of them, so a rewritten query cannot drift to an
    unrelated article."""
    terms = REASON_TERMS.get(reason, [])
    graded = []
    for chunk, raw in scored:
        norm = normalise(raw)
        text = chunk["text"].lower()
        chunk_tokens = set(tokenize(chunk["text"]))
        if terms:
            term_hit = any(t in text for t in terms) or any(tok in chunk_tokens for t in terms for tok in tokenize(t))
        else:
            term_hit = bool(anchor and anchor & chunk_tokens)
        graded.append({
            "chunk_id": chunk["id"], "section": chunk["section"], "score": round(norm, 3),
            "term_hit": term_hit, "relevant": bool(norm >= threshold and term_hit),
        })
    return graded


def overall_grade(graded: list[dict[str, Any]], needed_section: str | None) -> str:
    relevant = [g for g in graded if g["relevant"]]
    if not relevant:
        return "weak"
    if needed_section and not any(g["section"] == needed_section for g in relevant):
        return "weak"
    return "good"
