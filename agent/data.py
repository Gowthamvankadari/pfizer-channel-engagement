"""Loads the CSVs in data/ once and cleans the codes so lookups do not miss.

No database. Everything is a pandas table held in memory (lru_cache).
"""
from functools import lru_cache
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"
DATE_FORMATS = ["%d-%m-%Y", "%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y", "%b %d, %Y", "%d %b %Y"]


def parse_date(value):
    """Parse the mixed date formats in the data pack. Returns a pandas Timestamp or NaT."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return pd.NaT
    text = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return pd.to_datetime(text, format=fmt)
        except ValueError:
            continue
    return pd.NaT


def to_number(value):
    """'3,936.80' -> 3936.8. Blank or unreadable -> NaN."""
    if value is None:
        return float("nan")
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return float("nan")


def norm_cnf(code):
    """CF-N01, CFN01 and ' cf-n01 ' all become CF-N01."""
    if not isinstance(code, str):
        return code
    code = code.strip().upper()
    return "CF-" + code[2:].lstrip("-") if code.startswith("CF") else code


def norm_sku(code):
    """PFL-1301, pfl1301 and 'PFL1301 ' all become PFL1301."""
    if not isinstance(code, str):
        return code
    code = code.strip().upper()
    return "PFL" + code[3:].lstrip("-") if code.startswith("PFL") else code


def norm_invoice(text):
    """INV-S02-2510-053444 and inv/s02/2510/053444 both become INV/S02/2510/053444."""
    if not isinstance(text, str):
        return ""
    return text.strip().upper().replace("-", "/").replace(" ", "")


def _read(name):
    df = pd.read_csv(DATA / name, dtype=str)
    for col in df.columns:
        df[col] = df[col].str.strip()
    return df


@lru_cache(maxsize=1)
def skus():
    df = _read("sku_master.csv")
    df["sku_code"] = df["sku_code"].map(norm_sku)
    df["pts_inr"] = df["pts_inr"].map(to_number)
    df["shelf_life_months"] = df["shelf_life_months"].map(to_number)
    return df.drop_duplicates()


@lru_cache(maxsize=1)
def batches():
    df = _read("batch_master.csv")
    df["sku_code"] = df["sku_code"].map(norm_sku)
    df["batch_no"] = df["batch_no"].str.upper()
    df["expiry"] = df["expiry_date"].map(parse_date)
    df["mfg"] = df["mfg_date"].map(parse_date)
    return df.drop_duplicates(subset=["batch_no"])


@lru_cache(maxsize=1)
def stockists():
    df = _read("stockist_master.csv")
    df["stockist_code"] = df["stockist_code"].str.upper()
    df["cnf_code"] = df["cnf_code"].map(norm_cnf)
    return df.drop_duplicates(subset=["stockist_code"])


@lru_cache(maxsize=1)
def sales():
    """Primary sales, one row per invoice line per batch, with cleaned codes."""
    df = _read("primary_sales.csv")
    df["invoice_no"] = df["invoice_no"].map(norm_invoice)
    df["cnf_code"] = df["cnf_code"].map(norm_cnf)
    df["stockist_code"] = df["stockist_code"].str.upper()
    df["sku_code"] = df["sku_code"].map(norm_sku)
    df["batch_no"] = df["batch_no"].str.upper()
    df["date"] = df["invoice_date"].map(parse_date)
    for col in ["ordered_qty", "invoiced_qty", "free_qty", "pts_inr", "net_value_inr"]:
        df[col] = df[col].map(to_number)
    return df.drop_duplicates()


@lru_cache(maxsize=1)
def claims():
    df = _read("expiry_claims.csv")
    df["cnf_code"] = df["cnf_code"].map(norm_cnf)
    df["sku_code"] = df["sku_code"].map(norm_sku)
    df["stockist_code"] = df["stockist_code"].str.upper()
    df["batch_no"] = df["batch_no"].str.upper()
    df["date"] = df["claim_date"].map(parse_date)
    df["qty"] = df["qty_claimed"].map(to_number)
    df["original_invoice_ref"] = df["original_invoice_ref"].map(norm_invoice)
    return df.drop_duplicates()


@lru_cache(maxsize=1)
def snapshots():
    df = _read("cnf_stock_snapshot.csv")
    df["cnf_code"] = df["cnf_code"].map(norm_cnf)
    df["sku_code"] = df["sku_code"].map(norm_sku)
    df["batch_no"] = df["batch_no"].str.upper()
    df["date"] = df["snapshot_date"].map(parse_date)
    df["expiry"] = df["expiry_date"].map(parse_date)
    df["qty"] = df["qty_on_hand_packs"].map(to_number)
    df["monthly_outward"] = df["avg_monthly_outward_packs"].map(to_number)
    return df.drop_duplicates()


@lru_cache(maxsize=1)
def emails():
    df = _read("claim_emails.csv")
    return df.sort_values("email_id").reset_index(drop=True)
