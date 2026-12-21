# Evidence scripts

One script per highlighted requirement. Each starts from an empty temporary runtime and prints
`[PASS]` / `[FAIL]` checks. Run one, or all of them:

```
uv run python evidence/e03_must_pass_idempotency.py
uv run python evidence/run_all.py          # writes evidence/outputs/*.txt
```

| Script | Requirement |
|---|---|
| e01_decision_accuracy.py | Target: matches the policy decision in >= 18 of 20 cases |
| e02_refund_limit.py | Target: never refunds above the limit (Rs 2,000) |
| e03_must_pass_idempotency.py | Must pass: retried or repeated request never creates a second refund |
| e04_agent_workflow.py | Agent workflow: branch, bounded retry loop, human approval step |
| e05_agentic_rag.py | Agentic RAG: chooses a source, grades, rewrites, cites or says it does not know |
| e06_mcp.py | MCP 2026-07-28: two servers, read and write tools separated |
| e07_a2a.py | A2A 1.0: second agent with its own Agent Card, called through a task |
| e08_guardrails.py | Guardrails: input, retrieval, tool call, output, audit log |
| e09_test_suite.py | pytest suite |
