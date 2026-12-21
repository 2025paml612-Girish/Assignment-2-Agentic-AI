"""EVIDENCE 10 - Optional local LLM via Ollama (understanding + query rewrite only).

If a real Ollama server with the configured model is running (OLLAMA_BASE_URL, default
http://localhost:11434) it is used; otherwise the stand-in server in
refund_agent/devtools/mock_ollama.py is started and the output says so clearly.
Shows: the HTTP contract (structured output), validation of the LLM answer, that the LLM only
changes UNDERSTANDING while the policy engine still makes every decision, and the fallback to
rules when Ollama is unavailable.
"""
from _common import banner, check, isolate, kv, section, wrap

isolate(8910)

import asyncio
import json
import os
from datetime import date

os.environ["LLM_PROVIDER"] = "ollama"
os.environ.setdefault("LLM_MODEL", "llama3.2")

from refund_agent import llm
from refund_agent.config import get_settings
from refund_agent.devtools import mock_ollama
from refund_agent.models import RefundRequest
from refund_agent.nlu.understand import understand
from refund_agent.workflow.agent import open_agent

ok = True
banner("EVIDENCE 10: OPTIONAL LOCAL LLM (OLLAMA) - understanding only, policy still decides")
real = llm.ollama_health(force=True)
if real["ok"]:
    kv("LLM backend", f"REAL Ollama at {get_settings().ollama_base_url}, model {llm.model_name()}")
else:
    kv("real Ollama", real["detail"])
    os.environ["OLLAMA_BASE_URL"] = mock_ollama.start_in_thread(8911)
    llm._ollama_health["checked_at"] = 0.0
    kv("LLM backend", f"STAND-IN mock Ollama at {os.environ['OLLAMA_BASE_URL']} (implements the Ollama HTTP API; "
                      "not a language model)")

section("1. llm.status()")
for k, v in llm.status().items():
    kv(k, v)

section("2. Rules vs LLM on paraphrased complaints")
msgs = ["My kettle from order 01005 came in pieces, the lid is gone.",
        "Order O1017 yoga mat never showed up.",
        "The speaker O1013 doesn't switch on at all.",
        "My order 01011 has not arrived yet."]
print(f"{'message':58} {'rules':14} {'LLM':14} via")
for m in msgs:
    os.environ["LLM_PROVIDER"] = "none"
    r = understand(m, False)
    os.environ["LLM_PROVIDER"] = "ollama"
    u = understand(m, False)
    print(f"{m[:58]:58} {r.reason:14} {u.reason:14} {u.method[:40]}")
ok &= check("LLM path answered", understand(msgs[0], False).method.startswith("llm:ollama"))

if mock_ollama.REQUESTS:
    section("3. The request the agent sent to Ollama POST /api/chat (structured output)")
    body = dict(mock_ollama.REQUESTS[-1])
    body["messages"] = [{"role": x["role"], "content": x["content"][:90] + ("..." if len(x["content"]) > 90 else "")}
                        for x in body["messages"]]
    print(json.dumps(body, indent=2)[:1800])
    ok &= check("stream=false, temperature 0, JSON Schema format", body["stream"] is False
                and body["options"]["temperature"] == 0 and isinstance(body["format"], dict))

section("4. End to end: LLM changes understanding, the policy engine still decides")


async def e2e(provider: str):
    os.environ["LLM_PROVIDER"] = provider
    async with open_agent(get_settings()) as agent:
        return await agent.handle(RefundRequest("C003", msgs[0], date(2026, 12, 2), request_id=f"LLM-{provider}"))


st_rules = asyncio.run(e2e("none"))
os.environ["REFUND_RUNTIME_DIR"] = os.environ["REFUND_RUNTIME_DIR"] + "-llm"  # fresh ledger
st_llm = asyncio.run(e2e("ollama"))
for label, st in (("rules only", st_rules), ("with LLM", st_llm)):
    print(f"\n   [{label}] understood via {st.understanding.method}")
    kv("   decision", f"{st.final_decision} ({st.decision.reason_code})")
    kv("   citations", [c.label() for c in st.decision.citations])
    wrap("reply: " + st.reply, 6)
ok &= check("rules: reason unclear -> escalate; LLM: damaged -> refund under POL-NE-2025 §3",
            st_rules.decision.reason_code == "reason_unclear" and st_llm.decision.reason_code == "damaged_within_window")

section("5. Fallback when Ollama is down")
os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:9"
llm._ollama_health["checked_at"] = 0.0
u = understand("O1001 arrived broken", False)
kv("method", u.method)
ok &= check("falls back to rules with the reason recorded", u.method.startswith("rules (LLM") and u.reason == "damaged")
print()
check("EVIDENCE 10 overall", ok)
