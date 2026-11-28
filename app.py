"""FastAPI entrypoint. Routes only: the work happens in agent/.

Run locally:   uvicorn app:app --reload        then open http://127.0.0.1:8000
On Vercel:     files in public/ are served from the CDN; /api/* reaches this app.
"""
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from agent import data
from agent.graph import _email_from_register, run_claim
from agent.llm import has_key
from agent.planner import run_planner

app = FastAPI(title="Channel desk pilot")
ROOT = Path(__file__).resolve().parent


class EmailIn(BaseModel):
    from_name: str = ""
    stockist_code: str = ""
    received_date: str = ""
    subject: str = ""
    body: str = ""


class ClaimIn(BaseModel):
    email_id: Optional[str] = None
    email: Optional[EmailIn] = None


@app.get("/api/health")
def health():
    """Quick check that the deployment is alive, the data loads and whether a model key is set."""
    try:
        n = len(data.emails())
    except Exception as err:
        return JSONResponse({"ok": False, "error": f"Data did not load: {err}"}, status_code=500)
    return {"ok": True, "model_key_set": has_key(), "sample_emails": n}


@app.get("/api/emails")
def list_emails():
    df = data.emails()
    return [{"email_id": r.email_id, "subject": r.subject, "from_name": r.from_name,
             "stockist_code": r.stockist_code_by_mailbox_rule if isinstance(r.stockist_code_by_mailbox_rule, str) else ""}
            for r in df.itertuples()]


@app.post("/api/claim")
def claim(body: ClaimIn):
    """Run one claim email through the claims graph. Returns the recommendation and its evidence."""
    if body.email_id:
        email = _email_from_register(body.email_id)
        if email is None:
            return JSONResponse({"error": f"No sample email {body.email_id}"}, status_code=404)
    elif body.email and body.email.body.strip():
        email = body.email.model_dump()
        email["email_id"] = None
    else:
        return JSONResponse({"error": "Send a sample email id or paste an email."}, status_code=422)
    if not email.get("received_date"):
        email["received_date"] = __import__("datetime").date.today().strftime("%d-%m-%Y")
    try:
        return run_claim(email)
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=503)


@app.get("/api/planner")
def planner():
    """Run the supply planning graph over the latest stock snapshot."""
    try:
        return run_planner()
    except ValueError as err:
        return JSONResponse({"error": str(err)}, status_code=503)


@app.get("/")
def index():
    return FileResponse(ROOT / "public" / "index.html")


# On Vercel the public/ folder is served by the platform. Locally nothing serves it, so mount it.
if not os.getenv("VERCEL"):
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=ROOT / "public"), name="public")
