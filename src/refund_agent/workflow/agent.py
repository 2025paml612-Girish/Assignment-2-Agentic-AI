"""The refund agent: builds the workflow graph and implements each node.

Workflow (see docs): input_guard -> understand -> fetch_order -> [check_delivery] -> retrieve_policy
-> decide -> {execute_refund | reply(reject) | human_review} -> reply -> output_guard
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date
from typing import Any, AsyncIterator

from ..a2a.client import A2AClient
from ..a2a.logistics_agent import ensure_running
from ..config import Settings, get_settings
from ..decision.policy_engine import decide
from ..guardrails.audit import AuditLog
from ..guardrails.input_guard import check_input
from ..guardrails.output_guard import check_output
from ..guardrails.tool_guard import make_idempotency_key
from ..mcp_client.toolbox import MCPToolbox, ToolBlocked
from ..models import AgentState, DecisionResult, RefundRequest
from ..nlu.understand import understand
from ..rag.agentic_rag import AgenticRetriever
from ..rag.router import choose_sources
from .approval import ApprovalStore
from .graph import END, StateGraph
from .replies import compose_reply
from .retry import RetryExhausted, TransientError, with_retry


class RefundAgent:
    def __init__(self, settings: Settings, tools: MCPToolbox, approval_mode: str | None = None,
                 approver=None):
        self.s = settings
        self.tools = tools
        self.audit = tools.audit
        self.approvals = ApprovalStore(settings.approvals_db)
        self.retriever = AgenticRetriever()
        self.a2a = A2AClient(settings.logistics_base_url)
        self.approval_mode = approval_mode or settings.approval_mode
        self.approver = approver  # callable(approval_row) -> (status, reviewer) for interactive mode
        self._customer_name: dict[str, str] = {}
        self.graph = self._build_graph()

    # ------------------------------------------------------------------ graph
    def _build_graph(self) -> StateGraph:
        g = StateGraph()
        for name in ("input_guard", "understand", "answer_question", "fetch_order", "check_delivery",
                     "retrieve_policy", "decide", "human_review", "execute_refund", "reply", "output_guard"):
            g.add_node(name, getattr(self, f"n_{name}"))
        g.set_entry("input_guard")
        g.add_conditional_edges("input_guard", lambda s: "ok" if s.sanitized_message else "blocked",
                                {"ok": "understand", "blocked": "reply"})
        g.add_conditional_edges("understand", self.r_understand,
                                {"handover": "human_review", "question": "answer_question", "refund": "fetch_order"})
        g.add_edge("answer_question", "reply")
        g.add_conditional_edges("fetch_order", self.r_fetch,
                                {"stop": "reply", "need_delivery": "check_delivery", "ok": "retrieve_policy"})
        g.add_edge("check_delivery", "retrieve_policy")
        g.add_edge("retrieve_policy", "decide")
        g.add_conditional_edges("decide", lambda s: s.decision.decision if s.decision.decision != "info" else "reject",
                                {"refund": "execute_refund", "reject": "reply", "escalate": "human_review"})
        g.add_conditional_edges("human_review", lambda s: (s.approval or {}).get("status", "pending"),
                                {"approved": "execute_refund", "rejected": "reply", "pending": "reply"})
        g.add_edge("execute_refund", "reply")
        g.add_edge("reply", "output_guard")
        g.add_edge("output_guard", END)
        return g

    # --------------------------------------------------------------- routers
    @staticmethod
    def r_understand(s: AgentState) -> str:
        u = s.understanding
        if u.intent == "human_handover":
            return "handover"
        return "question" if u.intent == "product_question" else "refund"

    @staticmethod
    def r_fetch(s: AgentState) -> str:
        if s.final_decision is not None:  # not found / already refunded
            return "stop"
        return "need_delivery" if s.understanding.reason == "not_delivered" else "ok"

    # ----------------------------------------------------------------- nodes
    def _ctx(self, s: AgentState) -> dict[str, Any]:
        return {"request_id": s.request.request_id, "customer_id": s.request.customer_id, "order": s.order,
                "decision": s.decision, "approval": s.approval}

    async def n_input_guard(self, s: AgentState) -> None:
        chk = check_input(s.request.message)
        s.sanitized_message, s.input_flags = (chk.sanitized if chk.allowed else ""), chk.flags
        self.audit.record(s.request.request_id, "input_guard",
                          {"customer_id": s.request.customer_id, "flags": chk.flags, "allowed": chk.allowed})

    async def n_understand(self, s: AgentState) -> None:
        s.understanding = understand(s.sanitized_message, "human_handover_requested" in s.input_flags)
        if s.understanding.intent == "human_handover":
            s.decision = DecisionResult("escalate", "human_requested", "Customer asked for a human.", needs_human=True)
        self.audit.record(s.request.request_id, "understand", vars(s.understanding))

    async def n_answer_question(self, s: AgentState) -> None:
        sources = choose_sources(s.understanding, s.sanitized_message)
        rag = self.retriever.retrieve(s.sanitized_message, sources[0], "faq", None, s.request.request_date)
        s.faq_rag = rag
        if rag.known:
            top = rag.chunks[0]
            s.decision = DecisionResult("info", "answered_from_kb", f"{top['text']} {rag.citations[0].label()}",
                                        citations=rag.citations[:1])
        else:
            s.decision = DecisionResult("info", "dont_know",
                                        "I don't know the answer to that from our approved help articles, so I've "
                                        "passed it to our team.")
        s.final_decision = "info"
        self.audit.record(s.request.request_id, "answer_question", {"source": sources[0], "known": rag.known,
                                                                    "queries": rag.queries})

    async def n_fetch_order(self, s: AgentState) -> None:
        oid = s.understanding.order_id
        ctx = self._ctx(s)
        if not oid:
            s.order_error = "NO_ORDER_ID"
        else:
            res = await with_retry(lambda: self.tools.call("fetch_order", "get_order",
                                                           {"order_id": oid, "customer_id": s.request.customer_id}, ctx),
                                   attempts=self.s.max_tool_attempts, base_delay=self.s.retry_base_delay_s,
                                   label="mcp:get_order", log=s.retries)
            if res.get("found"):
                s.order = res["order"]
                self._customer_name[s.request.request_id] = res.get("customer_name", "")
            else:
                s.order_error = res.get("error", "NOT_FOUND")
        if s.order is None:
            s.decision = DecisionResult("reject", "order_not_found", "Order not found on this account.")
            s.final_decision = "reject"
            return
        status = await self.tools.call("fetch_order", "get_refund_status",
                                       {"order_id": oid, "customer_id": s.request.customer_id}, self._ctx(s))
        if status.get("refunded"):
            s.existing_refund = s.refund = status["refund"]
            s.decision = DecisionResult("refund", "already_refunded", "Order was already refunded.",
                                        amount=int(status["refund"]["amount"]))
            s.final_decision = "refund"

    async def n_check_delivery(self, s: AgentState) -> None:
        """A2A call to the logistics partner agent, inside the bounded retry loop."""
        try:
            s.delivery = await with_retry(
                lambda: self.a2a.delivery_status(s.order["tracking_id"], s.order["order_id"]),
                attempts=self.s.max_tool_attempts, base_delay=self.s.retry_base_delay_s,
                label="a2a:delivery_status", log=s.retries)
        except (RetryExhausted, RuntimeError) as exc:
            s.delivery_error = str(exc)
        self.audit.record(s.request.request_id, "a2a_delivery_status",
                          {"agent": (self.a2a.card or {}).get("name"), "result": s.delivery, "error": s.delivery_error})

    async def n_retrieve_policy(self, s: AgentState) -> None:
        reason = s.understanding.reason
        order_date = date.fromisoformat(s.order["order_date"])
        region = s.order["region"]
        query = s.sanitized_message
        s.rag = self.retriever.retrieve(query, "refund_policy", reason, region, order_date)
        if s.rag.known and reason == "change_of_mind":
            extra = self.retriever.retrieve("non-returnable items " + s.order["items"][0]["category"],
                                            "refund_policy", "non_returnable", region, order_date)
            s.rag.citations += [c for c in extra.citations if c not in s.rag.citations]
            s.rag.chunks += extra.chunks
            s.rag.grades += extra.grades
        if "warranty" in choose_sources(s.understanding, query):
            cat = s.order["items"][0]["category"]
            s.warranty_rag = self.retriever.retrieve(f"warranty period for {cat}", "warranty", "warranty", None,
                                                     order_date)
        self.audit.record(s.request.request_id, "agentic_rag", {
            "source": "refund_policy", "region": region, "order_date": str(order_date), "known": s.rag.known,
            "policy": (s.rag.policy_doc or {}).get("doc_id"), "queries": s.rag.queries,
            "citations": [c.label() for c in s.rag.citations], "note": s.rag.note,
            "grades": [g for g in s.rag.grades if g.get("step") != "retrieval_guard"],
            "retrieval_guard_dropped": next((g["dropped"] for g in s.rag.grades if g.get("step") == "retrieval_guard"), [])})

    async def n_decide(self, s: AgentState) -> None:
        s.decision = decide(s.understanding.reason, s.order, s.delivery, s.rag, s.warranty_rag,
                            s.request.request_date, self.s.auto_refund_limit_inr)
        if s.decision.decision == "reject":
            s.final_decision = "reject"
        self.audit.record(s.request.request_id, "decision", {
            "decision": s.decision.decision, "reason_code": s.decision.reason_code, "amount": s.decision.amount,
            "explanation": s.decision.explanation, "citations": [c.label() for c in s.decision.citations]})

    async def n_human_review(self, s: AgentState) -> None:
        d = s.decision
        kind = "refund_approval" if d.reason_code == "above_auto_limit" else "handover"
        row = self.approvals.create(
            request_id=s.request.request_id, customer_id=s.request.customer_id,
            order_id=(s.order or {}).get("order_id") or (s.understanding.order_id if s.understanding else None),
            amount=d.amount, kind=kind, reason_code=d.reason_code, summary=d.explanation,
            context={"message": s.sanitized_message, "citations": [c.label() for c in d.citations]})
        mode = self.approval_mode if kind == "refund_approval" else "queue"
        if mode == "interactive" and self.approver:
            status, reviewer = self.approver(row)
            row = self.approvals.decide(row["approval_id"], status, reviewer, "decided in interactive session")
        elif mode in ("auto-approve", "auto-reject"):
            row = self.approvals.decide(row["approval_id"], "approved" if mode == "auto-approve" else "rejected",
                                        "demo-supervisor", f"{mode} mode")
        s.approval = row
        if row["status"] == "pending":
            s.final_decision = "escalate"
        elif row["status"] == "rejected":
            s.decision = DecisionResult("reject", "supervisor_rejected", "A supervisor declined the refund.",
                                        citations=d.citations)
            s.final_decision = "reject"
        self.audit.record(s.request.request_id, "human_review",
                          {"approval_id": row["approval_id"], "kind": kind, "status": row["status"],
                           "reviewer": row.get("reviewer")}, actor="human" if row["status"] != "pending" else "agent")

    async def n_execute_refund(self, s: AgentState) -> None:
        order, d = s.order, s.decision
        approved_by = "auto"
        if s.approval and s.approval.get("status") == "approved":
            approved_by = f"human:{s.approval['reviewer']}"
        args = {"idempotency_key": make_idempotency_key(s.request.customer_id, order["order_id"]),
                "order_id": order["order_id"], "customer_id": s.request.customer_id,
                "payment_id": order["payment_id"], "amount": int(d.amount),
                "reason": f"{s.understanding.reason}:{d.reason_code}", "approved_by": approved_by}
        try:
            res = await with_retry(lambda: self.tools.call("execute_refund", "create_refund", args, self._ctx(s)),
                                   attempts=self.s.max_tool_attempts, base_delay=self.s.retry_base_delay_s,
                                   label="mcp:create_refund", log=s.retries)
        except (RetryExhausted, ToolBlocked, RuntimeError) as exc:
            self.audit.record(s.request.request_id, "refund_failed", {"error": str(exc)})
            self._queue_refund_retry(s, d, "refund_failed", f"The refund could not be completed ({exc}).", str(exc))
            return
        if res.get("status") in ("created", "already_processed"):
            s.refund = res
            s.final_decision = "refund"
            self.audit.record(s.request.request_id, "refund_executed", {"result": res})
        else:
            self.audit.record(s.request.request_id, "refund_executed", {"result": res})
            self._queue_refund_retry(s, d, "refund_refused", f"Payment server refused: {res.get('error')}",
                                     str(res.get("error")))

    def _queue_refund_retry(self, s: AgentState, d: DecisionResult, code: str, explanation: str, error: str) -> None:
        """A refund that was decided but could not be paid goes to the approval queue as a 'refund_retry' case.

        Approving the case retries create_refund with the SAME idempotency key (so it can never pay twice);
        rejecting it closes the case without payment.
        """
        s.refund_error = error
        row = self.approvals.create(
            request_id=s.request.request_id, customer_id=s.request.customer_id, order_id=s.order["order_id"],
            amount=int(d.amount), kind="refund_retry", reason_code=code, summary=explanation,
            context={"message": s.sanitized_message, "citations": [c.label() for c in d.citations],
                     "original_reason_code": d.reason_code})
        s.approval = row
        s.decision = DecisionResult("escalate", code, explanation, amount=int(d.amount), needs_human=True,
                                    citations=d.citations)
        s.final_decision = "escalate"
        self.audit.record(s.request.request_id, "human_review",
                          {"approval_id": row["approval_id"], "kind": "refund_retry", "status": row["status"],
                           "reason_code": code})

    async def n_reply(self, s: AgentState) -> None:
        if s.final_decision is None and s.decision is not None:
            s.final_decision = s.decision.decision
        hint = None
        if s.final_decision == "refund" and s.decision and s.decision.reason_code != "already_refunded":
            faq = self.retriever.retrieve("how long does a refund take", "product_faq", "faq", None,
                                          s.request.request_date)
            if faq.known:
                c = faq.citations[0]
                hint = f"Refunds normally reach your original payment method in 5 to 7 working days {c.label()}."
                s.decision.citations.append(c)
        s.reply = compose_reply(s, self._customer_name.get(s.request.request_id), hint)

    async def n_output_guard(self, s: AgentState) -> None:
        chk = check_output(s.reply, s, self.s.orders_file, self.s.auto_refund_limit_inr)
        if not chk.allowed:
            s.reply = chk.text
        self.audit.record(s.request.request_id, "output_guard",
                          {"allowed": chk.allowed, "violations": chk.violations, "final_decision": s.final_decision})
        self.audit.record(s.request.request_id, "reply_sent", {"reply": s.reply})

    # ---------------------------------------------------------------- public
    async def handle(self, request: RefundRequest) -> AgentState:
        self.audit.record(request.request_id, "request_received",
                          {"customer_id": request.customer_id, "message": request.message,
                           "request_date": str(request.request_date)}, actor="customer")
        return await self.graph.run(AgentState(request=request))

    async def resume_approval(self, approval_id: str, status: str, reviewer: str, note: str = "") -> dict[str, Any]:
        """Called by `refund-agent approvals approve|reject`. Applies the human's verdict and audits it.

        refund_approval / refund_retry: approve -> pay through the normal tool guard + idempotent create_refund;
                                        reject  -> no payment.
        handover:                       approve or reject -> the case is closed (status 'closed').
        """
        row = self.approvals.get(approval_id)
        if row is None:
            raise KeyError(approval_id)
        already = row["status"] != "pending"
        if row["kind"] not in ("refund_approval", "refund_retry"):
            row = self.approvals.decide(approval_id, "closed", reviewer, note)
            self.audit.record(row["request_id"], "human_decision",
                              {"approval_id": approval_id, "kind": row["kind"], "action": status,
                               "status": row["status"], "reviewer": reviewer, "note": note,
                               "already_decided": already}, actor=f"human:{reviewer}")
            return {"approval_id": approval_id, "result": "handover closed"}
        row = self.approvals.decide(approval_id, status, reviewer, note)
        self.audit.record(row["request_id"], "human_decision",
                          {"approval_id": approval_id, "kind": row["kind"], "action": status, "status": row["status"],
                           "reviewer": reviewer, "note": note, "already_decided": already},
                          actor=f"human:{reviewer}")
        if row["status"] != "approved":
            return {"approval_id": approval_id, "result": "rejected - no refund"}
        import json as _json
        ctx = _json.loads(row["context"])
        req = RefundRequest(customer_id=row["customer_id"], message=ctx["message"], request_id=row["request_id"])
        s = AgentState(request=req)
        s.sanitized_message = ctx["message"]
        s.understanding = understand(ctx["message"], False)
        res = await self.tools.call("fetch_order", "get_order",
                                    {"order_id": row["order_id"], "customer_id": row["customer_id"]}, self._ctx(s))
        s.order = res["order"]
        from ..models import Citation
        cites = [Citation(*lbl.strip("[]").split(" ", 1), title="", source_type="refund_policy")
                 for lbl in ctx["citations"]]
        s.decision = DecisionResult("escalate", row["reason_code"], row["summary"], amount=int(row["amount"]),
                                    citations=cites)
        s.approval = row
        await self.n_execute_refund(s)
        out = {"approval_id": approval_id, "result": s.final_decision, "refund": s.refund, "error": s.refund_error}
        if s.final_decision != "refund" and s.approval and s.approval["approval_id"] != approval_id:
            out["new_case"] = s.approval["approval_id"]  # the retry failed again: a fresh case was queued
        return out


@asynccontextmanager
async def open_agent(settings: Settings | None = None, approval_mode: str | None = None, approver=None,
                     extra_env: dict[str, str] | None = None) -> AsyncIterator[RefundAgent]:
    settings = settings or get_settings()
    await asyncio.to_thread(ensure_running, settings)
    audit = AuditLog(settings.audit_log)
    async with MCPToolbox(settings, audit, extra_env=extra_env) as tools:
        yield RefundAgent(settings, tools, approval_mode=approval_mode, approver=approver)
