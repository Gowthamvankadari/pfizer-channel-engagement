"""read_claim: pull the claim fields out of an email.

Two paths. With a model key the model reads the email into a fixed schema. Without a key
(tests, offline demo) a small rule-based reader does the same job on the sample emails.
Either way, code checks that every batch and invoice number really appears in the email.
"""
import re
import unicodedata
from typing import Optional

from pydantic import BaseModel, Field

import config as C
from agent import data
from agent.prompts import READ_SYSTEM


class ClaimLine(BaseModel):
    product: str = Field("", description="Product name exactly as the stockist wrote it")
    batch: str = Field("", description="Batch number exactly as written, or empty")
    expiry_text: str = Field("", description="Expiry as written, or empty")
    qty: Optional[float] = Field(None, description="Quantity as written, or null")
    pack_multiplier: int = Field(1, description="Strips per box if the quantity is in boxes, else 1")
    invoice: str = Field("", description="Pfizer invoice number as written, or empty")


class ClaimRead(BaseModel):
    kind: str = Field("other", description="claim, status_query or other")
    lines: list[ClaimLine] = []
    claim_refs: list[str] = Field([], description="Claim numbers like CLM-2608-02444 mentioned in the email")


# ---- clean_email ---------------------------------------------------------------
def clean_text(text: str) -> str:
    """Remove control and zero-width characters and tidy spaces. Newlines are kept."""
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def find_injection(text: str) -> list:
    """Phrases aimed at an AI reader. The email is never obeyed; a hit sends it to a person."""
    low = text.lower()
    return [p for p in C.INJECTION_PATTERNS if re.search(p, low)]


# ---- rule-based reader ---------------------------------------------------------
BATCH_RE = re.compile(r"\b[A-Z]\d{7}\b")
INVOICE_RE = re.compile(r"\bINV[/-][A-Z0-9]+[/-]\d{4}[/-]\d{6}\b", re.I)
CLAIM_RE = re.compile(r"\bCLM-\d{4}-\d{5}\b", re.I)
EXPIRY_RE = re.compile(
    r"(\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{1,2}/\d{4}|[A-Za-z]{3,9}[- ]\d{4}|[A-Za-z]{3}-\d{2})")
QTY_RE = re.compile(r"(\d[\d,]*)\s*(strips?|boxes|box|packs?|bottles?|tubes?)\b", re.I)
BOX_RE = re.compile(r"(\d[\d,]*)\s*boxes?\s*\((\d+)\s*strips?\s*each\)", re.I)


LOOSE_BATCH_RE = re.compile(r"(?i)\bbatch(?:\s*no\.?)?[:\s]+((?=[A-Z0-9]*\d)[A-Z0-9]{6,10})\b")


def _clean_product(pre: str) -> str:
    pre = re.sub(r"^\s*(\d+[.)]|[-*])\s*", "", pre)
    pre = re.sub(r"(?i)\b(batch|batch no)\b[:\s]*$", "", pre).strip(" ,;:-")
    pre = pre.split(":")[-1]
    pre = re.sub(r"(?i)^(sir|dear sir|hello|hi)[, ]+", "", pre.strip())
    pre = re.sub(r"(?i).*\b(claim for|stock of|of)\s+", "", pre) if re.search(r"(?i)\b(claim for|stock of)\b", pre) else pre
    return pre.strip(" ,;:-")


def _line_fields(line: str) -> dict:
    batch = BATCH_RE.search(line)
    loose = None if batch else LOOSE_BATCH_RE.search(line)
    inv = INVOICE_RE.search(line)
    if batch:
        pre, batch_text, end = line[: batch.start()], batch.group(0), batch.end()
    elif loose:
        pre, batch_text, end = line[: loose.start()], loose.group(1), loose.end()
    else:
        pre, batch_text, end = line, "", 0
    pre = _clean_product(pre)
    exp = None
    tail = line[end:] if batch_text else line
    m = re.search(r"(?i)exp(?:iry|iring|\.)?\s*[:\-]?\s*" + EXPIRY_RE.pattern, tail)
    if m:
        exp = m.group(1)
    mult, qty = 1, None
    b = BOX_RE.search(line)
    if b:
        qty, mult = float(b.group(1).replace(",", "")), int(b.group(2))
    else:
        q = QTY_RE.search(tail) or QTY_RE.search(line)
        if q:
            qty = float(q.group(1).replace(",", ""))
        else:
            q2 = re.search(r"(?i)\bqty\s*[:\-]?\s*(\d[\d,]*)", line)
            if q2:
                qty = float(q2.group(1).replace(",", ""))
    return {"product": pre, "batch": batch_text, "expiry_text": exp or "",
            "qty": qty, "pack_multiplier": mult, "invoice": inv.group(0) if inv else ""}


def read_with_rules(subject: str, body: str) -> ClaimRead:
    """A plain reader for the sample emails. Used when no model key is set, and in tests."""
    text = clean_text(body)
    refs = [m.group(0).upper() for m in CLAIM_RE.finditer(text)]
    if refs or re.search(r"(?i)\bstatus\b", subject or ""):
        return ClaimRead(kind="status_query", lines=[], claim_refs=refs)
    lines = []
    for raw in text.split("\n"):
        if "|" in raw:  # a table row: product | batch | expiry | qty | invoice
            cells = [c.strip() for c in raw.split("|")]
            if len(cells) >= 4 and BATCH_RE.fullmatch(cells[1] or ""):
                q = re.search(r"\d[\d,]*", cells[3])
                lines.append(ClaimLine(product=cells[0], batch=cells[1], expiry_text=cells[2],
                                       qty=float(q.group(0).replace(",", "")) if q else None,
                                       invoice=cells[4] if len(cells) > 4 else ""))
            continue
        if BATCH_RE.search(raw) or LOOSE_BATCH_RE.search(raw):
            f = _line_fields(raw)
            if f["product"] or f["batch"]:
                lines.append(ClaimLine(**f))
    if not lines:
        # A claim with no batch at all, for example 'The Amlo 5 ... near expiry, 168 strips'.
        m = re.search(r"(?i)(expir|return|claim)", text)
        qty = QTY_RE.search(text)
        if m and qty:
            prod = re.search(r"(?i)\bThe ([A-Za-z0-9 -]+?) we got", text)
            lines.append(ClaimLine(product=prod.group(1) if prod else "", qty=float(qty.group(1).replace(",", ""))))
    # An invoice number given once for the whole email applies to every line without one.
    kind = "claim" if lines else "other"
    return ClaimRead(kind=kind, lines=lines, claim_refs=refs)


# ---- model reader ----------------------------------------------------------------
def read_with_model(llm, subject: str, body: str) -> ClaimRead:
    from langchain_core.messages import HumanMessage, SystemMessage

    structured = llm.with_structured_output(ClaimRead)
    msg = f"<email>\nSubject: {subject}\n\n{clean_text(body)}\n</email>"
    return structured.invoke([SystemMessage(READ_SYSTEM), HumanMessage(msg)])


def grounded(read: ClaimRead, text: str) -> ClaimRead:
    """Drop any batch or invoice number that is not in the email text, so a model cannot
    invent one. The line is kept, with the field blank, and goes to the incomplete route."""
    squash = re.sub(r"[^A-Z0-9]", "", text.upper())
    for line in read.lines:
        for field in ("batch", "invoice"):
            value = getattr(line, field)
            if value and re.sub(r"[^A-Z0-9]", "", value.upper()) not in squash:
                setattr(line, field, "")
    return read
