"""Zerodha Kite, through Zerodha's official MCP server (https://mcp.kite.trade/mcp).

Read-only by construction: the manifest allows only `portfolio` with mode=holdings or
mode=margins and `mutual_funds` with mode=holdings. The core refuses every other tool and
mode, including `orders` (place, modify, cancel), GTT and alerts, before any request is sent.
You log in on Kite's own page; this tool never sees your Kite password.

Field names follow the server's responses (gokiteconnect v4): holdings come paginated as
{"data": [...], "pagination": {...}}; mutual fund holdings as a plain list; margins as
{"equity": {"net": ..., "available": {...}}}.
"""
from __future__ import annotations

import re
from datetime import date

INSTITUTION = "Zerodha (Kite MCP)"
MAX_PAGES = 20


def _rows(page) -> list:
    if isinstance(page, list):
        return page
    if isinstance(page, dict):
        for k in ("data", "holdings", "result"):
            if isinstance(page.get(k), list):
                return page[k]
    raise ValueError("unexpected reply shape from the Kite MCP server")


def _date(s) -> str:
    s = str(s or "")
    if m := re.match(r"(\d{4}-\d{2}-\d{2})", s):
        return m.group(1)
    if m := re.match(r"(\d{2})-(\d{2})-(\d{4})", s):
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return date.today().isoformat()


def _f(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _text(x, n: int = 120) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()[:n]


async def fetch(call, report) -> dict:
    today = date.today().isoformat()
    holdings, identifiers = [], []

    report("Reading your Kite holdings…", None)
    start = 0
    for _ in range(MAX_PAGES):
        page = await call("portfolio", {"mode": "holdings", "type": "full", "from": start, "limit": 500})
        rows = _rows(page)
        for h in rows:
            sym = _text(h.get("tradingsymbol"), 40)
            units = _f(h.get("quantity")) + _f(h.get("t1_quantity"))
            if not sym or units <= 0:
                continue
            last, avg = _f(h.get("last_price")), _f(h.get("average_price"))
            holdings.append({
                "institution": INSTITUTION, "kind": "etf" if sym.endswith("BEES") else "stock",
                "symbol": sym, "name": sym, "isin": _text(h.get("isin"), 20), "exchange": _text(h.get("exchange"), 10),
                "units": units, "price": last, "value": round(units * last, 2), "cost": round(units * avg, 2),
                "as_of": today,
            })
        pg = page.get("pagination", {}) if isinstance(page, dict) else {}
        if not pg.get("has_more"):
            break
        start += int(pg.get("returned") or len(rows) or 500)

    report("Reading your mutual fund holdings on Kite…", None)
    for h in _rows(await call("mutual_funds", {"mode": "holdings"})):
        units, last = _f(h.get("quantity")), _f(h.get("last_price"))
        if units <= 0:
            continue
        folio = _text(h.get("folio"), 30)
        if folio:
            identifiers.append(folio.split("/")[0].strip())
        holdings.append({
            "institution": INSTITUTION, "kind": "fund", "symbol": _text(h.get("tradingsymbol"), 20),
            "isin": _text(h.get("tradingsymbol"), 20), "name": _text(h.get("fund")), "folio": folio,
            "units": units, "price": last, "value": round(units * last, 2),
            "cost": round(units * _f(h.get("average_price")), 2), "as_of": _date(h.get("last_price_date")),
        })

    report("Reading your Kite funds balance…", None)
    margins = await call("portfolio", {"mode": "margins"})
    equity = (margins or {}).get("equity") or {}
    accounts = []
    if equity:
        accounts.append({"institution": "Zerodha funds (equity, net)", "balance": round(_f(equity.get("net")), 2),
                         "as_of": today})
    return {"holdings": holdings, "accounts": accounts, "identifiers": identifiers}
