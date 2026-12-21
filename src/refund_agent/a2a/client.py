"""A2A 1.0 client used by the refund agent: discover the Agent Card, send a task, poll it to a terminal state."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx

from ..workflow.retry import TransientError
from .logistics_agent import TERMINAL


class A2AClient:
    def __init__(self, base_url: str, max_polls: int = 25, poll_interval: float = 0.1):
        self.base_url = base_url.rstrip("/")
        self.max_polls = max_polls
        self.poll_interval = poll_interval
        self.card: dict[str, Any] | None = None
        self.endpoint: str | None = None

    async def discover(self, client: httpx.AsyncClient) -> dict[str, Any]:
        r = await client.get(f"{self.base_url}/.well-known/agent-card.json")
        r.raise_for_status()
        card = r.json()
        iface = next((i for i in card.get("supportedInterfaces", [])
                      if i.get("protocolBinding") == "JSONRPC" and i.get("protocolVersion") == "1.0"), None)
        if not iface:
            raise RuntimeError("agent does not offer A2A 1.0 over JSON-RPC")
        if not any(s.get("id") == "delivery_status" for s in card.get("skills", [])):
            raise RuntimeError("agent card has no delivery_status skill")
        self.card, self.endpoint = card, iface["url"]
        return card

    async def _rpc(self, client: httpx.AsyncClient, method: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            r = await client.post(self.endpoint, json={"jsonrpc": "2.0", "id": uuid.uuid4().hex, "method": method,
                                                       "params": params}, headers={"A2A-Version": "1.0"})
        except httpx.HTTPError as exc:
            raise TransientError(f"A2A transport error: {exc}") from exc
        if r.status_code >= 500:
            raise TransientError(f"A2A HTTP {r.status_code}")
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"A2A error {body['error']}")
        return body["result"]

    async def delivery_status(self, tracking_id: str, order_id: str) -> dict[str, Any]:
        """One attempt: create a task and poll until it ends. Raises TransientError for retryable failures."""
        async with httpx.AsyncClient(timeout=5.0) as client:
            if self.endpoint is None:
                try:
                    await self.discover(client)
                except httpx.HTTPError as exc:
                    raise TransientError(f"agent card unreachable: {exc}") from exc
            message = {"messageId": "msg-" + uuid.uuid4().hex[:10], "role": "ROLE_USER",
                       "parts": [{"data": {"tracking_id": tracking_id, "order_id": order_id},
                                  "mediaType": "application/json"},
                                 {"text": "delivery_status"}]}
            task = (await self._rpc(client, "SendMessage", {"message": message}))["task"]
            for _ in range(self.max_polls):
                if task["status"]["state"] in TERMINAL:
                    break
                await asyncio.sleep(self.poll_interval)
                task = await self._rpc(client, "GetTask", {"id": task["id"]})
            else:
                raise TransientError("A2A task did not finish in time")
        state = task["status"]["state"]
        if state != "TASK_STATE_COMPLETED":
            raise RuntimeError(f"logistics task ended in {state}")
        data = task["artifacts"][0]["parts"][0]["data"]
        return {"task_id": task["id"], "state": state, **data}
