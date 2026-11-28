"""The supply planning graph (LangGraph).

load_stock -> stock_cover -> three checks in parallel (find_imbalance, scheme_gaps,
unfilled_by_cnf) -> propose_moves -> explain_agent (model + tools loop) -> planner_approves.
Plain code finds the gaps and proposes the moves. The model only explains them.
"""
import operator
from functools import lru_cache
from typing import Annotated, TypedDict

import pandas as pd
from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

import config as C
from agent import data, rules
from agent.llm import get_llm, has_key

MAX_TRIPS = 3
EXPLAIN_SYSTEM = (
    "You explain stock move proposals to a supply planner in plain English, two sentences each. "
    "Use the tools for any figure you are not given. Never invent a number, batch or date. "
    "You explain only: the planner decides."
)


# ---- plain functions --------------------------------------------------------------
@lru_cache(maxsize=1)
def sku_cover_table() -> pd.DataFrame:
    """Latest snapshot per C&F, one row per C&F and SKU, with months of cover.
    Monthly outward is counted once per SKU (it repeats on every batch row)."""
    snap = data.snapshots()
    latest = snap.groupby("cnf_code")["date"].transform("max")
    cur = snap[snap["date"] == latest]
    sk = data.skus().set_index("sku_code")
    g = cur.groupby(["cnf_code", "sku_code"]).agg(qty=("qty", "sum"), outward=("monthly_outward", "max"), as_of=("date", "max")).reset_index()
    full = pd.MultiIndex.from_product([sorted(g["cnf_code"].unique()), sk.index], names=["cnf_code", "sku_code"])
    g = g.set_index(["cnf_code", "sku_code"]).reindex(full).reset_index()
    as_of = g.groupby("cnf_code")["as_of"].transform("max")
    g["as_of"] = g["as_of"].fillna(as_of)
    g["qty"] = g["qty"].fillna(0.0)
    g["pts"] = g["sku_code"].map(sk["pts_inr"])
    g["product"] = g["sku_code"].map(sk["product_description"])
    g["cover"] = [rules.cover_months(q, o) if pd.notna(o) else None for q, o in zip(g["qty"], g["outward"])]
    return g


@lru_cache(maxsize=1)
def cnf_table() -> list:
    g = sku_cover_table()
    cities = data.snapshots().drop_duplicates("cnf_code").set_index("cnf_code")["cnf_city"]
    out = []
    for cnf, d in g.groupby("cnf_code"):
        stock = float((d["qty"] * d["pts"]).sum())
        outward = float((d["outward"].fillna(0) * d["pts"]).sum())
        out.append({"cnf_code": cnf, "city": cities.get(cnf), "as_of": d["as_of"].max().strftime("%d-%m-%Y"),
                    "stock_value_inr": round(stock, 0), "cover_months": round(stock / outward, 2) if outward else None,
                    "skus_at_zero": int((d["qty"] <= 0).sum()), "skus_total": int(len(d))})
    return sorted(out, key=lambda r: r["cover_months"] if r["cover_months"] is not None else 99)


def find_imbalance_rows() -> list:
    g = sku_cover_table().dropna(subset=["cover"])
    out = []
    for sku, d in g.groupby("sku_code"):
        short = d[d["cover"] < C.SHORT_COVER_MONTHS]
        long_ = d[d["cover"] > C.LONG_COVER_MONTHS]
        if len(short) and len(long_):
            out.append({"sku_code": sku, "product": d["product"].iloc[0],
                        "short": [{"cnf_code": r.cnf_code, "cover": round(r.cover, 2), "qty": int(r.qty)} for r in short.itertuples()],
                        "long": [{"cnf_code": r.cnf_code, "cover": round(r.cover, 2), "qty": int(r.qty)} for r in long_.itertuples()]})
    return out


@lru_cache(maxsize=1)
def _orders_last_12m() -> pd.DataFrame:
    s = data.sales()
    end = s["date"].max()
    start = end - pd.DateOffset(months=C.UNFILLED_WINDOW_MONTHS)
    w = s[(s["date"] > start) & (s["date"] <= end)]
    g = w.groupby(["invoice_no", "sku_code", "cnf_code"], as_index=False).agg(
        ordered=("ordered_qty", "max"), invoiced=("invoiced_qty", "sum"), free=("free_qty", "sum"),
        pts=("pts_inr", "max"), scheme=("scheme_code", lambda x: any(isinstance(v, str) and v not in ("-", "NA", "") for v in x)))
    return g[g["ordered"].notna() & (g["ordered"] > 0)]


@lru_cache(maxsize=1)
def unfilled_rows() -> list:
    g = _orders_last_12m().copy()
    g["supplied"] = g["invoiced"] + g["free"]
    g["gap"] = (g["ordered"] - g["supplied"]).clip(lower=0)
    out = []
    for cnf, d in g.groupby("cnf_code"):
        out.append({"cnf_code": cnf, "fill_pct_qty": round(float(100 * d["supplied"].sum() / d["ordered"].sum()), 1),
                    "fill_pct_value": round(float(100 * (d["supplied"] * d["pts"]).sum() / (d["ordered"] * d["pts"]).sum()), 1),
                    "unfilled_value_inr": round(float((d["gap"] * d["pts"]).sum()), 0)})
    return sorted(out, key=lambda r: -r["unfilled_value_inr"])


def scheme_gap_rows() -> list:
    scheme_skus = set(_orders_last_12m().query("scheme")["sku_code"])
    g = sku_cover_table()
    d = g[g["sku_code"].isin(scheme_skus) & (g["cover"].fillna(99) < C.SHORT_COVER_MONTHS)]
    return [{"cnf_code": r.cnf_code, "sku_code": r.sku_code, "product": r.product, "qty": int(r.qty),
             "cover": None if r.cover is None else round(r.cover, 2)} for r in d.itertuples()]


def propose_move_rows() -> list:
    snap = data.snapshots()
    latest = snap.groupby("cnf_code")["date"].transform("max")
    cur = snap[snap["date"] == latest]
    sk = data.skus().set_index("sku_code")
    moves = []
    for item in find_imbalance_rows():
        sku = item["sku_code"]
        pts, life = float(sk.loc[sku, "pts_inr"]), float(sk.loc[sku, "shelf_life_months"])
        table = sku_cover_table()
        t = table[table["sku_code"] == sku].set_index("cnf_code")
        for rcv in item["short"]:
            need_pk = C.TARGET_COVER_MONTHS * t.loc[rcv["cnf_code"], "outward"] - t.loc[rcv["cnf_code"], "qty"]
            cap = rules.shipment_cap(t.loc[rcv["cnf_code"], "outward"])
            want = min(need_pk, cap)
            for dn in sorted(item["long"], key=lambda x: -x["cover"]):
                if want < 1:
                    break
                surplus = dn["qty"] - C.TARGET_COVER_MONTHS * t.loc[dn["cnf_code"], "outward"]
                b = cur[(cur["cnf_code"] == dn["cnf_code"]) & (cur["sku_code"] == sku) & (cur["qty"] > 0)]
                ok = b[[rules.shelf_life_ok(r.expiry, r.date, life) for r in b.itertuples()]].sort_values("expiry")
                eligible = float(ok["qty"].sum())
                qty = int(min(want, surplus, eligible))
                if qty < 1:
                    continue
                left, used = qty, []
                for r in ok.itertuples():   # first expiry first out
                    take = int(min(left, r.qty))
                    used.append({"batch_no": r.batch_no, "qty": take, "expiry": r.expiry.strftime("%d-%m-%Y")})
                    left -= take
                    if left <= 0:
                        break
                skipped = int(b["qty"].sum() - eligible)
                moves.append({"sku_code": sku, "product": item["product"], "from_cnf": dn["cnf_code"], "to_cnf": rcv["cnf_code"],
                              "qty_packs": qty, "value_at_pts_inr": round(qty * pts, 0), "batches": used,
                              "from_cover": dn["cover"], "to_cover": rcv["cover"],
                              "skipped_short_shelf_life_packs": skipped,
                              "route": f"Return to the CDC, then replenish (takes {C.RETURN_TO_CDC_DAYS} days). Needs Head of Supply Chain approval (Schedule 2, s2.5)",
                              "rules": ["Schedule 2 s2.2: top up to 2 months, one shipment at most 1.2 months", "CO-POL-014 s7.1: only batches with 60% shelf life and 60 days left"]})
                want -= qty
    moves.sort(key=lambda m: -m["value_at_pts_inr"])
    return moves


def template_explanation(m: dict) -> str:
    return (f"{m['to_cnf']} holds {m['to_cover']} months of cover on {m['product']} against a 2 month target, "
            f"while {m['from_cnf']} holds {m['from_cover']} months. Moving {m['qty_packs']:,} packs "
            f"(about Rs {m['value_at_pts_inr']:,.0f} at PTS) evens this out; it goes through the CDC and needs approval.")


# ---- tools for the explain loop ------------------------------------------------------
@tool
def lookup_cover(cnf_code: str, sku_code: str) -> dict:
    """Months of cover, packs on hand and monthly outward for one C&F and one SKU in the latest snapshot."""
    t = sku_cover_table()
    r = t[(t["cnf_code"] == data.norm_cnf(cnf_code)) & (t["sku_code"] == data.norm_sku(sku_code))]
    if r.empty:
        return {"found": False, "cnf_code": cnf_code, "sku_code": sku_code}
    r = r.iloc[0]
    return {"found": True, "cnf_code": r["cnf_code"], "sku_code": r["sku_code"], "qty_on_hand": int(r["qty"]),
            "monthly_outward": None if pd.isna(r["outward"]) else int(r["outward"]),
            "cover_months": None if r["cover"] is None else round(r["cover"], 2)}


PLANNER_TOOLS = [lookup_cover]


# ---- graph ------------------------------------------------------------------------------
class State(TypedDict, total=False):
    cnfs: list
    imbalance: list
    scheme: list
    unfilled: list
    moves: list
    explanations: list
    messages: Annotated[list[AnyMessage], add_messages]
    trips: int
    trace: Annotated[list, operator.add]


def load_stock(state):
    return {"trace": ["load_stock: latest snapshot per C&F"]}


def stock_cover(state):
    return {"cnfs": cnf_table(), "trace": ["stock_cover: months of cover per C&F and SKU"]}


def find_imbalance(state):
    r = find_imbalance_rows()
    return {"imbalance": r, "trace": [f"find_imbalance: {len(r)} SKU(s) short at one C&F and long at another"]}


def scheme_gaps(state):
    r = scheme_gap_rows()
    return {"scheme": r, "trace": [f"scheme_gaps: {len(r)} scheme SKU line(s) under {C.SHORT_COVER_MONTHS} month of cover"]}


def unfilled_by_cnf(state):
    return {"unfilled": unfilled_rows(), "trace": ["unfilled_by_cnf: fill rate by C&F, last 12 months"]}


def propose_moves(state):
    m = propose_move_rows()
    return {"moves": m, "trace": [f"propose_moves: {len(m)} move(s), via the CDC, skipping short shelf life stock"]}


def explain_agent(state):
    moves = state.get("moves", [])[:8]
    if not has_key() or not moves:
        return {"explanations": [template_explanation(m) for m in moves], "trace": ["explain_agent: template text (no model key)"]}
    llm = get_llm().bind_tools(PLANNER_TOOLS)
    msgs = state.get("messages") or [HumanMessage("Explain each of these proposed moves:\n" + "\n".join(
        f"{i+1}. {m['sku_code']} {m['product']}: {m['qty_packs']} packs from {m['from_cnf']} (cover {m['from_cover']}) to {m['to_cnf']} (cover {m['to_cover']})" for i, m in enumerate(moves)))]
    reply = llm.invoke([SystemMessage(EXPLAIN_SYSTEM), *msgs])
    return {"messages": msgs if not state.get("messages") else [reply] and [reply], "trips": state.get("trips", 0) + 1,
            "explanations": [reply.content] if not getattr(reply, "tool_calls", None) else state.get("explanations", []),
            "trace": ["explain_agent: model call"]}


def run_tools(state):
    by = {t.name: t for t in PLANNER_TOOLS}
    out = [ToolMessage(content=str(by[c["name"]].invoke(c["args"])), tool_call_id=c["id"], name=c["name"])
           for c in state["messages"][-1].tool_calls]
    return {"messages": out, "trace": ["tools: read-only lookups"]}


def route_explain(state):
    last = (state.get("messages") or [None])[-1]
    return "tools" if getattr(last, "tool_calls", None) and state.get("trips", 0) < MAX_TRIPS else "planner_approves"


def planner_approves(state):
    return {"trace": ["planner_approves: waiting for the planner (Approve or Reject each move)"]}


def build():
    b = StateGraph(State)
    for n, f in [("load_stock", load_stock), ("stock_cover", stock_cover), ("find_imbalance", find_imbalance),
                 ("scheme_gaps", scheme_gaps), ("unfilled_by_cnf", unfilled_by_cnf), ("propose_moves", propose_moves),
                 ("explain_agent", explain_agent), ("tools", run_tools), ("planner_approves", planner_approves)]:
        b.add_node(n, f)
    b.add_edge(START, "load_stock")
    b.add_edge("load_stock", "stock_cover")
    for c in ("find_imbalance", "scheme_gaps", "unfilled_by_cnf"):
        b.add_edge("stock_cover", c)
        b.add_edge(c, "propose_moves")
    b.add_edge("propose_moves", "explain_agent")
    b.add_conditional_edges("explain_agent", route_explain, {"tools": "tools", "planner_approves": "planner_approves"})
    b.add_edge("tools", "explain_agent")
    b.add_edge("planner_approves", END)
    return b.compile()


graph = build()


def run_planner() -> dict:
    final = graph.invoke({"trace": [], "trips": 0})
    for m, text in zip(final.get("moves", []), final.get("explanations", []) + [None] * 99):
        m["explanation"] = text or template_explanation(m)
    return {"cnfs": final["cnfs"], "imbalance_count": len(final["imbalance"]), "scheme_gaps": final["scheme"],
            "unfilled": final["unfilled"], "moves": final["moves"], "trace": final["trace"], "awaiting": "planner"}
