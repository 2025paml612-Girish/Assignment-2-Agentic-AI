"""The GUI page: one self-contained HTML document (CSS + JavaScript inline, no CDN), served at "/".

Tabs and the CLI command each one mirrors:
  Customer chat   -> refund-agent run / chat      (plus full agent state: path, RAG, MCP, A2A, audit)
  Demo scenarios  -> refund-agent demo            (each scenario one click, or all in order)
  Approvals       -> refund-agent approvals list | approve | reject
  Evaluation      -> refund-agent eval --csv  and  refund-agent idempotency-check
  Audit log       -> refund-agent audit show | verify
  System          -> refund-agent llm-check / card / graph / reset
"""

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Refund Resolution Agent</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 32 32%22%3E%3Crect width=%2232%22 height=%2232%22 rx=%227%22 fill=%22%2314213d%22/%3E%3Ctext x=%2216%22 y=%2222%22 font-size=%2216%22 text-anchor=%22middle%22 fill=%22white%22 font-family=%22Arial%22%3ERs%3C/text%3E%3C/svg%3E">
<style>
:root{--bg:#f5f6f8;--card:#fff;--ink:#1d2430;--muted:#667085;--line:#e3e6eb;--accent:#2457c5;--accent-soft:#e8effc;
--ok:#1f8a4c;--ok-soft:#e5f5ec;--bad:#c0392b;--bad-soft:#fbeaea;--warn:#b26a00;--warn-soft:#fff3dc;--info:#5b4bb7;--info-soft:#eeebfb;
--mono:ui-monospace,SFMono-Regular,Consolas,"Liberation Mono",monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{background:#14213d;color:#fff;padding:12px 22px;display:flex;align-items:center;gap:18px;flex-wrap:wrap}
header h1{font-size:17px;margin:0;font-weight:600}
header .sub{color:#b9c3d6;font-size:12.5px}
header .llm{margin-left:auto;font-size:12px;background:#24345a;padding:4px 10px;border-radius:12px}
nav{display:flex;gap:2px;background:#fff;border-bottom:1px solid var(--line);padding:0 16px;overflow-x:auto}
nav button{border:0;background:none;padding:11px 14px;font:inherit;color:var(--muted);cursor:pointer;border-bottom:2px solid transparent;white-space:nowrap}
nav button.on{color:var(--accent);border-bottom-color:var(--accent);font-weight:600}
nav .badge{background:var(--bad);color:#fff;border-radius:9px;padding:0 6px;font-size:11px;margin-left:4px}
main{padding:18px;max-width:1500px;margin:0 auto}
.tab{display:none}.tab.on{display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:14px}
.card h2{font-size:14.5px;margin:0 0 10px}.card h3{font-size:13px;margin:12px 0 6px;color:var(--muted);text-transform:uppercase;letter-spacing:.03em}
.grid{display:grid;grid-template-columns:360px 1fr;gap:14px;align-items:start}
.grid>*,.card{min-width:0}
td{overflow-wrap:anywhere}td.nw{white-space:nowrap;overflow-wrap:normal}
@media(max-width:980px){.grid{grid-template-columns:1fr}}
label{display:block;font-size:12.5px;color:var(--muted);margin:10px 0 4px}
input,select,textarea{width:100%;font:inherit;padding:7px 9px;border:1px solid #cfd4dc;border-radius:7px;background:#fff;color:var(--ink)}
textarea{resize:vertical;min-height:84px}
button.btn{font:inherit;border:1px solid var(--accent);background:var(--accent);color:#fff;border-radius:7px;padding:7px 14px;cursor:pointer}
button.btn.ghost{background:#fff;color:var(--accent)}
button.btn.okb{background:var(--ok);border-color:var(--ok)}button.btn.badb{background:var(--bad);border-color:var(--bad)}
button.btn:disabled{opacity:.55;cursor:wait}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.muted{color:var(--muted)}.small{font-size:12px}.mono{font-family:var(--mono);font-size:12.5px}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600;background:#fafbfc}
tr.click{cursor:pointer}tr.click:hover{background:var(--accent-soft)}
.pill{display:inline-block;padding:1px 9px;border-radius:10px;font-size:12px;font-weight:600}
.p-refund,.p-approved,.p-pass,.p-yes{background:var(--ok-soft);color:var(--ok)}
.p-reject,.p-rejected,.p-fail,.p-no{background:var(--bad-soft);color:var(--bad)}
.p-escalate,.p-pending{background:var(--warn-soft);color:var(--warn)}
.p-info,.p-closed{background:var(--info-soft);color:var(--info)}
.chat{display:flex;flex-direction:column;gap:10px;max-height:340px;overflow-y:auto;padding:4px}
.msg{max-width:80%;padding:9px 12px;border-radius:12px;white-space:pre-wrap}
.msg.cust{align-self:flex-end;background:var(--accent);color:#fff;border-bottom-right-radius:3px}
.msg.agent{align-self:flex-start;background:#eef1f5;border-bottom-left-radius:3px;cursor:pointer}
.msg.agent.sel{outline:2px solid var(--accent)}
.msg .meta{font-size:11.5px;opacity:.8;margin-top:4px}
.path{display:flex;flex-wrap:wrap;gap:4px;align-items:center}
.step{background:var(--accent-soft);color:var(--accent);border-radius:6px;padding:2px 8px;font-size:12px;font-family:var(--mono)}
.arrow{color:var(--muted)}
.kv{display:grid;grid-template-columns:170px 1fr;gap:3px 10px;font-size:13px}
.kv div:nth-child(odd){color:var(--muted)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
.tile{border:1px solid var(--line);border-radius:9px;padding:10px 12px;background:#fff}
.tile .v{font-size:22px;font-weight:700}.tile .k{font-size:12px;color:var(--muted)}
.notice{padding:9px 12px;border-radius:8px;margin:8px 0;font-size:13px}
.notice.warn{background:var(--warn-soft);color:#6b4100}.notice.err{background:var(--bad-soft);color:var(--bad)}.notice.ok{background:var(--ok-soft);color:#145c33}
.bar{height:8px;background:#e7eaf0;border-radius:5px;overflow:hidden}.bar>div{height:100%;background:var(--accent);width:0;transition:width .3s}
pre{background:#f7f8fa;border:1px solid var(--line);border-radius:7px;padding:8px 10px;overflow:auto;font-family:var(--mono);font-size:12px;margin:4px 0;max-height:320px}
details summary{cursor:pointer;color:var(--accent);font-size:12.5px}
.orders td{font-size:12.5px}
.demo-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}
.demo{border:1px solid var(--line);border-radius:10px;padding:12px;background:#fff;display:flex;flex-direction:column;gap:6px}
.demo .t{font-weight:600}.demo .m{font-size:12.5px;color:var(--muted)}
.demo .res{font-size:12.5px;border-top:1px dashed var(--line);padding-top:6px;margin-top:auto}
.empty{color:var(--muted);text-align:center;padding:24px}
</style>
</head>
<body>
<header>
  <h1>Refund Resolution Agent</h1>
  <span class="sub">Agentic workflow · agentic RAG · MCP · A2A · guardrails · human approval</span>
  <span class="llm" id="llmLabel">LLM: …</span>
</header>
<nav id="nav">
  <button data-tab="chat" class="on">Customer chat</button>
  <button data-tab="demo">Demo scenarios</button>
  <button data-tab="approvals">Approvals <span class="badge" id="pendingBadge" hidden>0</span></button>
  <button data-tab="eval">Evaluation</button>
  <button data-tab="audit">Audit log</button>
  <button data-tab="system">System</button>
</nav>
<main>

<!-- ============================ CHAT ============================ -->
<section class="tab on" id="tab-chat">
 <div class="grid">
  <div>
   <div class="card">
    <h2>Customer session</h2>
    <label for="cust">Signed-in customer (demo login)</label>
    <select id="cust"></select>
    <div class="small muted" style="margin-top:4px">The customer id comes from the session, never from the message text.</div>
    <label>Their orders <span class="small">(click one to put its id in the message)</span></label>
    <table class="orders"><thead><tr><th>Order</th><th>Item</th><th>Rs</th><th>Delivered</th></tr></thead><tbody id="orders"></tbody></table>
    <label for="date">Request date ("today" for the policy rules)</label>
    <input type="date" id="date">
    <label for="mode">Refunds above the limit</label>
    <select id="mode"></select>
   </div>
  </div>
  <div>
   <div class="card">
    <h2>Conversation</h2>
    <div class="chat" id="chat"><div class="empty">Choose a customer, type a message and press Send. Try a demo scenario too.</div></div>
    <label for="msg">Message</label>
    <textarea id="msg" placeholder="e.g. O1001: my earbuds arrived broken, the left bud is cracked."></textarea>
    <div class="row" style="margin-top:8px">
     <button class="btn" id="send">Send</button>
     <button class="btn ghost" id="clearChat">Clear conversation</button>
     <span class="small muted">Ctrl+Enter sends</span>
     <span id="sending" class="small muted"></span>
    </div>
   </div>
   <div id="details"></div>
  </div>
 </div>
</section>

<!-- ============================ DEMO ============================ -->
<section class="tab" id="tab-demo">
 <div class="card">
  <h2>Demo scenarios</h2>
  <p class="muted small" style="margin:0 0 10px">The same 12 scenarios as <span class="mono">uv run refund-agent demo</span>. Run them in order: scenario 11 repeats scenario 1 to show that no second refund is paid. "Open" shows the full result in the chat tab. For a clean run like the CLI demo, first press Reset in the System tab.</p>
  <div class="row"><button class="btn" id="runAll">Run all in order</button><span id="demoStatus" class="small muted"></span></div>
 </div>
 <div class="demo-grid" id="demos"></div>
</section>

<!-- ============================ APPROVALS ============================ -->
<section class="tab" id="tab-approvals">
 <div class="card">
  <h2>Human approval queue</h2>
  <p class="muted small" style="margin:0 0 10px">Refunds above the limit, payments that failed, and hand-overs wait here. Approving a refund pays it through the same tool guard and idempotent payment as the agent; every decision is written to the audit log with the reviewer's name.</p>
  <div class="row">
   <label style="margin:0">Show</label>
   <select id="apFilter" style="width:auto"><option value="pending">Pending</option><option value="all">All cases</option></select>
   <label style="margin:0">Reviewer</label><input id="reviewer" style="width:180px" placeholder="your name">
   <button class="btn ghost" id="apRefresh">Refresh</button>
  </div>
  <div id="apMsg"></div>
 </div>
 <div class="card"><div id="apList"></div></div>
</section>

<!-- ============================ EVAL ============================ -->
<section class="tab" id="tab-eval">
 <div class="card">
  <h2>Evaluation: 20 labelled cases</h2>
  <p class="muted small" style="margin:0 0 10px">Runs every case in a fresh temporary runtime, so your payments, approvals and audit log are not touched. Targets: accuracy at least 18/20, no automatic refund above the limit, idempotency PASS.</p>
  <div class="row"><button class="btn" id="evalRun">Run evaluation</button><a id="evalCsv" class="btn ghost" style="text-decoration:none;display:none" href="/api/eval/csv">Download CSV</a><span id="evalStatus" class="small muted"></span></div>
  <div class="bar" style="margin-top:10px"><div id="evalBar"></div></div>
  <div id="evalTiles" style="margin-top:12px"></div>
 </div>
 <div class="card"><div id="evalTable"><div class="empty">No results yet.</div></div></div>
 <div class="card">
  <h2>Idempotency check (must pass)</h2>
  <p class="muted small" style="margin:0 0 10px">A lost payment response, a repeated request, five concurrent duplicates and a direct replay of the payment tool must still give exactly one refund.</p>
  <div class="row"><button class="btn" id="idemRun">Run idempotency check</button><span id="idemStatus"></span></div>
  <pre id="idemOut" hidden></pre>
 </div>
</section>

<!-- ============================ AUDIT ============================ -->
<section class="tab" id="tab-audit">
 <div class="card">
  <h2>Audit log (hash-chained)</h2>
  <div class="row">
   <input id="auReq" style="width:230px" placeholder="request id, e.g. REQ-… (blank = all)">
   <label style="margin:0">Last</label><input id="auTail" type="number" value="100" style="width:90px">
   <button class="btn ghost" id="auRefresh">Show</button>
   <button class="btn" id="auVerify">Verify chain</button>
  </div>
  <div id="auMsg"></div>
 </div>
 <div class="card"><div id="auList"></div></div>
</section>

<!-- ============================ SYSTEM ============================ -->
<section class="tab" id="tab-system">
 <div class="card">
  <h2>Optional LLM</h2>
  <p class="muted small" style="margin:0 0 10px">Used only to understand messages and for the second query rewrite; its answer is validated and the rules take over on any problem. "none" is fully offline.</p>
  <div class="row">
   <select id="llmProv" style="width:160px"><option>none</option><option>ollama</option><option>openai</option><option>anthropic</option></select>
   <input id="llmModel" style="width:220px" placeholder="model (blank = default)">
   <button class="btn" id="llmApply">Apply and check</button>
  </div>
  <pre id="llmOut"></pre>
 </div>
 <div class="card"><h2>MCP servers and tools</h2><div id="sysTools"></div></div>
 <div class="card"><h2>Workflow graph</h2><div id="sysGraph"></div></div>
 <div class="card"><h2>Knowledge base and settings</h2><div id="sysKb"></div></div>
 <div class="card"><h2>A2A Agent Card (logistics partner)</h2><pre id="sysCard"></pre></div>
 <div class="card">
  <h2>Reset runtime state</h2>
  <p class="muted small" style="margin:0 0 10px">Deletes the payments ledger, the approval queue and the audit log (same as <span class="mono">refund-agent reset</span>).</p>
  <button class="btn badb" id="resetBtn">Reset</button> <span id="resetMsg" class="small"></span>
 </div>
</section>
</main>

<script>
"use strict";
const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pill = (v, cls) => v ? `<span class="pill p-${esc(cls || v)}">${esc(v)}</span>` : "";
const rs = n => "Rs " + Number(n || 0).toLocaleString("en-IN");
const ts = t => String(t || "").replace("T", " ").replace(/\+00:00$/, "").slice(0, 19);
const jpre = o => `<pre>${esc(JSON.stringify(o, null, 2))}</pre>`;
async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {"Content-Type": "application/json"}, ...opts,
                               body: opts.body ? JSON.stringify(opts.body) : undefined});
  let data; try { data = await r.json(); } catch { data = {error: `HTTP ${r.status}`}; }
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
let META = null, RESULTS = [], selected = -1;

/* ---------------- tabs ---------------- */
$("nav").addEventListener("click", e => {
  const b = e.target.closest("button[data-tab]"); if (!b) return;
  document.querySelectorAll("nav button").forEach(x => x.classList.toggle("on", x === b));
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.id === "tab-" + b.dataset.tab));
  ({approvals: loadApprovals, audit: loadAudit, system: loadSystem})[b.dataset.tab]?.();
});
function showTab(name) { document.querySelector(`nav button[data-tab="${name}"]`).click(); }

/* ---------------- start-up ---------------- */
async function init() {
  META = await api("/api/meta");
  $("llmLabel").textContent = "LLM: " + META.llm;
  $("cust").innerHTML = META.customers.map(c => `<option value="${esc(c.customer_id)}">${esc(c.customer_id)} · ${esc(c.name)} (${esc(c.region)})</option>`).join("");
  $("mode").innerHTML = Object.entries(META.approval_modes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  $("date").value = META.today;
  renderOrders(); renderDemos(); refreshBadge();
}
function renderOrders() {
  const c = META.customers.find(x => x.customer_id === $("cust").value);
  $("orders").innerHTML = (c?.orders || []).map(o => `<tr class="click" data-o="${esc(o.order_id)}"><td class="mono">${esc(o.order_id)}</td><td>${esc(o.item)}</td><td>${Number(o.amount).toLocaleString("en-IN")}</td><td>${esc(o.delivered_date || o.status)}</td></tr>`).join("")
    || `<tr><td colspan="4" class="muted">No orders</td></tr>`;
}
$("cust").addEventListener("change", renderOrders);
$("orders").addEventListener("click", e => {
  const tr = e.target.closest("tr[data-o]"); if (!tr) return;
  const m = $("msg"); m.value = (m.value.trim() ? m.value.trim() + " " : "") + tr.dataset.o + ": "; m.focus();
});

/* ---------------- chat ---------------- */
async function send(fromDemo) {
  const body = fromDemo || {customer_id: $("cust").value, message: $("msg").value, date: $("date").value, approval_mode: $("mode").value};
  if (!body.message.trim()) { $("msg").focus(); return null; }
  $("send").disabled = true; $("sending").textContent = "Agent is working…";
  try {
    const res = await api("/api/handle", {method: "POST", body});
    RESULTS.push(res); selected = RESULTS.length - 1;
    if (!fromDemo) $("msg").value = "";
    renderChat(); renderDetails(); refreshBadge();
    return res;
  } catch (err) {
    $("details").innerHTML = `<div class="notice err">${esc(err.message)}</div>`; return null;
  } finally { $("send").disabled = false; $("sending").textContent = ""; }
}
$("send").addEventListener("click", () => send());
$("msg").addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); });
$("clearChat").addEventListener("click", () => { RESULTS = []; selected = -1; renderChat(); $("details").innerHTML = ""; });

function renderChat() {
  if (!RESULTS.length) { $("chat").innerHTML = `<div class="empty">No messages yet.</div>`; return; }
  $("chat").innerHTML = RESULTS.map((r, i) => `
    <div class="msg cust">${esc(r.request.message)}<div class="meta">${esc(r.request.customer_id)} · ${esc(r.request.date)}</div></div>
    <div class="msg agent ${i === selected ? "sel" : ""}" data-i="${i}">${esc(r.reply)}
      <div class="meta">${pill(r.final_decision || "info", r.final_decision || "info")} ${esc(r.summary.reason_code || "")} · ${r.ms} ms · click for details</div></div>`).join("");
  $("chat").scrollTop = $("chat").scrollHeight;
}
$("chat").addEventListener("click", e => {
  const m = e.target.closest(".msg.agent"); if (!m) return;
  selected = +m.dataset.i; renderChat(); renderDetails();
});

function ragBlock(title, rag) {
  if (!rag) return "";
  const pd = rag.policy_doc;
  const guard = (rag.grades || []).find(g => g.step === "retrieval_guard");
  const attempts = (rag.grades || []).filter(g => g.step && g.step.startsWith("attempt_"));
  return `<h3>${esc(title)}</h3><div class="kv">
    <div>Evidence found</div><div>${rag.known ? pill("yes") : pill("no")} ${esc(rag.note)}</div>
    ${pd ? `<div>Policy edition</div><div><b>${esc(pd.doc_id)}</b> · ${esc(pd.title || "")} <span class="muted small">(from ${esc(pd.effective_from)}${pd.effective_to ? " to " + esc(pd.effective_to) : ""})</span></div>` : ""}
    <div>Queries (${rag.queries.length})</div><div>${rag.queries.map((q, i) => `<div class="small">${i ? "rewrite " + i : "original"}: <span class="mono">${esc(q)}</span></div>`).join("")}</div>
    ${guard ? `<div>Retrieval guard</div><div>kept ${guard.kept}, dropped ${guard.dropped.length}
       ${guard.dropped.length ? `<details><summary>why dropped</summary>${guard.dropped.map(d => `<div class="small mono">${esc(d.id)} · ${esc(d.why)}</div>`).join("")}</details>` : ""}</div>` : ""}
    ${attempts.map(a => `<div>${esc(a.step.replace("_", " "))}</div><div>${pill(a.grade, a.grade === "good" ? "yes" : "no")}
       ${(a.chunks || []).map(c => `<span class="small mono">${esc(c.chunk_id)} ${c.norm !== undefined ? "(" + Number(c.norm).toFixed(2) + ")" : ""}${c.relevant ? " ✓" : ""}</span>`).join(" · ")}</div>`).join("")}
    <div>Citations</div><div>${rag.citations.map(c => `<div><b>${esc(c.label)}</b> ${esc(c.title)}</div>`).join("") || "-"}</div>
  </div>
  ${rag.chunks.length ? `<details><summary>retrieved text</summary>${rag.chunks.map(c => `<pre>${esc(c.id)}\n${esc(c.text)}</pre>`).join("")}</details>` : ""}`;
}

function renderDetails() {
  const r = RESULTS[selected]; if (!r) { $("details").innerHTML = ""; return; }
  const s = r.summary, d = r.decision, ap = r.approval;
  const path = s.path.map(p => `<span class="step">${esc(p)}</span>`).join(`<span class="arrow">→</span>`);
  const canDecide = ap && ap.status === "pending";
  const apBox = ap ? `<h3>Human approval</h3><div class="kv">
      <div>Case</div><div><b>${esc(ap.approval_id)}</b> ${pill(ap.status)} <span class="muted">${esc(ap.kind)}</span></div>
      <div>Reason</div><div>${esc(ap.reason_code)} · ${esc(ap.summary)}</div>
      ${ap.reviewer ? `<div>Reviewer</div><div>${esc(ap.reviewer)} ${ap.note ? "· " + esc(ap.note) : ""}</div>` : ""}</div>
      ${canDecide ? `<div class="row" style="margin-top:8px"><input id="inlRev" style="width:170px" placeholder="reviewer name" value="${esc($("reviewer").value)}">
        <input id="inlNote" style="width:240px" placeholder="note (optional)">
        <button class="btn okb" data-act="approve">${ap.kind === "handover" ? "Close case" : "Approve"}</button>
        ${ap.kind === "handover" ? "" : `<button class="btn badb" data-act="reject">Reject</button>`}</div><div id="inlMsg"></div>` : ""}` : "";
  const o = r.order;
  $("details").innerHTML = `<div class="card">
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">Result for ${esc(s.request_id)}</h2><span class="small muted">${r.ms} ms</span></div>
    <div class="tiles" style="margin-top:10px">
      <div class="tile"><div class="k">Decision</div><div class="v">${pill(r.final_decision || "info", r.final_decision || "info")}</div><div class="small muted">${esc(s.reason_code || "")}</div></div>
      <div class="tile"><div class="k">Refund</div><div class="v">${r.refund ? rs(r.refund.amount) : "-"}</div><div class="small muted mono">${esc(r.refund?.refund_id || "")} ${esc(r.refund?.status || "")}</div></div>
      <div class="tile"><div class="k">Order</div><div class="v mono" style="font-size:18px">${esc(s.order_id || "-")}</div><div class="small muted">${esc(s.reason || "")}</div></div>
      <div class="tile"><div class="k">Citations</div><div style="font-weight:600">${[...new Set(s.citations)].map(esc).join("<br>") || "-"}</div></div>
    </div>
    <h3>Workflow path</h3><div class="path">${path}</div>
    ${d ? `<h3>Decision</h3><div class="kv"><div>Explanation</div><div>${esc(d.explanation)}</div><div>Amount</div><div>${rs(d.amount)}${d.amount > META.limit_inr ? ` <span class="small muted">(above the ${rs(META.limit_inr)} auto-refund limit)</span>` : ""}</div></div>` : ""}
    ${apBox}
    <h3>Guardrails and understanding</h3><div class="kv">
      <div>Input flags</div><div>${s.input_flags.length ? s.input_flags.map(f => pill(f, "escalate")).join(" ") : "none"}</div>
      ${r.sanitized_message !== r.request.message ? `<div>Sanitised text</div><div class="mono">${esc(r.sanitized_message)}</div>` : ""}
      ${r.understanding ? `<div>Understood</div><div>intent <b>${esc(r.understanding.intent)}</b>, order <b>${esc(r.understanding.order_id || "-")}</b>, reason <b>${esc(r.understanding.reason)}</b> <span class="muted small">via ${esc(r.understanding.method)}</span></div>` : ""}
    </div>
    ${o ? `<h3>MCP order server</h3><div class="kv"><div>Order</div><div>${esc(o.order_id)} · ${esc((o.items || []).map(i => i.name).join(", "))} · ${rs(o.amount)}</div>
      <div>Dates</div><div>ordered ${esc(o.order_date)}, delivered ${esc(o.delivered_date || "-")} · region ${esc(o.region)}</div>
      ${r.existing_refund?.refunded ? `<div>Already refunded</div><div class="mono">${esc(JSON.stringify(r.existing_refund.refund || r.existing_refund))}</div>` : ""}</div>` : ""}
    ${r.order_error ? `<div class="notice warn">Order lookup: ${esc(r.order_error)}</div>` : ""}
    ${r.delivery ? `<h3>A2A logistics agent</h3><div class="kv"><div>Task</div><div class="mono">${esc(r.delivery.task_id)}</div><div>Status</div><div>${esc(r.delivery.status)}</div><div>Proof of delivery</div><div>${r.delivery.proof ? esc(JSON.stringify(r.delivery.proof)) : "none"}</div></div>` : ""}
    ${r.delivery_error ? `<div class="notice warn">A2A: ${esc(r.delivery_error)}</div>` : ""}
    ${ragBlock("Agentic RAG: refund policy", r.rag)}${ragBlock("Agentic RAG: warranty", r.warranty_rag)}${ragBlock("Agentic RAG: FAQ", r.faq_rag)}
    ${s.retries.length ? `<h3>Bounded retries</h3>${jpre(s.retries)}` : ""}
    ${r.refund_error ? `<div class="notice err">Payment: ${esc(r.refund_error)}</div>` : ""}
    <h3>Audit trail (${r.audit.length} events)</h3>${auditTable(r.audit, false)}
  </div>`;
  $("details").querySelectorAll("button[data-act]").forEach(b => b.addEventListener("click", async () => {
    const out = await decide(ap.approval_id, b.dataset.act, $("inlRev").value, $("inlNote").value, $("inlMsg"));
    if (out) {
      r.approval = out.case;
      if (out.result.refund) r.refund = out.result.refund;
      if (out.result.result === "refund") { r.final_decision = "refund"; r.summary.decision = "refund"; }
      else if (out.case.status === "rejected") { r.final_decision = "reject"; r.summary.decision = "reject"; }
      renderChat(); renderDetails();
    }
  }));
}

/* ---------------- demos ---------------- */
function renderDemos() {
  $("demos").innerHTML = META.demos.map(d => `<div class="demo" id="demo-${d.n}">
    <div class="t">${d.n}. ${esc(d.title)}</div>
    <div class="m">${esc(d.customer_id)} on ${esc(d.date)}${d.approval_mode !== "queue" ? " · " + esc(d.approval_mode) : ""}</div>
    <div class="m mono">"${esc(d.message)}"</div>
    <div class="row"><button class="btn ghost" data-run="${d.n}">Run</button></div>
    <div class="res" id="demo-res-${d.n}" hidden></div></div>`).join("");
}
async function runDemo(n) {
  const d = META.demos.find(x => x.n === n);
  const box = $("demo-res-" + n); box.hidden = false; box.innerHTML = `<span class="muted">running…</span>`;
  const res = await send({customer_id: d.customer_id, message: d.message, date: d.date, approval_mode: d.approval_mode});
  if (!res) { box.innerHTML = `<span class="notice err">failed</span>`; return; }
  const idx = RESULTS.length - 1, s = res.summary;
  box.innerHTML = `${pill(res.final_decision || "info", res.final_decision || "info")} <span class="mono">${esc(s.reason_code || "")}</span>
    ${res.refund ? " · " + rs(res.refund.amount) + " " + esc(res.refund.refund_id) : ""}${res.approval ? " · case " + esc(res.approval.approval_id) + " " + esc(res.approval.status) : ""}
    <div class="small muted">${esc(s.path.join(" → "))}</div><div class="small">${[...new Set(s.citations)].map(esc).join(", ")}</div>
    <button class="btn ghost" style="margin-top:6px" data-open="${idx}">Open</button>`;
}
$("demos").addEventListener("click", async e => {
  const run = e.target.closest("[data-run]"), open = e.target.closest("[data-open]");
  if (run) { run.disabled = true; await runDemo(+run.dataset.run); run.disabled = false; }
  if (open) { selected = +open.dataset.open; renderChat(); renderDetails(); showTab("chat"); }
});
$("runAll").addEventListener("click", async () => {
  $("runAll").disabled = true;
  for (const d of META.demos) { $("demoStatus").textContent = `Running ${d.n} of ${META.demos.length}…`; await runDemo(d.n); }
  $("demoStatus").textContent = "Done."; $("runAll").disabled = false;
});

/* ---------------- approvals ---------------- */
async function refreshBadge() {
  try { const n = (await api("/api/approvals?status=pending")).approvals.length;
        $("pendingBadge").hidden = !n; $("pendingBadge").textContent = n; } catch {}
}
async function decide(id, action, reviewer, note, msgEl) {
  if (!reviewer.trim()) { msgEl.innerHTML = `<div class="notice warn">Enter the reviewer's name: every human decision is recorded in the audit log.</div>`; return null; }
  $("reviewer").value = reviewer;
  try {
    const out = await api(`/api/approvals/${encodeURIComponent(id)}`, {method: "POST", body: {action, reviewer, note}});
    const r = out.result;
    msgEl.innerHTML = `<div class="notice ${r.result === "refund" || r.result === "handover closed" ? "ok" : "warn"}">${esc(id)}: ${esc(r.result)}
      ${r.refund ? " · refund " + esc(r.refund.refund_id) + " " + rs(r.refund.amount) + " (" + esc(r.refund.status) + ")" : ""}${r.new_case ? " · payment failed again, new case " + esc(r.new_case) : ""}</div>`;
    refreshBadge(); return out;
  } catch (err) { msgEl.innerHTML = `<div class="notice err">${esc(err.message)}</div>`; return null; }
}
async function loadApprovals() {
  const rows = (await api("/api/approvals?status=" + $("apFilter").value)).approvals;
  refreshBadge();
  if (!rows.length) { $("apList").innerHTML = `<div class="empty">No ${$("apFilter").value === "pending" ? "pending " : ""}cases.</div>`; return; }
  $("apList").innerHTML = `<table><thead><tr><th>Case</th><th>Status</th><th>Kind</th><th>Customer</th><th>Order</th><th>Amount</th><th>Reason</th><th>Created</th><th></th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="mono nw">${esc(r.approval_id)}</td><td>${pill(r.status)}</td><td>${esc(r.kind)}</td><td>${esc(r.customer_id)}</td><td class="mono">${esc(r.order_id || "-")}</td>
      <td class="nw">${r.amount ? rs(r.amount) : "-"}</td><td>${esc(r.reason_code)}<div class="small muted">${esc(r.summary)}</div>${r.context?.message ? `<div class="small mono">"${esc(r.context.message)}"</div>` : ""}
      ${r.reviewer ? `<div class="small">by ${esc(r.reviewer)}${r.note ? " · " + esc(r.note) : ""} · ${esc(ts(r.decided_at))}</div>` : ""}</td>
      <td class="small nw">${esc(ts(r.created_at))}</td>
      <td>${r.status === "pending" ? `<div class="row" style="flex-wrap:nowrap"><input placeholder="note" data-note="${esc(r.approval_id)}" style="width:120px">
        <button class="btn okb" data-ap="${esc(r.approval_id)}" data-act="approve">${r.kind === "handover" ? "Close" : "Approve"}</button>
        ${r.kind === "handover" ? "" : `<button class="btn badb" data-ap="${esc(r.approval_id)}" data-act="reject">Reject</button>`}</div>` : ""}</td></tr>`).join("")}
  </tbody></table>`;
}
$("apList").addEventListener("click", async e => {
  const b = e.target.closest("button[data-ap]"); if (!b) return;
  b.disabled = true;
  const note = document.querySelector(`input[data-note="${CSS.escape(b.dataset.ap)}"]`)?.value || "";
  const ok = await decide(b.dataset.ap, b.dataset.act, $("reviewer").value, note, $("apMsg"));
  b.disabled = false; if (ok) loadApprovals();
});
$("apRefresh").addEventListener("click", loadApprovals);
$("apFilter").addEventListener("change", loadApprovals);

/* ---------------- evaluation ---------------- */
function evalTable(rows) {
  if (!rows.length) return `<div class="empty">Starting…</div>`;
  return `<table><thead><tr><th>Case</th><th>Cust</th><th>Message</th><th>Expected</th><th>Got</th><th>OK</th><th>Reason code</th><th>Policy</th><th>Refund</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="mono">${esc(r.case_id)}</td><td>${esc(r.customer_id)}</td><td class="small">${esc(r.message)}</td><td>${pill(r.expected)}</td><td>${pill(r.got || "info", r.got || "info")}</td>
      <td>${pill(r.match)}</td><td class="mono small">${esc(r.reason_code)}</td><td class="small">${esc(r.policy_edition)}</td><td>${r.refund_amount_inr ? rs(r.refund_amount_inr) : "-"}</td></tr>`).join("")}</tbody></table>`;
}
async function pollEval() {
  const st = await api("/api/eval/status");
  $("evalBar").style.width = st.total ? (100 * st.done / st.total) + "%" : "3%";
  $("evalTable").innerHTML = evalTable(st.rows);
  if (st.error) { $("evalStatus").innerHTML = `<span class="notice err">${esc(st.error)}</span>`; $("evalRun").disabled = false; return; }
  if (st.running) { $("evalStatus").textContent = `${st.done}/${st.total || 20} cases… then the idempotency check`; setTimeout(pollEval, 700); return; }
  const s = st.summary; $("evalRun").disabled = false;
  if (!s) return;
  $("evalBar").style.width = "100%"; $("evalStatus").textContent = "Finished (LLM: " + s.llm + ")"; $("evalCsv").style.display = "";
  $("evalTiles").innerHTML = `<div class="tiles">
    <div class="tile"><div class="k">Decision accuracy (target ≥ 18/20)</div><div class="v">${esc(s.accuracy)}</div></div>
    <div class="tile"><div class="k">Auto-refunds above ${rs(s.limit_inr)} (target 0)</div><div class="v">${s.over_limit}</div></div>
    <div class="tile"><div class="k">Idempotency (must pass)</div><div class="v">${pill(s.idempotency ? "PASS" : "FAIL", s.idempotency ? "pass" : "fail")}</div></div>
    <div class="tile"><div class="k">Audit chain</div><div class="small">${esc(s.audit)}</div></div>
    <div class="tile"><div class="k">Result</div><div class="v">${pill(s.passed ? "PASS" : "FAIL", s.passed ? "pass" : "fail")}</div></div></div>`;
}
$("evalRun").addEventListener("click", async () => {
  $("evalRun").disabled = true; $("evalTiles").innerHTML = ""; $("evalCsv").style.display = "none";
  try { await api("/api/eval/start", {method: "POST"}); pollEval(); }
  catch (err) { $("evalStatus").textContent = err.message; $("evalRun").disabled = false; }
});
$("idemRun").addEventListener("click", async () => {
  $("idemRun").disabled = true; $("idemStatus").innerHTML = `<span class="muted small">running…</span>`;
  try { const r = await api("/api/idempotency", {method: "POST"});
        $("idemStatus").innerHTML = pill(r.passed ? "PASS" : "FAIL", r.passed ? "pass" : "fail");
        $("idemOut").hidden = false; $("idemOut").textContent = r.lines.join("\n"); }
  catch (err) { $("idemStatus").innerHTML = `<span class="notice err">${esc(err.message)}</span>`; }
  $("idemRun").disabled = false;
});

/* ---------------- audit ---------------- */
function auditTable(rows, withReq = true) {
  if (!rows.length) return `<div class="empty">No events.</div>`;
  return `<table><thead><tr><th>Time (UTC)</th>${withReq ? "<th>Request</th>" : ""}<th>Actor</th><th>Event</th><th>Data</th></tr></thead><tbody>
    ${rows.map(r => { const j = JSON.stringify(r.data);
      return `<tr><td class="small mono nw">${esc(ts(r.ts))}</td>${withReq ? `<td class="small mono">${esc(r.request_id)}</td>` : ""}
      <td class="small">${esc(r.actor)}</td><td class="mono small">${esc(r.event)}</td>
      <td class="small">${j.length > 140 ? `<details><summary class="mono">${esc(j.slice(0, 140))}…</summary>${jpre(r.data)}</details>` : `<span class="mono">${esc(j)}</span>`}</td></tr>`; }).join("")}</tbody></table>`;
}
async function loadAudit() {
  const q = new URLSearchParams({tail: $("auTail").value || 100}); if ($("auReq").value.trim()) q.set("request", $("auReq").value.trim());
  const r = await api("/api/audit?" + q);
  $("auList").innerHTML = `<div class="small muted" style="margin-bottom:6px">${r.entries.length} of ${r.total} events</div>` + auditTable(r.entries.slice().reverse());
}
$("auRefresh").addEventListener("click", loadAudit);
$("auVerify").addEventListener("click", async () => {
  const r = await api("/api/audit/verify");
  $("auMsg").innerHTML = `<div class="notice ${r.ok ? "ok" : "err"}">${r.ok ? "OK" : "TAMPERED"}: ${esc(r.message)}</div>`;
});

/* ---------------- system ---------------- */
async function loadSystem() {
  const s = await api("/api/system");
  $("llmProv").value = s.llm.provider; $("llmOut").textContent = JSON.stringify(s.llm, null, 2);
  $("sysTools").innerHTML = `<div class="small" style="margin-bottom:6px">Protocol versions: ${Object.entries(s.protocol_versions).map(([k, v]) => `<b>${esc(k)}</b> ${esc(v)}`).join(" · ")}</div>
    <table><thead><tr><th>Tool</th><th>Server</th><th>Read-only</th><th>Idempotent</th></tr></thead><tbody>
    ${Object.entries(s.tools).map(([t, m]) => `<tr><td class="mono">${esc(t)}</td><td>${esc(m.server)}</td><td>${m.read_only ? "yes" : "no"}</td><td>${m.idempotent ? "yes" : "no"}</td></tr>`).join("")}</tbody></table>`;
  const order = ["input_guard","understand","answer_question","fetch_order","check_delivery","retrieve_policy","decide","human_review","execute_refund","reply","output_guard"];
  const by = {}; order.forEach(n => by[n] = []); s.graph.forEach(e => (by[e.src] = by[e.src] || []).push(e));
  $("sysGraph").innerHTML = `<table><thead><tr><th>Node</th><th>Next node (condition)</th></tr></thead><tbody>
    ${Object.entries(by).map(([n, es]) => `<tr><td class="mono">${esc(n)}</td><td>${es.map(e => `<span class="step">${esc(e.dst)}</span>${e.label ? ` <span class="small muted">if ${esc(e.label)}</span>` : ""}`).join(" &nbsp; ")}</td></tr>`).join("")}</tbody></table>`;
  $("sysKb").innerHTML = `<div class="kv"><div>Documents / chunks</div><div>${s.knowledge_base.documents} / ${s.knowledge_base.chunks}</div>
    <div>Approved (manifest)</div><div>${s.knowledge_base.approved.map(esc).join(", ")}</div>
    ${Object.entries(s.settings).map(([k, v]) => `<div>${esc(k)}</div><div class="mono">${esc(v)}</div>`).join("")}</div>`;
  $("sysCard").textContent = JSON.stringify(s.agent_card, null, 2);
}
$("llmApply").addEventListener("click", async () => {
  $("llmApply").disabled = true; $("llmOut").textContent = "checking…";
  try { const r = await api("/api/llm", {method: "POST", body: {provider: $("llmProv").value, model: $("llmModel").value}});
        $("llmOut").textContent = JSON.stringify(r.status, null, 2); $("llmLabel").textContent = "LLM: " + r.llm; }
  catch (err) { $("llmOut").textContent = err.message; }
  $("llmApply").disabled = false;
});
$("resetBtn").addEventListener("click", async () => {
  if (!confirm("Delete the payments ledger, approval queue and audit log?")) return;
  try { const r = await api("/api/reset", {method: "POST"});
        $("resetMsg").innerHTML = r.reset ? `<span class="notice ok">Runtime state removed.</span>` : `<span class="notice err">${esc(r.problems.join("; "))}</span>`;
        refreshBadge(); }
  catch (err) { $("resetMsg").innerHTML = `<span class="notice err">${esc(err.message)}</span>`; }
});

init().catch(err => document.querySelector("main").insertAdjacentHTML("afterbegin", `<div class="notice err">Could not start: ${esc(err.message)}</div>`));
</script>
</body>
</html>
"""
