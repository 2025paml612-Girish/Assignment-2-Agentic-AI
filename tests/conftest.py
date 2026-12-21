import os

import pytest

# One logistics port for the whole test session, away from the default 8765.
os.environ.setdefault("LOGISTICS_PORT", "8799")
os.environ.setdefault("RETRY_BASE_DELAY_S", "0.05")


@pytest.fixture(autouse=True)
def fresh_runtime(tmp_path, monkeypatch):
    """Every test gets an empty payments ledger, approval queue and audit log."""
    monkeypatch.setenv("REFUND_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("APPROVAL_MODE", "queue")
    # Tests use the deterministic path unless a test opts in, even if your .env enables an LLM.
    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    from refund_agent import llm
    llm._ollama_health["checked_at"] = 0.0
    yield tmp_path / "runtime"
