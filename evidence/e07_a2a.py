"""EVIDENCE 7 - A2A (1.0): a second agent with its own Agent Card, called through a task.

Shows the raw HTTP traffic: Agent Card discovery, SendMessage creating a task, GetTask polling
through TASK_STATE_WORKING to TASK_STATE_COMPLETED with an artifact (delivery status + proof),
the REJECTED / FAILED / CANCELED states, JSON-RPC errors, the 503 + retry path, and finally the
refund agent using the partner inside its workflow.
"""
from _common import banner, check, isolate, kv, pjson, section, wrap

isolate(8907)

import asyncio
import time
import uuid
from datetime import date

import httpx

from refund_agent.a2a.client import A2AClient
from refund_agent.a2a.logistics_agent import ensure_running
from refund_agent.config import get_settings
from refund_agent.models import RefundRequest
from refund_agent.workflow.agent import open_agent
from refund_agent.workflow.retry import with_retry

s = get_settings()
ok = True
banner("EVIDENCE 7: A2A 1.0 - LOGISTICS PARTNER AGENT CALLED THROUGH A TASK")
kv("partner started as", ensure_running(s))
base = s.logistics_base_url

section("1. Agent Card discovery: GET /.well-known/agent-card.json")
card = httpx.get(base + "/.well-known/agent-card.json").json()
pjson(card)
iface = card["supportedInterfaces"][0]
ok &= check("card advertises A2A 1.0 over JSON-RPC", iface["protocolBinding"] == "JSONRPC" and iface["protocolVersion"] == "1.0")
ok &= check("card lists the delivery_status skill", card["skills"][0]["id"] == "delivery_status")
EP = iface["url"]
H = {"A2A-Version": "1.0"}


def rpc(method, params, show=True):
    body = {"jsonrpc": "2.0", "id": uuid.uuid4().hex[:8], "method": method, "params": params}
    r = httpx.post(EP, json=body, headers=H)
    if show:
        print(f">>> POST {EP.replace(base, '')}  {method}")
        pjson(body)
        print(f"<<< HTTP {r.status_code}  A2A-Version: {r.headers.get('A2A-Version')}")
        pjson(r.json())
    return r


section("2. SendMessage creates a task (TRK-1009, a delivered parcel)")
msg = {"messageId": "msg-evidence-1", "role": "ROLE_USER",
       "parts": [{"data": {"tracking_id": "TRK-1009", "order_id": "O1009"}, "mediaType": "application/json"},
                 {"text": "delivery_status"}]}
task = rpc("SendMessage", {"message": msg}).json()["result"]["task"]
ok &= check("task created in TASK_STATE_WORKING", task["status"]["state"] == "TASK_STATE_WORKING")

section("3. GetTask polling until a terminal state")
states = []
for i in range(25):
    t = rpc("GetTask", {"id": task["id"]}, show=False).json()["result"]
    states.append(t["status"]["state"])
    print(f"   poll {i + 1}: {t['status']['state']}")
    if t["status"]["state"] == "TASK_STATE_COMPLETED":
        break
    time.sleep(0.1)
print("final task:")
pjson(t)
ok &= check("WORKING -> COMPLETED with a delivery-status artifact containing proof",
            states[-1] == "TASK_STATE_COMPLETED" and t["artifacts"][0]["parts"][0]["data"]["proof"] is not None)

section("4. Other task states")
r = rpc("SendMessage", {"message": {"messageId": "m2", "role": "ROLE_USER", "parts": [{"text": "where is my parcel?"}]}}, show=False)
st_rej = r.json()["result"]["task"]["status"]
kv("no tracking_id", f"{st_rej['state']} - {st_rej['message']['parts'][0]['text']}")
r = rpc("SendMessage", {"message": {**msg, "messageId": "m3", "parts": [{"data": {"tracking_id": "TRK-NOPE"}}]}}, show=False)
tid = r.json()["result"]["task"]["id"]; time.sleep(0.5)
st_fail = rpc("GetTask", {"id": tid}, show=False).json()["result"]["status"]
kv("unknown tracking id", f"{st_fail['state']} - {st_fail['message']['parts'][0]['text']}")
r = rpc("SendMessage", {"message": {**msg, "messageId": "m4"}}, show=False)
tid = r.json()["result"]["task"]["id"]
st_can = rpc("CancelTask", {"id": tid}, show=False).json()["result"]["status"]["state"]
kv("cancel while working", st_can)
ok &= check("REJECTED, FAILED and CANCELED states work",
            (st_rej["state"], st_fail["state"], st_can) == ("TASK_STATE_REJECTED", "TASK_STATE_FAILED", "TASK_STATE_CANCELED"))

section("5. JSON-RPC errors")
kv("unknown task id", rpc("GetTask", {"id": "task-missing"}, show=False).json()["error"])
kv("unknown method", rpc("DeleteEverything", {}, show=False).json()["error"])

section("6. Transient failure + bounded retry (TRK-FLAKY-1017 answers 503 the first time)")
log = []
res = asyncio.run(with_retry(lambda: A2AClient(base).delivery_status("TRK-FLAKY-1017", "O1017"),
                             attempts=3, base_delay=0.05, label="a2a:delivery_status", log=log))
for e in log:
    kv(f"attempt {e['attempt']}", e["outcome"])
kv("result", {k: res[k] for k in ("task_id", "state", "status", "promised_date")})
ok &= check("503 retried, task then completed", res["state"] == "TASK_STATE_COMPLETED" and len(log) == 2)

section("7. The refund agent calls the partner inside its workflow (node check_delivery)")


async def e2e():
    out = []
    async with open_agent(s) as agent:
        for cust, m, d in [("C005", "Order O1009 was never received.", "2026-12-05"),
                           ("C003", "My order O1006 never arrived.", "2026-12-10"),
                           ("C005", "My headphones O1010 have not arrived yet.", "2026-12-10")]:
            st = await agent.handle(RefundRequest(cust, m, date.fromisoformat(d)))
            print(f"\n   {cust}: {m!r}")
            kv("   partner card", agent.a2a.card["name"])
            kv("   A2A task", f"{st.delivery['task_id']} {st.delivery['state']} status={st.delivery['status']}")
            kv("   decision", f"{st.final_decision} ({st.decision.reason_code})")
            wrap("reply: " + st.reply, 6)
            out.append(st.final_decision)
    return out


ok &= check("proof -> reject, lost -> refund, in transit within grace -> reject", asyncio.run(e2e()) == ["reject", "refund", "reject"])
print()
check("EVIDENCE 7 overall", ok)
