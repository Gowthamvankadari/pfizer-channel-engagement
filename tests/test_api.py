"""The API answers without a model key. No cost."""
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_health():
    body = client.get("/api/health").json()
    assert body["ok"] is True and body["sample_emails"] == 30


def test_sample_emails_are_listed():
    assert len(client.get("/api/emails").json()) == 30


def test_claim_by_sample_id(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    r = client.post("/api/claim", json={"email_id": "EML-001"})
    assert r.status_code == 200 and r.json()["outcome"] == "ready_to_approve"


def test_claim_pasted_email(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    r = client.post("/api/claim", json={"email": {"stockist_code": "STK0117", "received_date": "16-10-2026", "subject": "Claim",
                                                  "body": "Linezolid 600 mg tablets, batch L2400579, exp Oct-26, 38 strips, inv INV/S01/2507/044588"}})
    assert r.status_code == 200 and r.json()["route"] == "claim"


def test_unknown_sample_is_not_found():
    assert client.post("/api/claim", json={"email_id": "EML-999"}).status_code == 404


def test_empty_request_is_rejected():
    assert client.post("/api/claim", json={}).status_code == 422


def test_planner_endpoint(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert client.get("/api/planner").json()["cnfs"]
