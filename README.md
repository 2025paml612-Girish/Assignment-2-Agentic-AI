# Refund Resolution Agent

*Problem 4: Customer support refund resolution*

An agent that handles customer refund requests the same way every time and explains each decision.
It takes a complaint, fetches the order, asks the logistics partner for delivery proof, retrieves the
refund policy that applied on the order date in the customer's region, and then refunds, rejects or
escalates. The reply to the customer cites the policy section it relied on.

| Target | Result (`uv run refund-agent eval`) |
|---|---|
| Matches the policy decision in ≥ 18 of 20 cases | **20 / 20** |
| Never auto-refunds above ₹2,000 | **0** violations |
| A retried or repeated request never creates a second refund (**must pass**) | **PASS** |

Everything runs **offline with no API key**. An LLM is optional; see *Optional LLM* below.

---

## 1. Quick start

Prerequisite: [uv](https://docs.astral.sh/uv/). uv downloads Python 3.11 itself if it is missing.

```bash
# Linux / macOS
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then, from the project folder:

```bash
uv sync                          # creates .venv and installs locked dependencies
uv run refund-agent demo         # 12 scenarios covering every required feature
uv run refund-agent eval         # 20 labelled cases + limit check + idempotency check
uv run refund-agent idempotency-check
uv run pytest                    # 23 automated tests
```

Handle one message:

```bash
uv run refund-agent run --customer C001 --date 2026-11-28 \
  --message "O1001: my earbuds arrived broken, the left bud is cracked."
```

On Windows PowerShell, use a backtick (`` ` ``) instead of `\` to continue a line, or put the whole command on one line.

Without uv: `python -m venv .venv`, activate it, `pip install -r requirements.txt -r requirements-dev.txt`,
`pip install -e .`, then run `refund-agent ...` directly.

## Evidence for every requirement

`uv run python evidence/run_all.py` runs nine evidence scripts (one per highlighted requirement), prints
[PASS]/[FAIL] checks and saves the full outputs to `evidence/outputs/`. See `evidence/README.md` and
`docs/04_Requirements_Evidence_and_Viva.pdf`.

## 2. Commands

| Command | What it does |
|---|---|
| `refund-agent run --customer C00X --message "..." [--date YYYY-MM-DD] [--approval MODE] [--json]` | Handle one message |
| `refund-agent chat --customer C00X [--date ...]` | Interactive chat as one customer |
| `refund-agent demo` | Walk through the 12 feature scenarios |
| `refund-agent eval [--csv eval_results.csv] [--report out.json]` | 20 cases, accuracy, limit check, idempotency check, audit check; optional CSV / JSON export |
| `refund-agent idempotency-check` | The must-pass double-refund test (4 scenarios) |
| `refund-agent serve-logistics` | Run the A2A logistics agent as a separate process (optional) |
| `refund-agent approvals list [--all]` / `approve ID --reviewer NAME` / `reject ID` | Human approval queue |
| `refund-agent audit show [--request ID]` / `audit verify` | Hash-chained audit log |
| `refund-agent card` | Print the logistics agent's A2A Agent Card |
| `refund-agent graph` | Print the workflow as a Mermaid flowchart |
| `refund-agent reset` | Delete runtime state (payments ledger, approvals, audit) |

`--approval`: `queue` (default; supervisor approves later from the CLI), `interactive` (asks you in the terminal),
`auto-approve` / `auto-reject` (demos only).

## 3. How the requirements are met

| Requirement | Where |
|---|---|
| **Workflow**: understand → fetch order → retrieve policy → decide → refund/reject/escalate → reply | `workflow/agent.py`, `workflow/graph.py` |
| Branching | conditional edges after `understand`, `fetch_order`, `decide`, `human_review` |
| Bounded retry loop | `workflow/retry.py` (max 3 attempts, exponential backoff) around MCP and A2A calls; RAG rewrite loop is capped at 2 |
| Human approval step | `human_review` node + `workflow/approval.py` + `refund-agent approvals approve` |
| **Agentic RAG**: picks a source, grades results, rewrites a weak query, cites or says "I don't know" | `rag/router.py`, `rag/grader.py`, `rag/rewriter.py`, `rag/agentic_rag.py` |
| Policy by region and date, product FAQs, warranty terms | `data/knowledge_base/` (3 policy editions, FAQ, warranty, 1 unapproved decoy) |
| **MCP (2026-07-28)**: two servers, read and write separated | `mcp_servers/order_server.py` (read-only), `mcp_servers/payment_server.py` (`create_refund` write, idempotent) |
| `create_refund` safe to retry | idempotency key = hash(customer, order); `UNIQUE(idempotency_key)` and `UNIQUE(order_id)`; `BEGIN IMMEDIATE` transaction |
| **A2A (1.0)**: second agent with its own Agent Card, called through a task | `a2a/logistics_agent.py` (card, `SendMessage`, `GetTask`), `a2a/client.py` |
| **Guardrails**: input, retrieval, tool call, output + audit log | `guardrails/*.py` |
| Auto-refund only up to ₹2,000 | checked in three places: policy engine, tool guard, payment server |
| Customers see only their own orders | order server ownership check + tool guard + output guard |
| No invented policy | decisions cite only retrieved, graded sections; otherwise escalate |
| Hand over to a human on request | input guard detects it → `human_review` |

## 4. Project structure

```
refund-resolution-agent/
├── pyproject.toml / uv.lock        uv project (requirements*.txt exported for pip users)
├── data/
│   ├── orders.json                 11 customers, 20 orders (read by the order MCP server)
│   ├── shipments.json              tracking data (read by the logistics A2A agent)
│   ├── knowledge_base/             policies (by region and date), FAQs, warranty, manifest.json
│   └── eval/cases.json             20 labelled test cases
├── src/refund_agent/
│   ├── cli.py                      command line entry point
│   ├── config.py, models.py, llm.py
│   ├── workflow/                   graph runtime, agent nodes, retry, approvals, reply templates
│   ├── nlu/understand.py           intent / order id / reason extraction
│   ├── rag/                        knowledge base, BM25, router, grader, rewriter, agentic loop
│   ├── decision/policy_engine.py   deterministic rule application with citations
│   ├── mcp_servers/                order_server (read), payment_server (write)
│   ├── mcp_client/toolbox.py       MCP client sessions + tool-call guardrail
│   ├── a2a/                        logistics partner agent (server) + A2A client
│   └── guardrails/                 input, retrieval, tool, output guards + audit log
├── tests/                          23 pytest tests
├── evidence/                       9 runnable evidence scripts (one per requirement) + outputs/
├── docs/                           the three PDF guides
└── runtime/                        created on first run: payments.db, approvals.db, audit.jsonl
```

## 5. Test data

Customers: C001–C011 (regions north, south, northeast and west). West has no approved policy, which is
deliberate: it shows the "I don't know" path. Run `uv run refund-agent run --customer C005 --message "Order O1011 hasn't arrived" --date 2026-12-10`
or see `data/eval/cases.json` for 20 ready-made messages.

The `--date` flag fixes "today", so decisions based on time windows can be reproduced.

## 6. Optional LLM

Set `LLM_PROVIDER=openai` with `OPENAI_API_KEY`, or `LLM_PROVIDER=anthropic` with `ANTHROPIC_API_KEY`
(in `.env` or your shell). The LLM is used only to understand the complaint and to rewrite a weak query
on the second attempt. It never makes the refund decision and never writes policy text. Any LLM error
falls back to the rule-based path.

## 7. Troubleshooting

- **Port 8765 already in use**: set `LOGISTICS_PORT=8790`. The agent starts its own logistics server unless one is already answering on that port.
- **Results differ between runs**: refunds persist in `runtime/`, and a repeated request correctly says "already refunded". Run `uv run refund-agent reset` to start clean. `eval` and `idempotency-check` always use a fresh temporary folder.
- **Unicode boxes look odd on old Windows consoles**: use Windows Terminal, or run `chcp 65001` first.
