"""The claims desk graph (LangGraph).

clean_email -> read_claim (model) -> match_sku -> triage -> four checks in parallel
-> decide -> draft_reply (model) -> human_review.  The model reads and writes;
plain code decides; nothing is sent or credited without a person.
"""
import operator
import re
from typing import Annotated, Optional, TypedDict

import pandas as pd
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

import config as C
from agent import data, extract, rules, tools
from agent.llm import get_llm, has_key
from agent.match import match_sku
from agent.prompts import REPLY_SYSTEM

REFS = C.POLICY_REFS


def _merge(a, b):
    return {**(a or {}), **(b or {})}


class State(TypedDict, total=False):
    email: dict
    text: str
    suspicious: list
    read: dict
    lines: list
    route: str
    checks: Annotated[dict, _merge]
    results: list
    outcome: str
    reply: str
    request: str
    hold_reason: str
    status_info: list
    trace: Annotated[list, operator.add]


def _llm():
    return get_llm() if has_key() else None


# --- nodes ---------------------------------------------------------------------
def clean_email(state: State) -> dict:
    e = state["email"]
    text = extract.clean_text(e.get("body", ""))
    hits = extract.find_injection(text + "\n" + (e.get("subject") or ""))
    return {"text": text, "suspicious": hits,
            "trace": [f"clean_email: text tidied, marked untrusted{', instruction-like text found' if hits else ''}"]}


def read_claim(state: State) -> dict:
    e = state["email"]
    llm = _llm()
    if llm is not None:
        try:
            read = extract.read_with_model(llm, e.get("subject", ""), state["text"])
            how = "model"
        except Exception:  # a bad model reply must not stop the desk: fall back to the plain reader
            read, how = extract.read_with_rules(e.get("subject", ""), state["text"]), "rules (model failed)"
    else:
        read, how = extract.read_with_rules(e.get("subject", ""), state["text"]), "rules (no model key)"
    read = extract.grounded(read, state["text"])
    return {"read": read.model_dump(), "trace": [f"read_claim: {how}: kind={read.kind}, {len(read.lines)} line(s)"]}


def match_sku_node(state: State) -> dict:
    lines = []
    for i, ln in enumerate(state["read"]["lines"]):
        m = match_sku(ln["product"])
        batch = tools.batch_record(ln["batch"]) if ln["batch"] else {"found": False}
        qty_stated = ln["qty"]
        qty = qty_stated * ln["pack_multiplier"] if qty_stated is not None else None
        missing = []
        if m["status"] != "match":
            missing.append("product name (" + m["reason"] + ")")
        if not ln["batch"]:
            missing.append("batch number")
        if qty is None:
            missing.append("quantity")
        conflict = bool(m["status"] == "match" and batch.get("found") and batch["sku_code"] != m["sku_code"])
        lines.append({**ln, "idx": i, "qty_packs": qty, "invoice_norm": data.norm_invoice(ln["invoice"]),
                      "name_sku": m["sku_code"], "name_match": m["status"], "name_candidates": m["candidates"],
                      "batch_sku": batch.get("sku_code") if batch.get("found") else None,
                      "sku_conflict": conflict, "missing": missing, "complete": not missing})
    return {"lines": lines, "trace": [f"match_sku: {sum(1 for l in lines if l['name_match']=='match')} of {len(lines)} product name(s) matched a SKU"]}


def _status_info(state: State) -> list:
    return [tools.claim_status(ref) for ref in state["read"].get("claim_refs", [])]


def triage(state: State) -> dict:
    e = state["email"]
    stockist = (e.get("stockist_code") or "").strip().upper()
    read = state["read"]
    if state.get("suspicious"):
        return {"route": "hold", "hold_reason": "The email contains instructions aimed at an AI reader. It was not processed and no reply was drafted.",
                "trace": ["triage: hold (instruction-like text)"]}
    if read["kind"] == "status_query":
        info = _status_info(state)
        return {"route": "hold", "status_info": info, "hold_reason": "A status question, not a new claim. The register lookup is shown for the person who replies.",
                "trace": ["triage: hold (status question)"]}
    if read["kind"] != "claim" or not state.get("lines"):
        return {"route": "hold", "hold_reason": "Not a claim, or no claim details in the email.", "trace": ["triage: hold (not a claim)"]}
    if not tools.stockist_record(stockist)["found"]:
        return {"route": "hold", "hold_reason": "The sender could not be matched to a stockist (no valid stockist code for this mailbox).",
                "trace": ["triage: hold (stockist not identified)"]}
    if not any(l["complete"] for l in state["lines"]):
        return {"route": "incomplete", "trace": ["triage: incomplete (nothing to check yet)"]}
    return {"route": "claim", "trace": ["triage: claim, running the four checks"]}


def route_after_triage(state: State):
    if state["route"] == "claim":
        return ["check_batch_supply", "check_window", "check_repeat", "check_invoice"]
    return "draft_request" if state["route"] == "incomplete" else "hold_for_person"


def _complete_lines(state):
    return [l for l in state["lines"] if l["complete"]]


def _stockist(state):
    return state["email"]["stockist_code"].strip().upper()


def check_batch_supply(state: State) -> dict:
    out = {}
    stockist = _stockist(state)
    for l in _complete_lines(state):
        rec = tools.batch_record(l["batch"])
        ev, level, reason = [], "ok", "Batch was supplied to this stockist and the quantity is within what was invoiced"
        if not rec["found"]:
            level, reason = "needs_info", f"Batch {l['batch']} is not in the batch master: ask the stockist to confirm it"
        elif l["sku_conflict"]:
            level, reason = "needs_info", f"Product name points to {l['name_sku']} but batch {l['batch']} belongs to {rec['sku_code']}: reviewer to confirm"
            ev.append({"source": "batch_master.csv", "ref": l["batch"], "values": {"sku_code": rec["sku_code"], "expiry": rec["expiry_date"]}})
        else:
            sup = tools.supplied_to_stockist(stockist, l["batch"])
            ev.append({"source": "batch_master.csv", "ref": l["batch"], "values": {"sku_code": rec["sku_code"], "expiry": rec["expiry_date"]}})
            ev.append({"source": "primary_sales.csv", "ref": f"{sup['rows']} invoice row(s) for {stockist} and {l['batch']}",
                       "values": {"packs_invoiced_incl_free": sup["packs"], "invoices": sup["invoices"][:5]}, "policy": REFS["quantity"]})
            stated = rules.parse_stated_expiry(l["expiry_text"])
            if sup["packs"] == 0:
                level, reason = "reject", f"Batch {l['batch']} was never invoiced to {stockist}"
            else:
                q = rules.quantity_limit(l["qty_packs"], sup["packs"])
                if not q["ok"]:
                    level, reason = "reject", f"Claim of {l['qty_packs']:.0f} packs is above the {sup['packs']:.0f} packs invoiced to this stockist ({REFS['quantity']})"
            if level == "ok" and stated is not None and not rules.same_month(stated, rec["expiry"]):
                level = "needs_info"
                reason = f"Expiry written as {l['expiry_text']} but the batch master says {rec['expiry_date']}: ask the stockist to confirm the batch"
        out[l["idx"]] = {"check": "batch_supply", "level": level, "reason": reason, "evidence": ev}
    return {"checks": {"batch_supply": out}}


def check_window(state: State) -> dict:
    out = {}
    claim_date = data.parse_date(state["email"]["received_date"])
    for l in _complete_lines(state):
        rec = tools.batch_record(l["batch"])
        if not rec["found"]:
            out[l["idx"]] = {"check": "window", "level": "needs_info", "reason": "Cannot check the window until the batch is confirmed", "evidence": []}
            continue
        w = rules.claim_window(claim_date, rec["expiry"])
        out[l["idx"]] = {"check": "window", "level": "ok" if w["ok"] else "reject",
                         "reason": f"{w['reason']} ({REFS['window']})", "claim_type": w["claim_type"],
                         "evidence": [{"source": "batch_master.csv", "ref": l["batch"], "values": {"expiry": rec["expiry_date"], "claim_date": state["email"]["received_date"], "days_to_expiry": w["days_to_expiry"]}, "policy": REFS["window"]}]}
    return {"checks": {"window": out}}


def check_repeat(state: State) -> dict:
    out = {}
    stockist = _stockist(state)
    seen = set()
    for l in _complete_lines(state):
        key = l["batch"].upper()
        if key in seen:
            out[l["idx"]] = {"check": "repeat", "level": "reject", "reason": f"Batch {l['batch']} is listed twice in this email: duplicate line", "evidence": []}
            continue
        seen.add(key)
        earlier = tools.earlier_claims(stockist, l["batch"])
        live = [c for c in earlier if c["status"] != "Rejected"]
        sup = tools.supplied_to_stockist(stockist, l["batch"])["packs"]
        ev = [{"source": "expiry_claims.csv", "ref": c["claim_no"], "values": c, "policy": REFS["repeat"]} for c in earlier[:5]]
        if not live:
            out[l["idx"]] = {"check": "repeat", "level": "ok", "reason": "No earlier claim on this stockist and batch", "evidence": ev}
            continue
        total = sum(c["qty"] for c in live) + (l["qty_packs"] or 0)
        nos = ", ".join(c["claim_no"] + " (" + c["status"] + ")" for c in live[:3])
        if sup and total > sup:
            level, reason = "reject", f"Earlier claim(s) {nos} plus this claim come to {total:.0f} packs, above the {sup:.0f} invoiced"
        else:
            level, reason = "needs_info", f"Earlier claim(s) on this batch: {nos}. Reviewer to confirm this is not a duplicate"
        out[l["idx"]] = {"check": "repeat", "level": level, "reason": f"{reason} ({REFS['repeat']})", "evidence": ev}
    return {"checks": {"repeat": out}}


def check_invoice(state: State) -> dict:
    out = {}
    stockist = _stockist(state)
    sales = tools.invoice_rows()
    for l in _complete_lines(state):
        r = rules.invoice_check(l["invoice_norm"], sales, stockist, l["batch"].upper())
        level = "ok" if r["ok"] else "needs_info"
        reason = r["reason"]
        ev = []
        if r["state"] == "none":
            sup = tools.supplied_to_stockist(stockist, l["batch"])
            reason = ("No invoice number given. Under s5.4 the C&F may check the stockist's purchase ledger, but only with written Area Manager approval; "
                      "a phone approval does not count")
            ev.append({"source": "primary_sales.csv", "ref": "candidate invoices from our own records (suggestion only, not stated by the stockist)",
                       "values": {"candidate_invoices": sup["invoices"][:5]}, "policy": REFS["no_invoice"]})
        else:
            ev.append({"source": "primary_sales.csv", "ref": l["invoice_norm"], "values": {"state": r["state"]}, "policy": REFS["invoice"]})
        out[l["idx"]] = {"check": "invoice", "level": level, "reason": reason, "state": r["state"], "evidence": ev}
    return {"checks": {"invoice": out}}


def decide(state: State) -> dict:
    results = []
    checks = state["checks"]
    for l in state["lines"]:
        item = {"idx": l["idx"], "product": l["product"], "batch": l["batch"], "qty_packs": l["qty_packs"],
                "sku_code": l["name_sku"], "invoice": l["invoice_norm"] or None}
        if not l["complete"]:
            item.update(outcome="needs_info", reasons=["Missing from the email: " + "; ".join(l["missing"])], findings=[], evidence=[])
        else:
            findings = [checks[k][l["idx"]] for k in ("batch_supply", "window", "repeat", "invoice") if l["idx"] in checks.get(k, {})]
            d = rules.decide(findings)
            item.update(outcome=d["outcome"], reasons=d["reasons"], findings=findings,
                        evidence=[e for f in findings for e in f["evidence"]])
            if d["outcome"] == "ready_to_approve":
                rec = tools.batch_record(l["batch"])
                item["claim_value_inr"] = round(l["qty_packs"] * rec.get("pts_inr", 0), 2)
                item["claim_type"] = checks["window"][l["idx"]].get("claim_type")
        results.append(item)
    outcome = rules.overall([r["outcome"] for r in results])
    return {"results": results, "outcome": outcome, "trace": [f"decide: {outcome} (set by code, not by the model)"]}


# --- drafting ------------------------------------------------------------------
def _facts(state, results) -> str:
    stockist = tools.stockist_record(_stockist(state))
    lines = []
    for r in results:
        lines.append(f"- {r['product']}, batch {r['batch'] or 'not given'}, {r['qty_packs'] and int(r['qty_packs'])} packs: "
                     f"{r['outcome'].replace('_', ' ')}. " + " ".join(x.rstrip('.') + '.' for x in r["reasons"]))
    return f"Stockist: {stockist.get('name', 'unknown')}\nClaim lines:\n" + "\n".join(lines)


def _numbers_ok(text: str, facts: str) -> bool:
    """Every number in a model draft must already be in the facts it was given."""
    allowed = set(re.findall(r"\d+", facts))
    return all(n in allowed for n in re.findall(r"\d+", text))


def _template_reply(state, results) -> str:
    st = tools.stockist_record(_stockist(state)).get("name", "Sir/Madam")
    body = [f"Dear {st},", "", "Thank you for your claim. We have checked it against policy CO-POL-014. Our findings:"]
    for r in results:
        body.append(f"- {r['product']} (batch {r['batch']}): " + "; ".join(x.rstrip('.') for x in r["reasons"]) + ".")
    body += ["", "Commercial Finance will confirm the final decision. No credit note has been raised yet.", "", "Regards,", "Commercial Finance, Pfizer Limited"]
    return "\n".join(body)


def _draft(state, results, instruction: str) -> str:
    facts = _facts(state, results)
    llm = _llm()
    if llm is not None:
        try:
            text = llm.invoke([SystemMessage(REPLY_SYSTEM), HumanMessage(f"{instruction}\n\nFindings:\n{facts}")]).content
            if text and _numbers_ok(text, facts):
                return text
        except Exception:
            pass
    return _template_reply(state, results) if instruction.startswith("Reply") else _template_request(state, results)


def _template_request(state, results) -> str:
    st = tools.stockist_record(_stockist(state)).get("name", "Sir/Madam")
    body = [f"Dear {st},", "", "Thank you for your email. To process your claim we need the following:"]
    for r in results:
        body.append(f"- {r['product'] or 'Product not clear'}: " + "; ".join(x.rstrip('.') for x in r["reasons"]) + ".")
    body += ["", "A valid claim lists SKU, batch number, expiry date and quantity for each line, and quotes the original Pfizer invoice number (CO-POL-014 s5.3).",
             "", "Regards,", "Commercial Finance, Pfizer Limited"]
    return "\n".join(body)


def draft_reply(state: State) -> dict:
    return {"reply": _draft(state, state["results"], "Reply to the stockist with these findings."),
            "trace": ["draft_reply: reply drafted from the findings (draft only)"]}


def draft_request(state: State) -> dict:
    results = []
    for l in state["lines"]:
        results.append({"product": l["product"], "batch": l["batch"], "qty_packs": l["qty_packs"], "outcome": "needs_info",
                        "reasons": ["Missing from the email: " + "; ".join(l["missing"])] if l["missing"] else ["Complete"],
                        "findings": [], "evidence": []})
    return {"results": results, "outcome": "needs_info",
            "request": _draft(state, results, "Request the missing items from the stockist."),
            "trace": ["draft_request: request for missing details drafted (draft only)"]}


def hold_for_person(state: State) -> dict:
    return {"outcome": "hold", "trace": ["hold_for_person: no reply drafted"]}


def human_review(state: State) -> dict:
    return {"trace": ["human_review: waiting for Commercial Finance (Approve, Reject or Ask for information)"]}


# --- wiring --------------------------------------------------------------------
def build():
    b = StateGraph(State)
    for name, fn in [("clean_email", clean_email), ("read_claim", read_claim), ("match_sku", match_sku_node), ("triage", triage),
                     ("check_batch_supply", check_batch_supply), ("check_window", check_window),
                     ("check_repeat", check_repeat), ("check_invoice", check_invoice), ("decide", decide),
                     ("draft_reply", draft_reply), ("draft_request", draft_request),
                     ("hold_for_person", hold_for_person), ("human_review", human_review)]:
        b.add_node(name, fn)
    b.add_edge(START, "clean_email")
    b.add_edge("clean_email", "read_claim")
    b.add_edge("read_claim", "match_sku")
    b.add_edge("match_sku", "triage")
    b.add_conditional_edges("triage", route_after_triage,
                            ["check_batch_supply", "check_window", "check_repeat", "check_invoice", "draft_request", "hold_for_person"])
    for c in ("check_batch_supply", "check_window", "check_repeat", "check_invoice"):
        b.add_edge(c, "decide")
    b.add_edge("decide", "draft_reply")
    b.add_edge("draft_reply", "human_review")
    b.add_edge("draft_request", "human_review")
    b.add_edge("human_review", END)
    b.add_edge("hold_for_person", END)
    return b.compile()


graph = build()


def _email_from_register(email_id: str) -> Optional[dict]:
    df = data.emails()
    row = df[df["email_id"].str.upper() == email_id.strip().upper()]
    if row.empty:
        return None
    r = row.iloc[0]
    return {"email_id": r["email_id"], "received_date": r["received_date"], "from_name": r["from_name"],
            "stockist_code": r["stockist_code_by_mailbox_rule"] if isinstance(r["stockist_code_by_mailbox_rule"], str) else "",
            "subject": r["subject"], "body": r["body"]}


def run_claim(email: dict) -> dict:
    """Run one email through the graph and return what the screen needs."""
    final = graph.invoke({"email": email, "trace": []})
    stockist = tools.stockist_record(email.get("stockist_code", ""))
    return {"email_id": email.get("email_id"), "route": final.get("route"), "outcome": final.get("outcome"),
            "stockist": stockist if stockist["found"] else None, "results": final.get("results", []),
            "reply": final.get("reply"), "request": final.get("request"), "hold_reason": final.get("hold_reason"),
            "status_info": final.get("status_info"), "suspicious": final.get("suspicious", []),
            "trace": final.get("trace", []), "awaiting": "human_review" if final.get("route") in ("claim", "incomplete") else "person"}
