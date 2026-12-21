"""Run every evidence script and save its console output to evidence/outputs/.

    uv run python evidence/run_all.py

Each script runs in a fresh temporary runtime and prints [PASS]/[FAIL] lines; this runner prints a
one-line verdict per requirement at the end.
"""
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs"
SCRIPTS = [
    ("e01_decision_accuracy.py", "Target: decision accuracy >= 18/20"),
    ("e02_refund_limit.py", "Target: never refunds above the limit"),
    ("e03_must_pass_idempotency.py", "MUST PASS: no second refund"),
    ("e04_agent_workflow.py", "Agent workflow: branch, bounded retry, human approval"),
    ("e05_agentic_rag.py", "Agentic RAG: source, grade, rewrite, cite / don't know"),
    ("e06_mcp.py", "MCP 2026-07-28: two servers, read/write separated"),
    ("e07_a2a.py", "A2A 1.0: second agent, Agent Card, task"),
    ("e08_guardrails.py", "Guardrails: input, retrieval, tool, output + audit"),
    ("e09_test_suite.py", "Automated tests"),
    ("e10_local_llm.py", "Optional local LLM (Ollama): understanding only"),
]


def main() -> int:
    OUT.mkdir(exist_ok=True)
    results = []
    for script, label in SCRIPTS:
        t0 = time.time()
        proc = subprocess.run([sys.executable, str(HERE / script)], capture_output=True, text=True, cwd=HERE.parent)
        text = proc.stdout + (("\n[stderr]\n" + proc.stderr) if proc.returncode and proc.stderr else "")
        (OUT / script.replace(".py", ".txt")).write_text(text, encoding="utf-8")
        passed = proc.returncode == 0 and "[FAIL]" not in proc.stdout
        results.append((script, label, passed, time.time() - t0, proc.stdout.count("[PASS]")))
        print(f"{'PASS' if passed else 'FAIL'}  {label:58} {time.time() - t0:5.1f}s")
    print()
    print(f"{sum(r[2] for r in results)}/{len(results)} evidence scripts passed; "
          f"{sum(r[4] for r in results)} individual [PASS] checks")
    return 0 if all(r[2] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
