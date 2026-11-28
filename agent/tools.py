"""Lookups over data/. Exact facts come from here, never from the model.

Plain functions first (easy to test), then thin @tool wrappers for the model's tool loop.
"""
import pandas as pd
from langchain_core.tools import tool

from agent import data


def _iso(ts):
    return None if pd.isna(ts) else ts.strftime("%d-%m-%Y")


def batch_record(batch_no: str) -> dict:
    """One batch from the batch master, joined to the SKU master."""
    key = (batch_no or "").strip().upper()
    b = data.batches()
    row = b[b["batch_no"] == key]
    if row.empty:
        return {"found": False, "batch_no": batch_no, "reason": "No such batch in the batch master"}
    r = row.iloc[0]
    s = data.skus()
    srow = s[s["sku_code"] == r["sku_code"]]
    out = {"found": True, "batch_no": r["batch_no"], "sku_code": r["sku_code"], "mfg_date": _iso(r["mfg"]),
           "expiry_date": _iso(r["expiry"]), "expiry": r["expiry"], "batch_qty_packs": r["batch_qty_packs"]}
    if not srow.empty:
        out.update(product=srow.iloc[0]["product_description"], pts_inr=float(srow.iloc[0]["pts_inr"]),
                   shelf_life_months=float(srow.iloc[0]["shelf_life_months"]))
    return out


def stockist_record(code: str) -> dict:
    key = (code or "").strip().upper()
    st = data.stockists()
    row = st[st["stockist_code"] == key]
    if row.empty:
        return {"found": False, "stockist_code": code}
    r = row.iloc[0]
    return {"found": True, "stockist_code": key, "name": r["stockist_name"], "cnf_code": r["cnf_code"], "city": r["city"]}


def supplied_to_stockist(stockist: str, batch: str) -> dict:
    """Packs of a batch that Pfizer invoiced to a stockist, free packs included (s5.5)."""
    s = data.sales()
    rows = s[(s["stockist_code"] == stockist.upper()) & (s["batch_no"] == batch.upper())]
    packs = float((rows["invoiced_qty"].fillna(0) + rows["free_qty"].fillna(0)).sum())
    return {"packs": packs, "invoices": sorted(rows["invoice_no"].unique().tolist()), "rows": len(rows)}


def invoice_rows():
    return data.sales()


def earlier_claims(stockist: str, batch: str) -> list:
    """Claims already in the register for this stockist and batch (s5.6)."""
    c = data.claims()
    rows = c[(c["stockist_code"] == stockist.upper()) & (c["batch_no"] == batch.upper())]
    return [{"claim_no": r["claim_no"], "date": _iso(r["date"]), "qty": float(r["qty"]), "status": r["status"],
             "invoice_ref": r["original_invoice_ref"] or None} for _, r in rows.iterrows()]


def claim_status(claim_no: str) -> dict:
    c = data.claims()
    rows = c[c["claim_no"].str.upper() == claim_no.strip().upper()]
    if rows.empty:
        return {"found": False, "claim_no": claim_no, "reason": "No such claim number in the claims register"}
    r = rows.iloc[0]
    return {"found": True, "claim_no": r["claim_no"], "stockist_code": r["stockist_code"], "claim_date": _iso(r["date"]),
            "batch_no": r["batch_no"], "qty": float(r["qty"]), "status": r["status"],
            "credit_note_no": r["credit_note_no"] if isinstance(r["credit_note_no"], str) else None,
            "credit_note_date": r["credit_note_date"] if isinstance(r["credit_note_date"], str) else None}


@tool
def lookup_batch(batch_no: str) -> dict:
    """Look up one batch in the batch master. Returns the SKU, product, manufacturing date,
    expiry date and price to stockist, or found=False if the batch does not exist.
    Use it whenever a question mentions a batch number."""
    r = batch_record(batch_no)
    r.pop("expiry", None)
    return r


@tool
def lookup_claim(claim_no: str) -> dict:
    """Look up one claim by number (CLM-yymm-nnnnn) in the claims register. Returns its status
    and credit note details, or found=False."""
    return claim_status(claim_no)


TOOLS = [lookup_batch, lookup_claim]
