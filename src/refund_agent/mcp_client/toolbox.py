"""MCP client side: one session per server, read/write separation, and the tool-call guardrail.

    async with MCPToolbox(settings, audit) as tools:
        await tools.call("fetch_order", "get_order", {...}, ctx)

Each call is: guard -> audit(request) -> MCP tools/call -> audit(result).
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import AsyncExitStack
from typing import Any

from mcp import Client, StdioServerParameters

from ..config import Settings
from ..guardrails.audit import AuditLog
from ..guardrails.tool_guard import READ_TOOLS, WRITE_TOOLS, check_tool_call
from ..workflow.retry import TransientError

REQUIRED_MCP_VERSION = os.environ.get("MCP_REQUIRED_VERSION", "2026-07-28")

TOOL_TO_SERVER = {"get_order": "orders", "list_customer_orders": "orders",
                  "get_refund_status": "payments", "create_refund": "payments"}


class ToolBlocked(Exception):
    pass


class MCPToolbox:
    def __init__(self, settings: Settings, audit: AuditLog, extra_env: dict[str, str] | None = None):
        self.settings = settings
        self.audit = audit
        self.extra_env = extra_env or {}
        self._stack = AsyncExitStack()
        self.clients: dict[str, Client] = {}
        self.protocol_versions: dict[str, str] = {}
        self.tool_catalog: dict[str, dict[str, Any]] = {}

    def _params(self, module: str) -> StdioServerParameters:
        env = dict(os.environ)
        env.update({"REFUND_DATA_DIR": str(self.settings.data_dir),
                    "REFUND_RUNTIME_DIR": str(self.settings.runtime_dir),
                    "AUTO_REFUND_LIMIT_INR": str(self.settings.auto_refund_limit_inr)})
        env.update(self.extra_env)
        return StdioServerParameters(command=sys.executable, args=["-m", module], env=env)

    async def __aenter__(self) -> "MCPToolbox":
        try:
            await self._connect()
        except BaseException:
            # __aexit__ is not called when __aenter__ fails: close any server already started.
            await self._stack.aclose()
            raise
        return self

    async def _connect(self) -> None:
        for name, module in (("orders", "refund_agent.mcp_servers.order_server"),
                             ("payments", "refund_agent.mcp_servers.payment_server")):
            client = await self._stack.enter_async_context(Client(self._params(module)))
            self.clients[name] = client
            self.protocol_versions[name] = client.protocol_version
            if client.protocol_version != REQUIRED_MCP_VERSION:
                raise RuntimeError(f"{name} server negotiated MCP {client.protocol_version}, "
                                   f"expected {REQUIRED_MCP_VERSION}")
            for tool in (await client.list_tools()).tools:
                ann = tool.annotations
                self.tool_catalog[tool.name] = {"server": name, "read_only": bool(ann and ann.read_only_hint),
                                                "idempotent": bool(ann and ann.idempotent_hint)}
        # Read/write separation check: the order server must expose read-only tools only.
        for tool, info in self.tool_catalog.items():
            if info["server"] == "orders" and not info["read_only"]:
                raise RuntimeError(f"order server exposes a non read-only tool: {tool}")
            if tool in WRITE_TOOLS and info["read_only"]:
                raise RuntimeError(f"{tool} is expected to be a write tool")

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.aclose()

    async def call(self, node: str, tool: str, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        request_id = ctx.get("request_id", "-")
        check = check_tool_call(tool, args, {**ctx, "node": node,
                                             "auto_refund_limit": self.settings.auto_refund_limit_inr})
        kind = "write" if tool in WRITE_TOOLS else "read" if tool in READ_TOOLS else "unknown"
        self.audit.record(request_id, "tool_guard", {"tool": tool, "kind": kind, "node": node, "args": args,
                                                     "allowed": check.allowed, "reason": check.reason})
        if not check.allowed:
            raise ToolBlocked(check.reason)
        client = self.clients[TOOL_TO_SERVER[tool]]
        try:
            result = await client.call_tool(tool, args, read_timeout_seconds=15)
        except Exception as exc:  # transport-level problem
            raise TransientError(f"{tool} transport error: {exc}") from exc
        text = "".join(getattr(c, "text", "") for c in result.content)
        if result.is_error:
            self.audit.record(request_id, "tool_error", {"tool": tool, "error": text})
            if "TRANSIENT" in text or "timeout" in text.lower():
                raise TransientError(text)
            raise RuntimeError(f"{tool} failed: {text}")
        payload = result.structured_content or json.loads(text)
        if isinstance(payload, dict) and set(payload) == {"result"}:
            payload = payload["result"]
        self.audit.record(request_id, "tool_result", {"tool": tool, "result": payload})
        return payload
