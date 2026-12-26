"""The GUI back end: a Starlette app around ONE long-lived RefundAgent.

Start it with `uv run refund-agent gui` (or `uv run refund-agent-gui`). It opens http://127.0.0.1:8800.

Why one agent for the whole session: the CLI starts the two MCP servers for every command (~1.5 s); the GUI
starts them once in the app's lifespan and reuses them, so each message is answered in well under a second.
Every request goes through exactly the same `RefundAgent.handle()` workflow, guardrails, MCP tools and audit
log as the CLI. Nothing here makes a decision; it only calls the agent and shows its state.

JSON API used by the page (page.py):
  GET  /api/meta                      customers + their orders, demo scenarios, approval modes, limits
  POST /api/handle                    {customer_id, message, date, approval_mode} -> full agent state
  GET  /api/approvals?status=pending  the human-approval queue ("all" for every case)
  POST /api/approvals/{id}            {action: approve|reject, reviewer, note} -> resume_approval()
  POST /api/eval/start                run the labelled cases in the background (fresh temp runtime)
  GET  /api/eval/status               progress, rows so far and the summary when done
  GET  /api/eval/csv                  the last result as CSV (same format as `eval --csv`)
  POST /api/idempotency               the must-pass double-refund check (fresh temp runtime)
  GET  /api/audit?request=&tail=      audit events;  GET /api/audit/verify  checks the hash chain
  GET  /api/system                    LLM status, MCP protocol versions, tools, Agent Card, graph
  POST /api/llm                       {provider, model} switch the optional LLM for this session
  POST /api/reset                     delete runtime state (payments, approvals, audit)
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import threading
import webbrowser
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import asdict
from datetime import date
from time import perf_counter
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from .. import llm
from ..config import get_settings
from ..models import AgentState, RagResult, RefundRequest
from .page import PAGE

APPROVAL_MODES = {
    "queue": "Queue for a human (approve below or in the Approvals tab)",
    "auto-approve": "Auto-approve (demo only)",
    "auto-reject": "Auto-reject (demo only)",
}


# --------------------------------------------------------------------------- helpers
def _json(data: Any, status: int = 200) -> JSONResponse:
    # default=str turns dates, Paths and other objects into text, so any agent state can be returned
    return JSONResponse(json.loads(json.dumps(data, default=str)), status_code=status)


def _err(msg: str, status: int = 400) -> JSONResponse:
    return _json({"error": msg}, status)


def _rag_view(r: RagResult | None) -> dict[str, Any] | None:
    if r is None:
        return None
    doc = r.policy_doc or {}
    return {
        "source_type": r.source_type, "known": r.known, "note": r.note, "queries": r.queries,
        "policy_doc": {k: doc.get(k) for k in ("doc_id", "title", "effective_from", "effective_to", "regions")} if doc else None,
        "citations": [asdict(c) | {"label": c.label()} for c in r.citations],
        "chunks": [{"id": ch.get("id"), "section": ch.get("section"), "heading": ch.get("heading"), "text": ch.get("text")}
                   for ch in r.chunks],
        "grades": r.grades,
    }


def state_view(st: AgentState, audit: list[dict[str, Any]], ms: float) -> dict[str, Any]:
    """Everything the page shows about one handled request (the CLI prints a subset of this)."""
    approval = dict(st.approval) if st.approval else None
    if approval and isinstance(approval.get("context"), str):
        approval["context"] = json.loads(approval["context"])
    return {
        "summary": st.summary(),
        "request": {"customer_id": st.request.customer_id, "message": st.request.message,
                    "date": st.request.request_date.isoformat(), "request_id": st.request.request_id},
        "sanitized_message": st.sanitized_message,
        "understanding": asdict(st.understanding) if st.understanding else None,
        "order": st.order, "order_error": st.order_error, "existing_refund": st.existing_refund,
        "delivery": st.delivery, "delivery_error": st.delivery_error,
        "rag": _rag_view(st.rag), "warranty_rag": _rag_view(st.warranty_rag), "faq_rag": _rag_view(st.faq_rag),
        "decision": ({**asdict(st.decision), "citations": [asdict(c) | {"label": c.label()} for c in st.decision.citations]}
                     if st.decision else None),
        "approval": approval, "refund": st.refund, "refund_error": st.refund_error,
        "final_decision": st.final_decision, "reply": st.reply, "audit": audit, "ms": round(ms, 1),
    }


def _load_orders() -> dict[str, Any]:
    s = get_settings()
    return json.loads(s.orders_file.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- lifespan: one agent per app
@asynccontextmanager
async def lifespan(app: Starlette):
    from ..workflow.agent import open_agent
    settings = get_settings()
    stack = AsyncExitStack()
    app.state.settings = settings
    app.state.agent = await stack.enter_async_context(open_agent(settings, approval_mode="queue"))
    app.state.lock = asyncio.Lock()           # one workflow at a time on the shared agent
    app.state.eval = {"running": False, "done": 0, "total": 0, "rows": [], "result": None, "error": None}
    url = getattr(app.state, "open_url", None)
    if url:                                    # open the browser only once the agent is ready
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    try:
        yield
    finally:
        await stack.aclose()                   # stops both MCP server processes


# --------------------------------------------------------------------------- endpoints
async def index(request: Request) -> HTMLResponse:
    return HTMLResponse(PAGE)


async def meta(request: Request) -> JSONResponse:
    from ..cli import DEMO
    data = _load_orders()
    orders_by_customer: dict[str, list[dict[str, Any]]] = {}
    for o in data["orders"]:
        orders_by_customer.setdefault(o["customer_id"], []).append({
            "order_id": o["order_id"], "item": ", ".join(i["name"] for i in o["items"]), "amount": o["amount"],
            "order_date": o["order_date"], "delivered_date": o.get("delivered_date"), "status": o["status"]})
    customers = [{"customer_id": cid, "name": c["name"], "region": c["region"], "orders": orders_by_customer.get(cid, [])}
                 for cid, c in data["customers"].items()]
    demos = [{"n": n, "title": t, "customer_id": c, "message": m, "date": d, "approval_mode": mode or "queue"}
             for n, (t, c, m, d, mode) in enumerate(DEMO, 1)]
    s = request.app.state.settings
    return _json({"customers": customers, "demos": demos, "approval_modes": APPROVAL_MODES,
                  "limit_inr": s.auto_refund_limit_inr, "today": date.today().isoformat(), "llm": llm.describe()})


async def handle(request: Request) -> JSONResponse:
    body = await request.json()
    customer = str(body.get("customer_id", "")).strip()
    message = str(body.get("message", ""))
    mode = body.get("approval_mode") or "queue"
    if not customer:
        return _err("Choose a customer.")
    if not message.strip():
        return _err("Type a message.")
    if mode not in APPROVAL_MODES:
        return _err(f"Unknown approval mode {mode!r}.")
    try:
        when = date.fromisoformat(body["date"]) if body.get("date") else date.today()
    except ValueError:
        return _err("Date must be YYYY-MM-DD.")
    agent = request.app.state.agent
    async with request.app.state.lock:
        agent.approval_mode = mode
        t0 = perf_counter()
        try:
            st = await agent.handle(RefundRequest(customer_id=customer, message=message, request_date=when))
        finally:
            agent.approval_mode = "queue"
        ms = (perf_counter() - t0) * 1000
    return _json(state_view(st, agent.audit.entries(st.request.request_id), ms))


async def approvals(request: Request) -> JSONResponse:
    status = request.query_params.get("status", "pending")
    rows = request.app.state.agent.approvals.list(None if status == "all" else status)
    for r in rows:
        try:
            r["context"] = json.loads(r["context"] or "{}")
        except ValueError:
            pass
    return _json({"approvals": rows})


async def decide_approval(request: Request) -> JSONResponse:
    aid = request.path_params["approval_id"]
    body = await request.json()
    action = body.get("action")
    reviewer = str(body.get("reviewer", "")).strip()
    if action not in ("approve", "reject"):
        return _err("action must be approve or reject")
    if not reviewer:
        return _err("Enter the reviewer's name: every human decision is recorded in the audit log.")
    agent = request.app.state.agent
    async with request.app.state.lock:
        try:
            res = await agent.resume_approval(aid, "approved" if action == "approve" else "rejected",
                                              reviewer, str(body.get("note", "")))
        except KeyError:
            return _err(f"No approval case {aid}.", 404)
    return _json({"result": res, "case": agent.approvals.get(aid)})


async def eval_start(request: Request) -> JSONResponse:
    st = request.app.state.eval
    if st["running"]:
        return _err("An evaluation is already running.", 409)
    from ..evaluation import run_eval
    cases = request.app.state.settings.data_dir / "eval" / "cases.json"
    st.update(running=True, done=0, total=0, rows=[], result=None, error=None)

    def progress(i: int, n: int, row: dict[str, Any]) -> None:
        st["done"], st["total"] = i, n
        st["rows"].append(row)

    async def job() -> None:
        try:
            st["result"] = await run_eval(cases, progress=progress)   # fresh temp runtime, real data untouched
        except Exception as exc:  # shown on the page instead of being lost in a background task
            st["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            st["running"] = False

    request.app.state.eval_task = asyncio.create_task(job())
    return _json({"started": True})


async def eval_status(request: Request) -> JSONResponse:
    st = request.app.state.eval
    res = st["result"]
    summary = {k: v for k, v in res.items() if k != "rows"} if res else None
    return _json({"running": st["running"], "done": st["done"], "total": st["total"], "rows": st["rows"],
                  "summary": summary, "error": st["error"]})


async def eval_csv_download(request: Request) -> Response:
    from ..evaluation import eval_csv
    res = request.app.state.eval["result"]
    if not res:
        return _err("Run the evaluation first.", 404)
    # utf-8-sig: Excel then shows Rs and § correctly (same as `eval --csv`)
    return Response(eval_csv(res).encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="eval_results.csv"'})


async def idempotency(request: Request) -> JSONResponse:
    from ..evaluation import run_idempotency_check
    ok, lines = await run_idempotency_check()
    return _json({"passed": ok, "lines": lines})


async def audit(request: Request) -> JSONResponse:
    log = request.app.state.agent.audit
    req_id = request.query_params.get("request") or None
    try:
        tail = max(1, min(int(request.query_params.get("tail", "200")), 2000))
    except ValueError:
        tail = 200
    rows = log.entries(req_id)
    return _json({"entries": rows[-tail:], "total": len(rows)})


async def audit_verify(request: Request) -> JSONResponse:
    ok, msg = request.app.state.agent.audit.verify()
    return _json({"ok": ok, "message": msg})


async def system(request: Request) -> JSONResponse:
    from ..a2a.logistics_agent import agent_card
    agent = request.app.state.agent
    s = request.app.state.settings
    kb = agent.retriever.kb
    return _json({
        "llm": await asyncio.to_thread(llm.status),
        "protocol_versions": agent.tools.protocol_versions,
        "tools": agent.tools.tool_catalog,
        "agent_card": agent_card(s.logistics_base_url),
        "graph": [{"src": a, "label": lbl, "dst": b} for a, lbl, b in agent.graph.describe()],
        "knowledge_base": {"documents": len(kb.docs), "chunks": len(kb.chunks),
                           "approved": sorted(kb.approved_ids)},
        "settings": {"auto_refund_limit_inr": s.auto_refund_limit_inr, "runtime_dir": s.runtime_dir,
                     "data_dir": s.data_dir, "logistics_base_url": s.logistics_base_url,
                     "max_tool_attempts": s.max_tool_attempts},
    })


async def set_llm(request: Request) -> JSONResponse:
    body = await request.json()
    prov = body.get("provider", "none")
    if prov not in ("none", "ollama", "openai", "anthropic"):
        return _err("provider must be none, ollama, openai or anthropic")
    os.environ["LLM_PROVIDER"] = prov           # llm.py reads settings on every call, so this applies at once
    if body.get("model") is not None:
        os.environ["LLM_MODEL"] = str(body["model"]).strip()
    return _json({"llm": llm.describe(), "status": await asyncio.to_thread(llm.status)})


async def reset(request: Request) -> JSONResponse:
    if request.app.state.eval["running"]:
        return _err("Wait for the evaluation to finish.", 409)
    s = request.app.state.settings
    async with request.app.state.lock:
        problems: list[str] = []
        if s.runtime_dir.exists():
            for p in s.runtime_dir.iterdir():
                try:
                    shutil.rmtree(p) if p.is_dir() else p.unlink()
                except OSError as exc:   # e.g. a file held open on Windows
                    problems.append(f"{p.name}: {exc}")
        s.ensure_dirs()
    return _json({"reset": not problems, "runtime_dir": s.runtime_dir, "problems": problems})


def create_app(open_url: str | None = None) -> Starlette:
    app = Starlette(lifespan=lifespan, routes=[
        Route("/", index),
        Route("/api/meta", meta),
        Route("/api/handle", handle, methods=["POST"]),
        Route("/api/approvals", approvals),
        Route("/api/approvals/{approval_id}", decide_approval, methods=["POST"]),
        Route("/api/eval/start", eval_start, methods=["POST"]),
        Route("/api/eval/status", eval_status),
        Route("/api/eval/csv", eval_csv_download),
        Route("/api/idempotency", idempotency, methods=["POST"]),
        Route("/api/audit", audit),
        Route("/api/audit/verify", audit_verify),
        Route("/api/system", system),
        Route("/api/llm", set_llm, methods=["POST"]),
        Route("/api/reset", reset, methods=["POST"]),
    ])
    app.state.open_url = open_url
    return app


def serve(host: str = "127.0.0.1", port: int = 8800, open_browser: bool = True) -> None:
    import uvicorn
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{shown}:{port}/"
    print(f"Refund agent GUI on {url}   (starting the MCP servers...)  Ctrl+C to stop")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("WARNING: the GUI has no login. Anyone who can reach this address can act as any customer "
              "and approve refunds. Use 127.0.0.1 unless you are on a trusted network.")
    uvicorn.run(create_app(url if open_browser else None), host=host, port=port, log_level="warning")


def main(argv: list[str] | None = None) -> int:
    """Entry point of the `refund-agent-gui` command (same as `refund-agent gui`)."""
    from ..cli import main as cli_main
    import sys
    return cli_main(["gui", *(sys.argv[1:] if argv is None else argv)])
