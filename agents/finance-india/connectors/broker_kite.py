"""Broker holdings export in the Kite (Zerodha) console CSV layout.

A live version would use the broker's own read-only API or official MCP server;
this connector reads the downloaded file so the test needs no login.
"""
from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

NAME = "Broker (Kite export)"
HEADER = ["Instrument", "Qty.", "Avg. cost", "LTP", "Invested", "Cur. val", "P&L", "Net chg.", "Day chg."]

# Public facts about listed instruments: what kind of exposure each one is.
INSTRUMENTS = {
    "INFY": ("Infosys", "equity", "IT services"),
    "HDFCBANK": ("HDFC Bank", "equity", "Banking"),
    "ITC": ("ITC", "equity", "FMCG"),
    "LT": ("Larsen & Toubro", "equity", "Capital goods"),
    "NIFTYBEES": ("Nifty 50 ETF", "equity", "Index (diversified)"),
    "GOLDBEES": ("Gold ETF", "gold", "Gold"),
}


def detect(path: Path) -> bool:
    if path.suffix.lower() != ".csv":
        return False
    return path.read_text(encoding="utf-8", errors="replace").startswith("Instrument,Qty.")


def parse(path: Path) -> dict:
    from . import ConnectorError, num

    rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
    if rows[0] != HEADER:
        raise ConnectorError(f"{NAME}: unexpected columns {rows[0]}")
    m = re.search(r"(\d{4}-\d{2}-\d{2})", path.name)
    as_of = m.group(1) if m else date.today().isoformat()
    out = []
    for r in rows[1:]:
        if not r:
            continue
        sym = r[0].strip()
        name, cls, sector = INSTRUMENTS.get(sym, (sym, "equity", "Unknown"))
        qty, avg, ltp = num(r[1]), num(r[2]), num(r[3])
        out.append({
            "source": path.name, "institution": NAME, "kind": "etf" if sym.endswith("BEES") else "stock",
            "symbol": sym, "name": name, "units": qty, "price": ltp, "value": round(qty * ltp, 2),
            "cost": round(qty * avg, 2), "as_of": as_of, "asset_class": cls, "sector": sector,
        })
    if not out:
        raise ConnectorError(f"{NAME}: no holdings in {path.name}")
    return {"holdings": out, "identifiers": []}
