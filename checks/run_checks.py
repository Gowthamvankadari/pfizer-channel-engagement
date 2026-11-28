"""Run the check set through the claims graph and print expected against actual.

    python checks/run_checks.py

Needs no model key. Exits with 1 if any row differs, so it can sit in a test run.
The expected outcomes were set by hand from CO-POL-014 s5 and the source rows, not copied from the output.
"""
import csv
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.pop("OPENROUTER_API_KEY", None)  # run on the plain reader so results do not depend on a model

from agent.graph import _email_from_register, run_claim  # noqa: E402


def main() -> int:
    bad = 0
    with open(ROOT / "checks" / "check_set.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    print(f"{'email':8} {'route':11} {'outcome':18} result")
    for r in rows:
        out = run_claim(_email_from_register(r["email_id"]))
        ok = out["route"] == r["expected_route"] and out["outcome"] == r["expected_outcome"]
        bad += not ok
        print(f"{r['email_id']:8} {out['route']:11} {out['outcome']:18} {'PASS' if ok else 'FAIL, expected ' + r['expected_route'] + '/' + r['expected_outcome']}")
    print(f"\n{len(rows) - bad} of {len(rows)} match")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
