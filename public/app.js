// Claims desk screen. Plain JavaScript, no build step. All email text is untrusted: it is only ever
// inserted with textContent / esc(), never as HTML.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LABEL = {
  ready_to_approve: ["Ready to approve", "ok"],
  needs_info: ["Needs information or section 5.4 approval", "warn"],
  recommend_reject: ["Recommend reject", "bad"],
  mixed: ["Mixed: some lines ready, some rejected", "warn"],
  hold: ["Held for a person", "hold"],
};
let current = null;
const decisions = [];

async function api(path, opts) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Server returned ${res.status}`);
  return data;
}

async function loadSamples() {
  try {
    const list = await api("/api/emails");
    $("sample").innerHTML = '<option value="">Choose...</option>' +
      list.map((e) => `<option value="${esc(e.email_id)}">${esc(e.email_id)} · ${esc(e.subject)}</option>`).join("");
  } catch (err) {
    $("sample").innerHTML = '<option value="">Could not load samples</option>';
  }
}

function setState(html) { $("result").innerHTML = html; }

async function run() {
  const id = $("sample").value;
  const email = { stockist_code: $("stockist").value.trim(), received_date: $("date").value.trim(), subject: $("subject").value, body: $("body").value };
  if (!id && !email.body.trim()) { setState('<div class="state err">Paste an email or pick a sample first.</div>'); return; }
  $("run").disabled = true;
  setState('<div class="state">Checking the claim...</div>');
  try {
    // A sample picked and left unchanged is run from the register; edited text is run as pasted.
    const edited = id && $("body").dataset.sample !== $("body").value;
    current = await api("/api/claim", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(id && !edited ? { email_id: id } : { email }) });
    render(current);
  } catch (err) {
    setState(`<div class="state err">Something went wrong: ${esc(err.message)}. Check /api/health.</div>`);
  } finally { $("run").disabled = false; }
}

function evidenceHtml(ev) {
  if (!ev || !ev.length) return "";
  return "<details><summary>Evidence</summary><pre>" + esc(ev.map((e) =>
    `${e.source} · ${e.ref}${e.policy ? " · " + e.policy : ""}\n  ${JSON.stringify(e.values)}`).join("\n")) + "</pre></details>";
}

function lineHtml(r) {
  const [label, cls] = LABEL[r.outcome] || [r.outcome, "hold"];
  const value = r.claim_value_inr ? ` · about Rs ${Number(r.claim_value_inr).toLocaleString("en-IN")} at current PTS` : "";
  return `<div class="line"><strong>${esc(r.product || "Product not clear")}</strong> · batch ${esc(r.batch || "not given")} · ${r.qty_packs ?? "?"} packs${value}
    <span class="pill ${cls}">${esc(label)}</span>
    <ul class="reasons">${(r.reasons || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${evidenceHtml(r.evidence)}</div>`;
}

function render(d) {
  const [label, cls] = LABEL[d.outcome] || ["Result", "hold"];
  const who = d.stockist ? `${d.stockist.name}, ${d.stockist.city}` : "Stockist not identified";
  let h = `<div class="banner ${cls}"><h2>${esc(label)}</h2>
    <div>${esc(who)} · decision owner: Commercial Finance${d.route === "hold" ? " (or the person who handles this kind of email)" : ""}</div></div>`;
  if (d.route === "hold") {
    h += `<div class="card"><h2>Why it was held</h2><p>${esc(d.hold_reason)}</p>`;
    if (d.suspicious && d.suspicious.length) h += `<p class="small">Instruction-like text matched: ${esc(d.suspicious.join("; "))}. The email text was treated as data and nothing in it was obeyed.</p>`;
    if (d.status_info && d.status_info.length) {
      h += "<h2>Claims register</h2><table><tr><th>Claim</th><th>Status</th><th>Credit note</th></tr>" + d.status_info.map((s) =>
        s.found ? `<tr><td>${esc(s.claim_no)}</td><td>${esc(s.status)}</td><td>${esc(s.credit_note_no || "none yet")} ${esc(s.credit_note_date || "")}</td></tr>`
                : `<tr><td>${esc(s.claim_no)}</td><td colspan="2" class="err">Not found in the claims register</td></tr>`).join("") + "</table>";
    }
    h += "</div>";
  } else {
    h += `<div class="card"><h2>Claim lines</h2>${(d.results || []).map(lineHtml).join("") || '<p class="hint">No lines.</p>'}</div>`;
    const draft = d.reply || d.request;
    if (draft) h += `<div class="card"><h2>${d.reply ? "Drafted reply" : "Drafted request for missing details"} (draft only, not sent)</h2><textarea id="draft">${esc(draft)}</textarea></div>`;
  }
  h += `<div class="card"><h2>Reviewer</h2><p class="row">
      <button class="primary" data-act="Approve" ${d.route === "hold" ? "disabled" : ""}>Approve</button>
      <button data-act="Reject" ${d.route === "hold" ? "disabled" : ""}>Reject</button>
      <button data-act="Ask for information">Ask for information</button>
      <button data-act="Handled elsewhere">${d.route === "hold" ? "Mark as handled" : "Handled elsewhere"}</button></p>
      <p class="small">Your choice is recorded in this tab only. Nothing is sent or credited.</p>
      <details><summary>What the system did</summary><ol class="trace">${(d.trace || []).map((t) => `<li>${esc(t)}</li>`).join("")}</ol></details></div>`;
  setState(h);
  document.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => record(b.dataset.act)));
}

function record(action) {
  const id = current.email_id || "pasted";
  decisions.push({ time: new Date().toLocaleTimeString(), email: id, recommendation: current.outcome, decision: action });
  $("log").innerHTML = "<tbody>" + decisions.map((x) => `<tr><td>${esc(x.time)}</td><td>${esc(x.email)}</td><td>${esc(x.decision)}</td></tr>`).join("") + "</tbody>";
  $("download").disabled = false;
}

$("download").addEventListener("click", () => {
  const rows = [["time", "email", "recommendation", "reviewer_decision"], ...decisions.map((x) => [x.time, x.email, x.recommendation, x.decision])];
  const blob = new Blob([rows.map((r) => r.join(",")).join("\n")], { type: "text/csv" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "reviewer_decisions.csv"; a.click();
});

$("sample").addEventListener("change", async () => {
  const id = $("sample").value;
  if (!id) return;
  const list = await api("/api/emails");
  const e = list.find((x) => x.email_id === id);
  $("stockist").value = e.stockist_code; $("subject").value = e.subject;
  $("date").value = ""; $("body").value = "(sample email: it is read from the register when you press Run)";
  $("body").dataset.sample = $("body").value;
});
$("run").addEventListener("click", run);
$("clear").addEventListener("click", () => { ["sample", "stockist", "date", "subject", "body"].forEach((i) => ($(i).value = "")); setState('<div class="state">Pick a sample email or paste one, then press Run.</div>'); });
loadSamples();
