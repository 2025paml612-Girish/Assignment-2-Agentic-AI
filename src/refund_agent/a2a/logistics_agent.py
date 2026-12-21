"""Second agent: the logistics partner, exposed over A2A 1.0 (JSON-RPC binding).

Discovery : GET  /.well-known/agent-card.json      (its Agent Card)
Calls     : POST /a2a/jsonrpc   methods SendMessage, GetTask, CancelTask
A task moves TASK_STATE_WORKING -> TASK_STATE_COMPLETED (artifact = delivery status + proof),
or TASK_STATE_FAILED for an unknown tracking id, or TASK_STATE_REJECTED for bad input.

Tracking ids containing 'FLAKY' answer HTTP 503 on the first attempt, so the caller's
bounded retry loop can be demonstrated.

Run standalone:  uv run refund-agent serve-logistics
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..config import Settings, get_settings

TERMINAL = {"TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_CANCELED", "TASK_STATE_REJECTED"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def agent_card(base_url: str) -> dict[str, Any]:
    return {
        "name": "SwiftShip Logistics Partner Agent",
        "description": "Reports delivery status, tracking events and proof of delivery for a shipment.",
        "version": "1.0.0",
        "provider": {"organization": "SwiftShip Logistics (simulated partner)", "url": base_url},
        "supportedInterfaces": [
            {"url": f"{base_url}/a2a/jsonrpc", "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}
        ],
        "capabilities": {"streaming": False, "pushNotifications": False, "extendedAgentCard": False},
        "defaultInputModes": ["application/json", "text/plain"],
        "defaultOutputModes": ["application/json"],
        "skills": [{
            "id": "delivery_status",
            "name": "Delivery status and proof of delivery",
            "description": "Given a tracking_id (and optionally order_id) returns status (delivered, in_transit, "
                           "lost), promised date, tracking events and proof of delivery if delivered.",
            "tags": ["logistics", "tracking", "proof-of-delivery"],
            "examples": ['{"tracking_id": "TRK-1009", "order_id": "O1009"}'],
            "inputModes": ["application/json"],
            "outputModes": ["application/json"],
        }],
    }


class LogisticsAgent:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.tasks: dict[str, dict[str, Any]] = {}
        self.flaky_seen: set[str] = set()
        self.shipments = json.loads(settings.shipments_file.read_text(encoding="utf-8"))

    # --- task processing -------------------------------------------------
    async def _work(self, task_id: str, payload: dict[str, Any]) -> None:
        await asyncio.sleep(0.3)  # pretend to query the carrier systems
        task = self.tasks[task_id]
        if task["status"]["state"] in TERMINAL:
            return
        trk = payload.get("tracking_id")
        shipment = self.shipments.get(trk)
        if shipment is None:
            task["status"] = {"state": "TASK_STATE_FAILED", "timestamp": _now(),
                              "message": self._agent_msg(task, f"Unknown tracking id {trk}")}
            return
        result = {"tracking_id": trk, "order_id": payload.get("order_id"), **shipment}
        task["artifacts"] = [{"artifactId": "art-" + uuid.uuid4().hex[:8], "name": "delivery-status",
                              "parts": [{"data": result, "mediaType": "application/json"}]}]
        task["status"] = {"state": "TASK_STATE_COMPLETED", "timestamp": _now(),
                          "message": self._agent_msg(task, f"Shipment {trk} status: {shipment['status']}")}

    @staticmethod
    def _agent_msg(task: dict[str, Any], text: str) -> dict[str, Any]:
        return {"messageId": "msg-" + uuid.uuid4().hex[:8], "role": "ROLE_AGENT", "contextId": task["contextId"],
                "taskId": task["id"], "parts": [{"text": text}]}

    # --- JSON-RPC methods --------------------------------------------------
    async def send_message(self, params: dict[str, Any]) -> dict[str, Any]:
        msg = params.get("message") or {}
        data = next((p["data"] for p in msg.get("parts", []) if isinstance(p, dict) and "data" in p), None)
        task_id = "task-" + uuid.uuid4().hex[:12]
        context_id = msg.get("contextId") or "ctx-" + uuid.uuid4().hex[:12]
        task = {"id": task_id, "contextId": context_id, "status": {"state": "TASK_STATE_SUBMITTED", "timestamp": _now()},
                "history": [msg], "artifacts": []}
        self.tasks[task_id] = task
        if not data or "tracking_id" not in data:
            task["status"] = {"state": "TASK_STATE_REJECTED", "timestamp": _now(),
                              "message": self._agent_msg(task, "A data part with tracking_id is required")}
            return {"task": task}
        task["status"] = {"state": "TASK_STATE_WORKING", "timestamp": _now()}
        asyncio.create_task(self._work(task_id, data))
        return {"task": task}

    async def get_task(self, params: dict[str, Any]) -> dict[str, Any]:
        task = self.tasks.get(params.get("id", ""))
        if task is None:
            raise KeyError(params.get("id"))
        return task

    async def cancel_task(self, params: dict[str, Any]) -> dict[str, Any]:
        task = await self.get_task(params)
        if task["status"]["state"] not in TERMINAL:
            task["status"] = {"state": "TASK_STATE_CANCELED", "timestamp": _now()}
        return task


def create_app(settings: Settings | None = None) -> Starlette:
    settings = settings or get_settings()
    agent = LogisticsAgent(settings)

    async def card(_: Request) -> JSONResponse:
        return JSONResponse(agent_card(settings.logistics_base_url))

    async def rpc(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        rid, method, params = body.get("id"), body.get("method"), body.get("params") or {}
        # Simulated transient outage for FLAKY tracking ids (first attempt only).
        if method == "SendMessage":
            parts = (params.get("message") or {}).get("parts", [])
            trk = next((p["data"].get("tracking_id") for p in parts if isinstance(p, dict) and "data" in p), "")
            if trk and "FLAKY" in trk and trk not in agent.flaky_seen:
                agent.flaky_seen.add(trk)
                return JSONResponse({"error": "service temporarily unavailable"}, status_code=503)
        handlers = {"SendMessage": agent.send_message, "GetTask": agent.get_task, "CancelTask": agent.cancel_task}
        if method not in handlers:
            return JSONResponse({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found"}})
        try:
            result = await handlers[method](params)
        except KeyError:
            return JSONResponse({"jsonrpc": "2.0", "id": rid, "error": {"code": -32001, "message": "TaskNotFoundError"}})
        return JSONResponse({"jsonrpc": "2.0", "id": rid, "result": result}, headers={"A2A-Version": "1.0"})

    return Starlette(routes=[Route("/.well-known/agent-card.json", card, methods=["GET"]),
                             Route("/a2a/jsonrpc", rpc, methods=["POST"])])


def serve(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    uvicorn.run(create_app(settings), host=settings.logistics_host, port=settings.logistics_port, log_level="warning")


_embedded: uvicorn.Server | None = None


def ensure_running(settings: Settings, timeout: float = 10.0) -> str:
    """Start the logistics agent in a background thread unless one already answers on the port."""
    global _embedded
    url = settings.logistics_base_url + "/.well-known/agent-card.json"
    try:
        httpx.get(url, timeout=0.5).raise_for_status()
        return "external"
    except Exception:
        pass
    if _embedded is None:
        config = uvicorn.Config(create_app(settings), host=settings.logistics_host, port=settings.logistics_port,
                                log_level="warning")
        _embedded = uvicorn.Server(config)
        threading.Thread(target=_embedded.run, daemon=True, name="logistics-a2a").start()
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            httpx.get(url, timeout=0.5).raise_for_status()
            return "embedded"
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("logistics A2A agent did not start")
