import pytest

from agent import planner as P


def test_cover_matches_the_discovery_note():
    t = {r["cnf_code"]: r for r in P.cnf_table()}
    assert t["CF-N02"]["cover_months"] == pytest.approx(0.32, abs=0.01)   # Lucknow
    assert t["CF-N02"]["skus_at_zero"] == 23
    assert t["CF-E01"]["cover_months"] > 3                                   # Kolkata


def test_fill_rate_last_12_months_matches_the_discovery_note():
    g = P._orders_last_12m()
    supplied = g.invoiced + g.free
    assert round(100 * supplied.sum() / g.ordered.sum(), 1) == 89.3
    assert round(100 * (supplied * g.pts).sum() / (g.ordered * g.pts).sum(), 1) == 86.2


def test_every_move_respects_the_rules():
    moves = P.propose_move_rows()
    assert moves
    for m in moves:
        assert m["from_cnf"] != m["to_cnf"]
        assert m["qty_packs"] >= 1
        assert sum(b["qty"] for b in m["batches"]) == m["qty_packs"]
        assert m["from_cover"] > 3 and m["to_cover"] < 1


def test_moves_never_exceed_1_2_months_for_the_receiver():
    t = P.sku_cover_table().set_index(["cnf_code", "sku_code"])
    for m in P.propose_move_rows():
        outward = t.loc[(m["to_cnf"], m["sku_code"]), "outward"]
        assert m["qty_packs"] <= 1.2 * outward + 1e-6


def test_run_planner_returns_everything_the_screen_needs(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    out = P.run_planner()
    assert out["cnfs"] and out["moves"] and out["moves"][0]["explanation"]
    assert out["awaiting"] == "planner"
