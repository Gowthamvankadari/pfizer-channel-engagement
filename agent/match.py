"""match_sku: turn a product name as a stockist writes it into one SKU code.

Plain code, no model. The match is never guessed: one clear winner or no answer.
"""
import re

from agent import data

STOP = {"mg", "mcg", "ml", "g", "tablets", "tablet", "tabs", "capsules", "capsule", "caps", "strip", "strips",
        "syrup", "syp", "of", "the", "and", "with", "for", "box", "boxes", "pack", "packs", "our", "we", "are",
        "holding", "batch", "exp", "expiry", "expiring", "sr", "no", "per", "each"}
# Short forms stockists use, mapped to the word in the SKU master description.
ALIASES = {"iron": "ferrous", "multivit": "multivitamin", "pcm": "paracetamol", "lc": "levocetirizine",
           "syp": "syrup", "caps": "capsules", "amox": "amoxicillin", "clav": "clavulanic"}
GENERIC = {"syrup", "gel"}  # words that alone do not identify a product


def _words(text: str):
    return [w for w in re.findall(r"[a-z]+|\d+", text.lower())]


def _desc_index():
    out = {}
    for _, r in data.skus().iterrows():
        words = _words(r["product_description"])
        out[r["sku_code"]] = {
            "words": [w for w in words if w.isalpha()],
            "numbers": {int(w) for w in words if w.isdigit()},
        }
    return out


def match_sku(name: str) -> dict:
    """Returns {status: 'match'|'none'|'ambiguous', sku_code, candidates}."""
    if not name or not name.strip():
        return {"status": "none", "sku_code": None, "candidates": [], "reason": "No product name given"}
    tokens = [ALIASES.get(w, w) for w in _words(name)]
    names = [t for t in tokens if t.isalpha() and t not in STOP and len(t) >= 2]
    nums = [int(t) for t in tokens if t.isdigit()]
    scored = []
    for sku, d in _desc_index().items():
        strong = sum(1 for t in names if any(w.startswith(t) for w in d["words"]))
        special = 0
        for n in nums:
            if n in d["numbers"] or (len(d["numbers"]) >= 2 and n == sum(d["numbers"])):
                special += 1
        if strong == 0:
            continue
        if strong and all(t in GENERIC for t in names if any(w.startswith(t) for w in d["words"])):
            continue
        scored.append((strong * 10 + special, sku))
    if not scored:
        return {"status": "none", "sku_code": None, "candidates": [], "reason": f"No product in the SKU master matches '{name}'"}
    scored.sort(reverse=True)
    top = [s for sc, s in scored if sc == scored[0][0]]
    if len(top) == 1:
        return {"status": "match", "sku_code": top[0], "candidates": top, "reason": "One clear match"}
    return {"status": "ambiguous", "sku_code": None, "candidates": top, "reason": f"'{name}' fits more than one product"}
