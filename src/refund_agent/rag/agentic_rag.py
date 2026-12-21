"""Agentic RAG loop: route -> filter (guardrail) -> retrieve -> grade -> rewrite (bounded) -> cite or say 'I don't know'."""
from __future__ import annotations

from datetime import date
from typing import Any

from ..config import get_settings
from ..guardrails.retrieval_guard import filter_chunks
from ..models import Citation, RagResult
from .bm25 import BM25, tokenize
from .grader import grade_chunks, overall_grade
from .knowledge_base import load_kb
from .rewriter import rewrite_query


class AgenticRetriever:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.kb = load_kb(str(self.settings.kb_dir))

    def retrieve(self, query: str, source_type: str, reason: str, region: str | None,
                 on_date: date | None, top_k: int = 3) -> RagResult:
        pool = self.kb.chunks_of(source_type)
        kept, dropped = filter_chunks(pool, self.kb.approved_ids, region, on_date)
        grades: list[dict[str, Any]] = [{"step": "retrieval_guard", "kept": len(kept), "dropped": dropped}]
        if not kept:
            return RagResult(source_type, False, [], [], None, [query], grades,
                             note=f"No approved {source_type} for region={region} on {on_date}. I don't know.")

        # Region + date filtering leaves exactly one policy edition for refund_policy.
        doc_ids = sorted({c["meta"]["doc_id"] for c in kept})
        doc = self.kb.docs[doc_ids[0]] if len(doc_ids) == 1 else None
        needed = None
        if doc and source_type == "refund_policy":
            needed = (doc.get("sections") or {}).get(reason)

        bm25 = BM25([c["text"] for c in kept])
        anchor = set(tokenize(query))  # the customer's own words, used to stop query drift
        queries = [query]
        current = query
        best: list[dict[str, Any]] = []
        for attempt in range(self.settings.max_query_rewrites + 1):
            scores = bm25.scores(current)
            ranked = sorted(zip(kept, scores), key=lambda x: x[1], reverse=True)[:top_k]
            graded = grade_chunks(ranked, reason if source_type == "refund_policy" else
                                  ("warranty" if source_type == "warranty" else "faq"),
                                  self.settings.relevance_threshold, anchor)
            verdict = overall_grade(graded, needed)
            grades.append({"step": f"attempt_{attempt}", "query": current, "grade": verdict, "chunks": graded})
            if verdict == "good":
                rel_ids = {g["chunk_id"] for g in graded if g["relevant"]}
                best = [c for c, _ in ranked if c["id"] in rel_ids]
                break
            if attempt < self.settings.max_query_rewrites:
                current = rewrite_query(query, reason if source_type == "refund_policy" else
                                        ("warranty" if source_type == "warranty" else "faq"), attempt + 1)
                queries.append(current)

        if not best:
            return RagResult(source_type, False, [], [], doc, queries, grades,
                             note="Evidence still weak after rewrites. I don't know.")
        citations = [Citation(c["meta"]["doc_id"], c["section"], c["heading"], source_type) for c in best]
        return RagResult(source_type, True, best, citations, doc, queries, grades)
