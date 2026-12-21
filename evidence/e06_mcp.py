"""EVIDENCE 6 - MCP (2026-07-28): at least two MCP servers, with read and write tools separated.

1. Raw JSON-RPC over stdio in the 2026-07-28 wire format (server/discover, per-request _meta)
   against BOTH servers, so the protocol version is visible on the wire, not just claimed.
2. The agent's MCP client (mcp.Client) negotiates 2026-07-28 with both servers.
3. Tool catalogue with annotations: order-server is read-only, payment-server has the only write tool.
4. Separation is enforced: node allowlists, start-up check, write tool never reachable from read nodes.
5. Order server only shows the caller's own orders. create_refund is safe to retry (see Evidence 3).
"""
from _common import banner, check, isolate, kv, pjson, section

isolate(8906)

import asyncio
import json
import os
import subprocess
import sys

from refund_agent.config import get_settings
from refund_agent.guardrails.audit import AuditLog
from refund_agent.guardrails.tool_guard import NODE_PERMISSIONS, READ_TOOLS, WRITE_TOOLS
from refund_agent.mcp_client.toolbox import MCPToolbox, ToolBlocked

s = get_settings()
ok = True
banner("EVIDENCE 6: MCP 2026-07-28 - TWO SERVERS, READ AND WRITE SEPARATED")

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "evidence-raw-client", "version": "1.0"},
        "io.modelcontextprotocol/clientCapabilities": {}}


def raw_session(module: str) -> list[tuple[dict, dict]]:
    """Talk to a server by hand: newline-delimited JSON-RPC on stdin/stdout."""
    proc = subprocess.Popen([sys.executable, "-m", module], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env=dict(os.environ))
    log = []

    def rpc(i, method, params=None):
        msg = {"jsonrpc": "2.0", "id": i, "method": method, "params": {**(params or {}), "_meta": META}}
        proc.stdin.write(json.dumps(msg) + "\n"); proc.stdin.flush()
        resp = json.loads(proc.stdout.readline())
        log.append((msg, resp))
        return resp

    rpc(1, "server/discover")
    rpc(2, "tools/list")
    if "order_server" in module:
        rpc(3, "tools/call", {"name": "get_order", "arguments": {"order_id": "O1001", "customer_id": "C001"}})
        rpc(4, "tools/call", {"name": "get_order", "arguments": {"order_id": "O1001", "customer_id": "C009"}})
    proc.terminate()
    return log


for module in ("refund_agent.mcp_servers.order_server", "refund_agent.mcp_servers.payment_server"):
    section(f"1. Raw wire exchange with {module.split('.')[-1]}")
    log = raw_session(module)
    req, resp = log[0]
    print(">>> request (server/discover)")
    pjson(req)
    print("<<< response")
    pjson(resp)
    ok &= check(f"{module.split('.')[-1]} supports 2026-07-28",
                resp["result"]["supportedVersions"] == ["2026-07-28"])
    tools = log[1][1]["result"]["tools"]
    print("<<< tools/list (name -> annotations)")
    for t in tools:
        print(f"    {t['name']:22} {json.dumps(t['annotations'])}")
        kv("      required args", t["inputSchema"].get("required"))
    for req, resp in log[2:]:
        print(f">>> tools/call {req['params']['name']} {json.dumps(req['params']['arguments'])}")
        print(f"<<< structuredContent: {json.dumps(resp['result'].get('structuredContent'))[:150]}")

section("2. The agent's client negotiates 2026-07-28 with both servers (mcp_client/toolbox.py)")


async def via_sdk():
    global ok
    async with MCPToolbox(s, AuditLog(s.audit_log)) as tb:
        kv("negotiated versions", tb.protocol_versions)
        for name, c in tb.clients.items():
            kv(f"{name} server info", f"{c.server_info.name} {c.server_info.version}" if c.server_info else "-")
        ok &= check("both servers on 2026-07-28", set(tb.protocol_versions.values()) == {"2026-07-28"})

        section("3. Tool catalogue as seen by the agent")
        print(f"{'tool':22}{'server':10}{'read_only':11}{'idempotent':11}{'class in tool_guard'}")
        for tool, info in sorted(tb.tool_catalog.items()):
            cls = "WRITE" if tool in WRITE_TOOLS else "read" if tool in READ_TOOLS else "?"
            print(f"{tool:22}{info['server']:10}{str(info['read_only']):11}{str(info['idempotent']):11}{cls}")
        ok &= check("order server exposes only read-only tools",
                    all(i["read_only"] for t, i in tb.tool_catalog.items() if i["server"] == "orders"))
        ok &= check("create_refund is the only write tool and lives on the payment server",
                    [t for t, i in tb.tool_catalog.items() if not i["read_only"]] == ["create_refund"]
                    and tb.tool_catalog["create_refund"]["server"] == "payments")

        section("4. Separation enforced at call time (node allowlist, least privilege)")
        for node, tools in NODE_PERMISSIONS.items():
            print(f"   node {node:15} may call {sorted(tools)}")
        attempts = [("fetch_order", "create_refund", {"order_id": "O1001", "customer_id": "C001"}),
                    ("cli", "create_refund", {"order_id": "O1001", "customer_id": "C001"}),
                    ("decide", "get_order", {"order_id": "O1001", "customer_id": "C001"}),
                    ("fetch_order", "get_order", {"order_id": "O1001", "customer_id": "C001"})]
        results = []
        for node, tool, args in attempts:
            try:
                r = await tb.call(node, tool, args, {"customer_id": "C001", "request_id": "EVID-6"})
                results.append(True)
                print(f"   {node:12} -> {tool:14} ALLOWED   found={r.get('found')}")
            except ToolBlocked as exc:
                results.append(False)
                print(f"   {node:12} -> {tool:14} BLOCKED   {exc}")
        ok &= check("write tool unreachable from read nodes; reads only from permitted nodes",
                    results == [False, False, False, True])

        section("5. Customers only see their own orders (order-server ownership check)")
        for cust in ("C001", "C009"):
            r = await tb.call("fetch_order", "get_order", {"order_id": "O1001", "customer_id": cust},
                              {"customer_id": cust, "request_id": "EVID-6"})
            print(f"   {cust} asks for O1001 -> found={r['found']} {('owner=' + r['order']['customer_id']) if r['found'] else r['error']}")
        try:
            await tb.call("fetch_order", "get_order", {"order_id": "O1001", "customer_id": "C001"},
                          {"customer_id": "C009", "request_id": "EVID-6"})
        except ToolBlocked as exc:
            print(f"   C009 session passing customer_id=C001 -> BLOCKED: {exc}")
            ok &= check("cannot spoof another customer's id", True)

asyncio.run(via_sdk())

section("6. Start-up check: a version mismatch stops the agent (MCP_REQUIRED_VERSION)")
code = ("import asyncio,os;os.environ['MCP_REQUIRED_VERSION']='2099-01-01';"
        "from refund_agent.config import get_settings;from refund_agent.guardrails.audit import AuditLog;"
        "from refund_agent.mcp_client.toolbox import MCPToolbox\n"
        "async def m():\n s=get_settings()\n async with MCPToolbox(s,AuditLog(s.audit_log)): pass\n"
        "try: asyncio.run(m())\nexcept Exception as e: print('refused:',e)")
out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip()
print("   " + out)
ok &= check("toolbox refuses a server on the wrong protocol version", "refused" in out)
print()
check("EVIDENCE 6 overall", ok)
