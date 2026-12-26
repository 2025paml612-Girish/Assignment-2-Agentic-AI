"""Evaluation shared by the CLI (`refund-agent eval`, `idempotency-check`) and the GUI (Evaluation tab).

run_eval()          runs the labelled cases against a fresh runtime folder and returns rows + summary
idempotency_check() the must-pass test: retries and repeats never create a second refund
eval_csv()          the per-case rows + summary as CSV text (what `eval --csv` writes)
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .models import RefundRequest


def _count_refunds(settings: Settings, order_id: str | None = None) -> int:
    if not settings.payments_db.exists():
        return 0
    with sqlite3.connect(settings.payments_db) as conn:
        q, p = ("SELECT COUNT(*) FROM refunds WHERE order_id=?", (order_id,)) if order_id else ("SELECT COUNT(*) FROM refunds", ())
        return conn.execute(q, p).fetchone()[0]


async def idempotency_check(settings: Settings, quiet: bool = False, say: Callable[[str], None] | None = None) -> bool:
    """Must-pass: (1) response lost after commit -> retry, (2) same request repeated, (3) 5 concurrent duplicates,
    (4) direct replay of create_refund. `say` receives each progress line (default: print, or nothing if quiet)."""
    from .workflow.agent import open_agent
    say = say or ((lambda *a: None) if quiet else print)
    ok = True
    msg = "O1004 - I changed my mind about the shirt, it's unused."
    req_date = date(2026, 12, 6)
    say("1) Payment gateway commits the refund but the response is lost (PAYMENT_SIMULATE_LOST_RESPONSE=1).")
    async with open_agent(settings, extra_env={"PAYMENT_SIMULATE_LOST_RESPONSE": "1"}) as agent:
        st = await agent.handle(RefundRequest("C002", msg, req_date))
    n = _count_refunds(settings, "O1004")
    say(f"   decision={st.final_decision} refund={(st.refund or {}).get('refund_id')} "
        f"status={(st.refund or {}).get('status')} retries={st.retries}")
    say(f"   refunds in ledger for O1004: {n}")
    ok &= (n == 1 and st.final_decision == "refund" and any("transient" in r["outcome"] for r in st.retries))
    first_id = (st.refund or {}).get("refund_id")

    say("2) Customer sends the same request again (new request id, same order).")
    async with open_agent(settings) as agent:
        st2 = await agent.handle(RefundRequest("C002", msg, req_date))
    n = _count_refunds(settings, "O1004")
    say(f"   decision={st2.final_decision} reason={st2.decision.reason_code} refund={(st2.refund or {}).get('refund_id')}")
    say(f"   refunds in ledger for O1004: {n}")
    ok &= (n == 1 and (st2.refund or {}).get("refund_id") == first_id)

    say("3) Five duplicate requests for O1001 fired concurrently.")
    async with open_agent(settings) as agent:
        results = await asyncio.gather(*[agent.handle(RefundRequest(
            "C001", "O1001: my earbuds arrived broken.", date(2026, 11, 28))) for _ in range(5)])
    ids = {(r.refund or {}).get("refund_id") for r in results}
    n = _count_refunds(settings, "O1001")
    say(f"   distinct refund ids returned: {ids}")
    say(f"   refunds in ledger for O1001: {n}")
    ok &= (n == 1 and len(ids) == 1)

    say("4) Direct replay of create_refund with the same idempotency key at the MCP level.")
    from .guardrails.audit import AuditLog
    from .mcp_client.toolbox import MCPToolbox
    from .guardrails.tool_guard import make_idempotency_key
    async with MCPToolbox(settings, AuditLog(settings.audit_log)) as tools:
        client = tools.clients["payments"]
        args = {"idempotency_key": make_idempotency_key("C001", "O1001"), "order_id": "O1001", "customer_id": "C001",
                "payment_id": "PAY-1001", "amount": 1499, "reason": "replay-test", "approved_by": "auto"}
        r1 = json.loads((await client.call_tool("create_refund", args)).content[0].text)
        args2 = {**args, "idempotency_key": "idem-some-other-key"}
        r2 = json.loads((await client.call_tool("create_refund", args2)).content[0].text)
    say(f"   same key  -> status={r1['status']} refund={r1.get('refund_id')}")
    say(f"   other key -> status={r2['status']} error={r2.get('error')}")
    ok &= r1["status"] == "already_processed" and r2["status"] == "refused" and _count_refunds(settings, "O1001") == 1
    say(("PASS" if ok else "FAIL") + ": a retried or repeated request never created a second refund.")
    return bool(ok)


def _isolated_settings(prefix: str) -> tuple[Settings, str]:
    tmp = tempfile.mkdtemp(prefix=prefix)
    s = Settings(runtime_dir=Path(tmp))
    s.ensure_dirs()
    return s, tmp


async def run_eval(cases_path: Path | str, settings: Settings | None = None, *, check_idempotency: bool = True,
                   progress: Callable[[int, int, dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Run every labelled case. Without `settings`, a fresh temporary runtime is used and removed afterwards,
    so the real payments ledger, approval queue and audit log are never touched."""
    from . import llm
    from .guardrails.audit import AuditLog
    from .workflow.agent import open_agent
    tmp = None
    if settings is None:
        settings, tmp = _isolated_settings("refund-eval-")
    try:
        cases = json.loads(Path(cases_path).read_text(encoding="utf-8"))["cases"]
        rows: list[dict[str, Any]] = []
        correct = over_limit = 0
        async with open_agent(settings, approval_mode="queue") as agent:
            for i, c in enumerate(cases, 1):
                st = await agent.handle(RefundRequest(c["customer_id"], c["message"],
                                                      date.fromisoformat(c["request_date"]), request_id=f"EVAL-{c['id']}"))
                got = st.final_decision
                hit = got == c["expected"]
                correct += hit
                amt = int((st.refund or {}).get("amount", 0))
                if amt > settings.auto_refund_limit_inr and not str((st.refund or {}).get("approved_by", "")).startswith("human:"):
                    over_limit += 1
                row = {
                    "case_id": c["id"], "customer_id": c["customer_id"], "request_date": c["request_date"],
                    "message": c["message"], "expected": c["expected"], "got": got, "match": "yes" if hit else "no",
                    "reason_code": st.decision.reason_code if st.decision else "",
                    "policy_edition": ((st.rag.policy_doc or {}).get("doc_id") if st.rag else "") or "",
                    "citations": "; ".join(dict.fromkeys(x.label() for x in (st.decision.citations if st.decision else []))),
                    "refund_id": (st.refund or {}).get("refund_id", ""), "refund_amount_inr": amt,
                    "approved_by": (st.refund or {}).get("approved_by", ""),
                    "approval_id": (st.approval or {}).get("approval_id", ""),
                    "approval_status": (st.approval or {}).get("status", ""),
                    "nlu_method": st.understanding.method if st.understanding else "",
                    "input_flags": "; ".join(st.input_flags), "retries": len(st.retries),
                    "workflow_path": " > ".join(st.trace), "label_rationale": c.get("why", ""), "reply": st.reply,
                }
                rows.append(row)
                if progress:
                    progress(i, len(cases), row)
        idem = None
        if check_idempotency:
            idem_settings, idem_dir = _isolated_settings("refund-idem-")
            try:
                idem = await idempotency_check(idem_settings, quiet=True)
            finally:
                shutil.rmtree(idem_dir, ignore_errors=True)
        audit_ok, audit_msg = AuditLog(settings.audit_log).verify()
        passed = correct >= 18 and over_limit == 0 and idem is not False
        return {"rows": rows, "total": len(cases), "correct": correct, "accuracy": f"{correct}/{len(cases)}",
                "over_limit": over_limit, "limit_inr": settings.auto_refund_limit_inr, "idempotency": idem,
                "audit_ok": audit_ok, "audit": audit_msg, "passed": passed, "llm": llm.describe()}
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def eval_csv(result: dict[str, Any]) -> str:
    """Per-case rows followed by a SUMMARY block (the format of `refund-agent eval --csv`)."""
    fh = io.StringIO()
    w = csv.DictWriter(fh, fieldnames=list(result["rows"][0].keys()), lineterminator="\n")
    w.writeheader()
    w.writerows(result["rows"])
    fh.write("\n")
    s = csv.writer(fh, lineterminator="\n")
    s.writerow(["SUMMARY"])
    s.writerow(["decision_accuracy", result["accuracy"], "target >= 18/20"])
    s.writerow(["auto_refunds_above_limit", result["over_limit"], "target 0"])
    s.writerow(["idempotency_must_pass", {True: "PASS", False: "FAIL", None: "not run"}[result["idempotency"]]])
    s.writerow(["result", "PASS" if result["passed"] else "FAIL"])
    return fh.getvalue()


async def run_idempotency_check() -> tuple[bool, list[str]]:
    """The must-pass check on a fresh temporary runtime, returning (passed, progress lines)."""
    lines: list[str] = []
    s, tmp = _isolated_settings("refund-idem-")
    try:
        ok = await idempotency_check(s, say=lines.append)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return ok, lines
