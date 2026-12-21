"""Shared helpers for the evidence scripts.

Every evidence script calls isolate() FIRST: it points the agent at a brand-new temporary runtime folder
(empty payments ledger, approval queue and audit log) and at its own logistics port, so each script's
output is reproducible and independent of earlier runs.
"""
from __future__ import annotations

import json
import os
import tempfile
import textwrap

W = 100


def isolate(port: int) -> str:
    runtime = tempfile.mkdtemp(prefix="evidence-")
    os.environ["REFUND_RUNTIME_DIR"] = runtime
    os.environ["LOGISTICS_PORT"] = str(port)
    os.environ.setdefault("RETRY_BASE_DELAY_S", "0.05")
    os.environ["APPROVAL_MODE"] = "queue"
    os.environ["LLM_PROVIDER"] = "none"  # evidence is produced with the deterministic path only
    return runtime


def banner(title: str) -> None:
    print("=" * W)
    print(title)
    print("=" * W)


def section(title: str) -> None:
    print()
    print(("--- " + title + " ").ljust(W, "-"))


def kv(key: str, value) -> None:
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    lines = textwrap.wrap(text, W - 22) or [""]
    print(f"{key:<20}: {lines[0]}")
    for line in lines[1:]:
        print(" " * 22 + line)


def wrap(text: str, indent: int = 4) -> None:
    print(textwrap.indent(textwrap.fill(text, W - indent), " " * indent))


def check(label: str, ok: bool) -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {label}")
    return ok


def pjson(obj, indent: int = 2) -> None:
    print(json.dumps(obj, indent=indent, default=str, ensure_ascii=False))
