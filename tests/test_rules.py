"""One test per business rule. No model, no key."""
import pandas as pd

from agent import rules

D = pd.Timestamp


def test_near_expiry_window_opens_90_days_before():
    assert rules.claim_window(D("2026-07-02"), D("2026-10-01"))["ok"] is False   # 91 days to expiry
    assert rules.claim_window(D("2026-07-03"), D("2026-10-01"))["claim_type"] == "Near expiry"   # exactly 90 days


def test_too_early_is_rejected():
    w = rules.claim_window(D("2026-01-01"), D("2026-10-31"))
    assert w["ok"] is False and "Too early" in w["reason"]


def test_expired_inside_90_days_is_ok():
    w = rules.claim_window(D("2026-10-15"), D("2026-09-01"))
    assert w["ok"] and w["claim_type"] == "Expired"


def test_more_than_90_days_after_expiry_is_never_accepted():
    w = rules.claim_window(D("2026-10-15"), D("2026-07-01"))
    assert w["ok"] is False and "Too late" in w["reason"]


def test_quantity_must_not_exceed_invoiced_including_free():
    assert rules.quantity_limit(100, 100)["ok"]
    assert not rules.quantity_limit(101, 100)["ok"]


def test_earlier_claims_use_up_the_quantity():
    assert not rules.quantity_limit(60, 100, already_claimed=50)["ok"]


def _sales():
    return pd.DataFrame([{"invoice_no": "INV/A/1", "stockist_code": "STK1", "batch_no": "B1"}])


def test_invoice_found_and_matching():
    assert rules.invoice_check("INV/A/1", _sales(), "STK1", "B1")["state"] == "ok"


def test_invoice_for_another_stockist_is_a_mismatch():
    assert rules.invoice_check("INV/A/1", _sales(), "STK2", "B1")["state"] == "mismatch"


def test_invoice_not_in_records():
    assert rules.invoice_check("INV/Z/9", _sales(), "STK1", "B1")["state"] == "not_found"


def test_no_invoice_goes_to_the_5_4_route():
    r = rules.invoice_check("", _sales(), "STK1", "B1")
    assert r["state"] == "none" and "5.4" in r["reason"]


def test_stated_expiry_formats():
    assert rules.parse_stated_expiry("Oct-26") == D("2026-10-31")
    assert rules.parse_stated_expiry("09/2026") == D("2026-09-30")
    assert rules.parse_stated_expiry("Sep 2026") == D("2026-09-30")
    assert rules.parse_stated_expiry("31-10-2026") == D("2026-10-31")
    assert rules.parse_stated_expiry("soon") is None


def test_decide_reject_beats_needs_info_beats_ready():
    ok = {"level": "ok", "reason": "fine"}
    need = {"level": "needs_info", "reason": "ask"}
    bad = {"level": "reject", "reason": "no"}
    assert rules.decide([ok, ok])["outcome"] == "ready_to_approve"
    assert rules.decide([ok, need])["outcome"] == "needs_info"
    assert rules.decide([need, bad])["outcome"] == "recommend_reject"


def test_overall_label():
    assert rules.overall(["ready_to_approve", "recommend_reject"]) == "mixed"
    assert rules.overall(["recommend_reject", "recommend_reject"]) == "recommend_reject"
    assert rules.overall(["ready_to_approve", "needs_info"]) == "needs_info"


def test_cover_months():
    assert rules.cover_months(300, 100) == 3
    assert rules.cover_months(300, 0) is None


def test_shelf_life_rule_60_percent_and_60_days():
    asof = D("2026-09-30")
    assert rules.shelf_life_ok(D("2028-03-31"), asof, 24)       # about 18 months left of 24
    assert not rules.shelf_life_ok(D("2027-03-31"), asof, 24)   # 6 months left: under 60%
    assert not rules.shelf_life_ok(D("2026-11-01"), asof, 36)   # under 60 days


def test_shipment_cap_is_1_2_months():
    assert rules.shipment_cap(1000) == 1200


def test_fill_rate_counts_free_packs():
    assert rules.fill_rate(90, 10, 100) == 1.0
    assert rules.fill_rate(0, 0, 0) is None
