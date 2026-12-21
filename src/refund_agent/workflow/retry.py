"""Bounded retry loop with exponential backoff. Only TransientError is retried."""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, TypeVar

T = TypeVar("T")


class TransientError(Exception):
    """A failure worth retrying (timeout, 503, lost response)."""


class RetryExhausted(Exception):
    def __init__(self, attempts: int, last: Exception):
        super().__init__(f"gave up after {attempts} attempts: {last}")
        self.attempts, self.last = attempts, last


async def with_retry(fn: Callable[[], Awaitable[T]], *, attempts: int, base_delay: float, label: str,
                     log: list[dict[str, Any]] | None = None) -> T:
    last: Exception | None = None
    for n in range(1, attempts + 1):
        try:
            result = await fn()
            if log is not None and n > 1:
                log.append({"op": label, "attempt": n, "outcome": "ok"})
            return result
        except TransientError as exc:
            last = exc
            if log is not None:
                log.append({"op": label, "attempt": n, "outcome": f"transient: {exc}"})
            if n < attempts:
                await asyncio.sleep(base_delay * (2 ** (n - 1)))
    raise RetryExhausted(attempts, last or Exception("unknown"))
