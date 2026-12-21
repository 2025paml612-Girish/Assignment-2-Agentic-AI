"""Shared data structures passed between workflow nodes."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

Reason = Literal["damaged", "wrong_item", "defective", "change_of_mind", "not_delivered", "unknown"]
Decision = Literal["refund", "reject", "escalate", "info"]


@dataclass
class RefundRequest:
    """What arrives from the support channel. customer_id comes from the authenticated session, never from text."""
    customer_id: str
    message: str
    request_date: date = field(default_factory=date.today)
    request_id: str = field(default_factory=lambda: "REQ-" + uuid.uuid4().hex[:10])


@dataclass
class Understanding:
    intent: Literal["refund_request", "product_question", "human_handover"]
    order_id: str | None
    reason: Reason
    wants_human: bool
    method: str  # "rules" or "llm:<provider>"


@dataclass
class Citation:
    doc_id: str
    section: str
    title: str
    source_type: str

    def label(self) -> str:
        return f"[{self.doc_id} {self.section}]"


@dataclass
class RagResult:
    source_type: str
    known: bool
    chunks: list[dict[str, Any]]
    citations: list[Citation]
    policy_doc: dict[str, Any] | None
    queries: list[str]
    grades: list[dict[str, Any]]
    note: str = ""


@dataclass
class DecisionResult:
    decision: Decision
    reason_code: str
    explanation: str
    amount: int = 0
    needs_human: bool = False
    citations: list[Citation] = field(default_factory=list)


@dataclass
class AgentState:
    request: RefundRequest
    sanitized_message: str = ""
    input_flags: list[str] = field(default_factory=list)
    understanding: Understanding | None = None
    order: dict[str, Any] | None = None
    order_error: str | None = None
    existing_refund: dict[str, Any] | None = None
    delivery: dict[str, Any] | None = None
    delivery_error: str | None = None
    rag: RagResult | None = None
    warranty_rag: RagResult | None = None
    faq_rag: RagResult | None = None
    decision: DecisionResult | None = None
    approval: dict[str, Any] | None = None
    refund: dict[str, Any] | None = None
    refund_error: str | None = None
    final_decision: Decision | None = None
    reply: str = ""
    trace: list[str] = field(default_factory=list)
    retries: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "request_id": self.request.request_id,
            "customer_id": self.request.customer_id,
            "order_id": self.understanding.order_id if self.understanding else None,
            "reason": self.understanding.reason if self.understanding else None,
            "decision": self.final_decision,
            "reason_code": self.decision.reason_code if self.decision else None,
            "refund_id": (self.refund or {}).get("refund_id"),
            "refund_amount": (self.refund or {}).get("amount", 0),
            "approval_id": (self.approval or {}).get("approval_id"),
            "citations": [c.label() for c in (self.decision.citations if self.decision else [])],
            "input_flags": self.input_flags,
            "path": self.trace,
            "retries": self.retries,
            "reply": self.reply,
        }
