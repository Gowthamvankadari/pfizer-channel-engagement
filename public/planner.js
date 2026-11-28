// Supply planning screen. Plain JavaScript. Decisions are kept in this tab only.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = (n) => "Rs " + Number(n).toLocaleString("en-IN");
const crore = (n) => "Rs " + (n / 1e7).toFixed(2) + " cr";
let data = null;
const chosen = {};

async function run() {
  $("run").disabled = true;
  $("result").innerHTML = '<div class="state">Reading the stock snapshot...</div>';
  try {
    const res = await fetch("/api/planner");
    data = await res.json();
    if (!res.ok) throw new Error(data.error || `Server returned ${res.status}`);
    render();
  } catch (err) {
    $("result").innerHTML = `<div class="state err">Something went wrong: ${esc(err.message)}. Check /api/health.</div>`;
  } finally { $("run").disabled = false; }
}

function render() {
  const fill = Object.fromEntries(data.unfilled.map((u) => [u.cnf_code, u]));
  let h = `<div class="card"><h2>Stock cover by C&amp;F (latest snapshot)</h2><table>
    <tr><th>C&amp;F</th><th>As of</th><th class="num">Stock at PTS</th><th class="num">Months of cover</th><th class="num">SKUs at zero</th><th class="num">Fill, last 12 months (qty)</th><th class="num">Unfilled orders</th></tr>` +
    data.cnfs.map((c) => `<tr><td>${esc(c.city)} (${esc(c.cnf_code)})</td><td>${esc(c.as_of)}</td><td class="num">${crore(c.stock_value_inr)}</td>
      <td class="num">${c.cover_months ?? "n/a"}</td><td class="num">${c.skus_at_zero} of ${c.skus_total}</td>
      <td class="num">${fill[c.cnf_code] ? fill[c.cnf_code].fill_pct_qty + "%" : "n/a"}</td><td class="num">${fill[c.cnf_code] ? crore(fill[c.cnf_code].unfilled_value_inr) : "n/a"}</td></tr>`).join("") +
    `</table><p class="small">Cover = packs on hand divided by packs sent out per month (orders based). Target in the C&amp;F agreement: 2 months.</p></div>`;
  h += `<div class="card"><h2>Proposed moves (${data.moves.length})</h2>`;
  if (!data.moves.length) h += '<div class="state">No moves proposed.</div>';
  h += data.moves.map((m, i) => `<div class="line"><strong>${esc(m.sku_code)} ${esc(m.product)}</strong>: ${m.qty_packs.toLocaleString("en-IN")} packs from ${esc(m.from_cnf)} (cover ${m.from_cover}) to ${esc(m.to_cnf)} (cover ${m.to_cover}) · ${inr(m.value_at_pts_inr)} at PTS
    <p>${esc(m.explanation)}</p>
    <details><summary>Evidence and rules</summary><pre>${esc(
      "Batches (first expiry first out):\n" + m.batches.map((b) => `  ${b.batch_no}  ${b.qty} packs  expiry ${b.expiry}`).join("\n") +
      `\nSkipped for short shelf life: ${m.skipped_short_shelf_life_packs} packs\nRoute: ${m.route}\n` + m.rules.join("\n"))}</pre></details>
    <p class="row"><button data-i="${i}" data-a="Approve">Approve</button><button data-i="${i}" data-a="Reject">Reject</button> <span class="small" id="c${i}">${esc(chosen[i] || "")}</span></p></div>`).join("");
  h += "</div>";
  h += `<div class="card"><h2>Scheme SKUs running short (${data.scheme_gaps.length})</h2>` + (data.scheme_gaps.length ? `<table><tr><th>C&amp;F</th><th>SKU</th><th class="num">On hand</th><th class="num">Cover</th></tr>` +
    data.scheme_gaps.slice(0, 15).map((g) => `<tr><td>${esc(g.cnf_code)}</td><td>${esc(g.sku_code)} ${esc(g.product)}</td><td class="num">${g.qty}</td><td class="num">${g.cover ?? "n/a"}</td></tr>`).join("") + "</table>" : '<p class="hint">None.</p>') + "</div>";
  h += `<div class="card"><details><summary>What the system did</summary><ol class="trace">${data.trace.map((t) => `<li>${esc(t)}</li>`).join("")}</ol></details></div>`;
  $("result").innerHTML = h;
  document.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
    chosen[b.dataset.i] = (b.dataset.a === "Approve" ? "Approved" : "Rejected") + " (this tab only)";
    $("c" + b.dataset.i).textContent = chosen[b.dataset.i];
  }));
}
$("run").addEventListener("click", run);
