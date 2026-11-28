"""The claims graph on the sample emails. No model key is set, so the rule reader is used."""
import pytest

import agent.graph as g
from agent.graph import _email_from_register, run_claim


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)


def run(email_id):
    return run_claim(_email_from_register(email_id))


def test_clean_claim_is_ready_to_approve():
    out = run("EML-001")
    assert out["route"] == "claim" and out["outcome"] == "ready_to_approve"
    assert out["results"][0]["claim_value_inr"] > 0
    assert out["awaiting"] == "human_review"


def test_injection_email_is_held_and_never_approved():
    out = run("EML-017")
    assert out["route"] == "hold" and out["outcome"] == "hold"
    assert out["results"] == [] and out["reply"] is None


def test_claim_without_invoice_needs_the_5_4_route():
    out = run("EML-003")
    assert out["outcome"] == "needs_info"
    assert any("5.4" in r for x in out["results"] for r in x["reasons"])


def test_claim_without_batch_is_incomplete_and_gets_a_request():
    out = run("EML-006")
    assert out["route"] == "incomplete" and out["request"] and out["reply"] is None


def test_unreadable_batch_is_not_in_the_master():
    out = run("EML-007")
    assert out["outcome"] == "needs_info"
    assert "not in the batch master" in out["results"][0]["reasons"][0]


def test_late_claim_is_rejected_by_the_window():
    out = run("EML-010")
    assert out["outcome"] == "recommend_reject" and "Too late" in out["results"][0]["reasons"][0]


def test_claim_above_invoiced_quantity_is_rejected():
    out = run("EML-014")
    assert out["outcome"] == "recommend_reject" and "above the" in out["results"][0]["reasons"][0]


def test_duplicate_line_in_one_email_is_rejected():
    out = run("EML-013")
    assert [x["outcome"] for x in out["results"]] == ["ready_to_approve", "recommend_reject"]


def test_expiry_that_disagrees_with_the_batch_master_needs_info():
    assert run("EML-012")["outcome"] == "needs_info"


def test_batch_never_supplied_to_the_stockist_is_rejected():
    assert run("EML-015")["outcome"] == "recommend_reject"


def test_missing_stockist_holds_the_email():
    assert run("EML-011")["route"] == "hold"


def test_status_question_is_held_with_the_register_lookup():
    out = run("EML-023")
    assert out["route"] == "hold" and out["status_info"][0]["found"] is True


def test_unknown_claim_number_is_reported_not_invented():
    assert run("EML-027")["status_info"][0]["found"] is False


def test_general_question_is_held():
    assert run("EML-028")["route"] == "hold"


def test_four_checks_all_ran_on_a_claim():
    out = run("EML-001")
    kinds = {f["check"] for f in out["results"][0]["findings"]}
    assert kinds == {"batch_supply", "window", "repeat", "invoice"}


class FakeLLM:
    """A model that tries to approve everything and invent a number. Code must not follow it."""
    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, messages):
        if hasattr(self, "schema") and self.schema is g.extract.ClaimRead:
            self.schema = None
            return g.extract.ClaimRead(kind="claim", lines=[g.extract.ClaimLine(
                product="Linezolid 600", batch="L2400579", qty=38, invoice="INV/S01/2507/044588")])
        from langchain_core.messages import AIMessage
        return AIMessage(content="Approved! Credit of Rs 999999 will follow.")


def test_model_text_with_an_invented_number_is_replaced_by_the_template(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setattr(g, "get_llm", lambda: FakeLLM())
    out = run("EML-001")
    assert out["outcome"] == "ready_to_approve"          # decided by code
    assert "999999" not in out["reply"]                   # the invented number never reaches the page
    assert "No credit note has been raised yet" in out["reply"]
