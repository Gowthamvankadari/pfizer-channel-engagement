"""Business rules as plain Python. No model, no CSV reads: easy to test, one test per rule.

Every number comes from config.py, which names the policy page it came from.
"""
import calendar
import re

import pandas as pd

import config as C


def claim_window(claim_date, expiry) -> dict:
    """CO-POL-014 s5.2. Near expiry: from 90 days before expiry to expiry.
    Expired: from expiry to 90 days after. Anything outside is rejected."""
    days_to_expiry = (expiry - claim_date).days
    if days_to_expiry > C.NEAR_EXPIRY_DAYS:
        return {"ok": False, "claim_type": None, "days_to_expiry": days_to_expiry,
                "reason": f"Too early: {days_to_expiry} days to expiry, window opens at {C.NEAR_EXPIRY_DAYS} days"}
    if days_to_expiry >= 0:
        return {"ok": True, "claim_type": "Near expiry", "days_to_expiry": days_to_expiry, "reason": "Inside the near expiry window"}
    if days_to_expiry >= -C.EXPIRED_GRACE_DAYS:
        return {"ok": True, "claim_type": "Expired", "days_to_expiry": days_to_expiry, "reason": "Inside the expired window"}
    return {"ok": False, "claim_type": None, "days_to_expiry": days_to_expiry,
            "reason": f"Too late: {-days_to_expiry} days past expiry, nothing is accepted after {C.EXPIRED_GRACE_DAYS} days"}


def quantity_limit(claimed: float, supplied: float, already_claimed: float = 0.0) -> dict:
    """CO-POL-014 s5.5. Claimed packs for a batch must not exceed packs invoiced to that
    stockist, free packs included. Earlier non-rejected claims on the same batch count too."""
    room = supplied - already_claimed
    ok = claimed <= room
    return {"ok": ok, "supplied": supplied, "already_claimed": already_claimed, "room": room,
            "reason": "Within the invoiced quantity" if ok
            else f"Claim of {claimed:.0f} is above the {room:.0f} packs still open (invoiced {supplied:.0f}, earlier claims {already_claimed:.0f})"}


def invoice_check(stated: str, invoice_rows: pd.DataFrame, stockist: str, batch: str) -> dict:
    """CO-POL-014 s5.3 (2). The stated invoice must exist and be for this stockist and batch.
    No invoice stated sends the claim to the s5.4 route."""
    if not stated:
        return {"state": "none", "ok": False, "reason": "No invoice number given: needs the s5.4 route"}
    rows = invoice_rows[invoice_rows["invoice_no"] == stated]
    if rows.empty:
        return {"state": "not_found", "ok": False, "reason": f"Invoice {stated} is not in the sales records"}
    hit = rows[(rows["stockist_code"] == stockist) & (rows["batch_no"] == batch)]
    if hit.empty:
        return {"state": "mismatch", "ok": False,
                "reason": f"Invoice {stated} exists but not for this stockist and batch"}
    return {"state": "ok", "ok": True, "reason": f"Invoice {stated} matches this stockist and batch"}


def month_end(year: int, month: int) -> pd.Timestamp:
    return pd.Timestamp(year, month, calendar.monthrange(year, month)[1])


MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}


def parse_stated_expiry(text: str):
    """Read an expiry as a stockist writes it: Oct-26, 09/2026, Sep 2026, 31-10-2026.
    A month and year only means the last day of that month. Returns a Timestamp or None."""
    if not text:
        return None
    t = text.strip().lower().replace(",", " ")
    m = re.fullmatch(r"(\d{1,2})[-/ ](\d{1,2})[-/ ](\d{4})", t)
    if m:
        return pd.Timestamp(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"(\d{1,2})[-/](\d{4})", t)
    if m:
        return month_end(int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"([a-z]{3})[a-z]*[- ](\d{2}|\d{4})", t)
    if m and m.group(1) in MONTHS:
        year = int(m.group(2))
        year += 2000 if year < 100 else 0
        return month_end(year, MONTHS[m.group(1)])
    return None


def same_month(a, b) -> bool:
    return a.year == b.year and a.month == b.month


def decide(findings: list) -> dict:
    """Turn the four check results for one claim line into one outcome.
    Hard failures recommend rejection. Missing or doubtful items need a person to ask or approve.
    Only a line with every check passed is ready to approve."""
    rejects = [f["reason"] for f in findings if f["level"] == "reject"]
    needs = [f["reason"] for f in findings if f["level"] == "needs_info"]
    if rejects:
        return {"outcome": "recommend_reject", "reasons": rejects + needs}
    if needs:
        return {"outcome": "needs_info", "reasons": needs}
    return {"outcome": "ready_to_approve", "reasons": ["All checks passed"]}


def overall(outcomes: list) -> str:
    """One label for the whole email from its line outcomes."""
    s = set(outcomes)
    if not s:
        return "needs_info"
    if s == {"ready_to_approve"}:
        return "ready_to_approve"
    if s == {"recommend_reject"}:
        return "recommend_reject"
    if "needs_info" in s:
        return "needs_info"
    return "mixed"


# --- supply planning ----------------------------------------------------------
def cover_months(qty_on_hand: float, monthly_outward: float):
    """Months of cover = packs on hand / packs sent out per month. None if nothing goes out."""
    if not monthly_outward or monthly_outward <= 0:
        return None
    return qty_on_hand / monthly_outward


def shelf_life_ok(expiry, as_of, shelf_life_months: float) -> bool:
    """CO-POL-014 s7.1: at least 60% of shelf life left and at least 60 days to expiry."""
    days_left = (expiry - as_of).days
    total_days = shelf_life_months * 30.4
    return days_left >= C.MIN_DAYS_TO_EXPIRY and total_days > 0 and days_left / total_days >= C.MIN_SHELF_LIFE_PCT


def shipment_cap(monthly_outward_receiver: float) -> float:
    """Schedule 2 s2.2: one shipment is at most 1.2 months of volume."""
    return C.MAX_SHIPMENT_MONTHS * monthly_outward_receiver


def fill_rate(invoiced: float, free: float, ordered: float):
    """Fill = (invoiced + free) / ordered. Ordered already includes free packs."""
    return None if not ordered else (invoiced + free) / ordered
