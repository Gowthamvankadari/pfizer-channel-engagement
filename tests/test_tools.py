"""Tests that run without an API key."""
from agent.tools import batch_record, claim_status, earlier_claims, supplied_to_stockist


def test_known_batch_is_found():
    rec = batch_record("K2300101")
    assert rec["found"] is True and rec["sku_code"] == "PFL1001"


def test_unknown_batch_is_reported_not_invented():
    assert batch_record("ZZ999")["found"] is False


def test_batch_lookup_ignores_case_and_spaces():
    assert batch_record("  k2300101 ")["found"] is True


def test_unknown_claim_number_is_not_found():
    assert claim_status("CLM-2609-99999")["found"] is False


def test_supplied_quantity_is_zero_for_a_stranger():
    assert supplied_to_stockist("STK0001", "K2300101")["packs"] >= 0
    assert supplied_to_stockist("NOPE", "K2300101")["packs"] == 0


def test_earlier_claims_returns_a_list():
    assert isinstance(earlier_claims("STK0145", "K2310408"), list)
