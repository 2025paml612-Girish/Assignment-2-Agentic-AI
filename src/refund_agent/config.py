"""Central configuration. Every value can be overridden with an environment variable."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines, '#' comments). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = (x.strip() for x in line.split("=", 1))
            os.environ.setdefault(key, value)


_load_dotenv(PROJECT_ROOT / ".env")


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: _env_path("REFUND_DATA_DIR", PROJECT_ROOT / "data"))
    runtime_dir: Path = field(default_factory=lambda: _env_path("REFUND_RUNTIME_DIR", PROJECT_ROOT / "runtime"))

    # Guardrail: hard limit for refunds issued without a human (INR).
    auto_refund_limit_inr: int = field(default_factory=lambda: int(os.environ.get("AUTO_REFUND_LIMIT_INR", "2000")))

    # A2A logistics partner agent.
    logistics_host: str = field(default_factory=lambda: os.environ.get("LOGISTICS_HOST", "127.0.0.1"))
    logistics_port: int = field(default_factory=lambda: int(os.environ.get("LOGISTICS_PORT", "8765")))

    # Bounded retry loop.
    max_tool_attempts: int = field(default_factory=lambda: int(os.environ.get("MAX_TOOL_ATTEMPTS", "3")))
    retry_base_delay_s: float = field(default_factory=lambda: float(os.environ.get("RETRY_BASE_DELAY_S", "0.2")))

    # Agentic RAG.
    max_query_rewrites: int = field(default_factory=lambda: int(os.environ.get("MAX_QUERY_REWRITES", "2")))
    relevance_threshold: float = field(default_factory=lambda: float(os.environ.get("RELEVANCE_THRESHOLD", "0.35")))

    # Human approval mode: queue | interactive | auto-approve | auto-reject
    approval_mode: str = field(default_factory=lambda: os.environ.get("APPROVAL_MODE", "queue"))

    # Optional LLM (understanding + query rewrite only). none | ollama | openai | anthropic
    llm_provider: str = field(default_factory=lambda: os.environ.get("LLM_PROVIDER", "none").strip().lower())
    llm_model: str = field(default_factory=lambda: os.environ.get("LLM_MODEL", "").strip())
    llm_timeout_s: float = field(default_factory=lambda: float(os.environ.get("LLM_TIMEOUT_S", "60")))
    # Local LLM via Ollama (https://ollama.com). No API key; the model runs on this machine.
    ollama_base_url: str = field(default_factory=lambda: os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"))
    ollama_keep_alive: str = field(default_factory=lambda: os.environ.get("OLLAMA_KEEP_ALIVE", "10m"))

    @property
    def orders_file(self) -> Path:
        return self.data_dir / "orders.json"

    @property
    def shipments_file(self) -> Path:
        return self.data_dir / "shipments.json"

    @property
    def kb_dir(self) -> Path:
        return self.data_dir / "knowledge_base"

    @property
    def payments_db(self) -> Path:
        return self.runtime_dir / "payments.db"

    @property
    def approvals_db(self) -> Path:
        return self.runtime_dir / "approvals.db"

    @property
    def audit_log(self) -> Path:
        return self.runtime_dir / "audit.jsonl"

    @property
    def logistics_base_url(self) -> str:
        return f"http://{self.logistics_host}:{self.logistics_port}"

    def ensure_dirs(self) -> None:
        self.runtime_dir.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s
