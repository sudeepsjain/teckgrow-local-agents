"""Public facts about instruments: what kind of exposure each one is. Plain code, no model."""
from __future__ import annotations

# symbol -> (name, asset class, sector)
INSTRUMENTS = {
    "INFY": ("Infosys", "equity", "IT services"),
    "TCS": ("Tata Consultancy Services", "equity", "IT services"),
    "HDFCBANK": ("HDFC Bank", "equity", "Banking"),
    "ICICIBANK": ("ICICI Bank", "equity", "Banking"),
    "ITC": ("ITC", "equity", "FMCG"),
    "LT": ("Larsen & Toubro", "equity", "Capital goods"),
    "RELIANCE": ("Reliance Industries", "equity", "Energy"),
    "NIFTYBEES": ("Nifty 50 ETF", "equity", "Index (diversified)"),
    "GOLDBEES": ("Gold ETF", "gold", "Gold"),
    "LIQUIDBEES": ("Liquid ETF", "debt", "Liquid"),
}


def fund_class(name: str) -> tuple[str, str]:
    """Asset class and sector of a mutual fund, from its scheme name."""
    n = name.lower()
    if "liquid" in n or "overnight" in n or "money market" in n:
        return "debt", "Liquid"
    if any(w in n for w in ("debt", "duration", "gilt", "bond", "corporate", "banking and psu")):
        return "debt", "Debt"
    if "gold" in n:
        return "gold", "Gold"
    if "elss" in n or "tax saver" in n:
        return "equity", "ELSS (tax saver)"
    if "index" in n or "nifty" in n or "sensex" in n:
        return "equity", "Index (diversified)"
    return "equity", "Diversified equity"


def classify(h: dict) -> dict:
    """Fill in name, asset class and sector where a source didn't give them."""
    h = dict(h)
    if h.get("kind") == "fund":
        cls, sector = fund_class(h.get("name") or "")
    else:
        name, cls, sector = INSTRUMENTS.get(h.get("symbol", ""), (h.get("name") or h.get("symbol"), "equity", "Unknown"))
        h.setdefault("name", name)
        if h.get("name") == h.get("symbol"):
            h["name"] = name
    h.setdefault("asset_class", cls)
    h.setdefault("sector", sector)
    return h


def reconcile(holdings: list[dict]) -> tuple[list[dict], list[str]]:
    """One picture from several sources: if two sources report the same instrument (say, a broker
    export and the broker's MCP server), keep the newer one and say which was dropped."""
    best: dict[str, dict] = {}
    for h in holdings:
        key = h.get("isin") or f"{h.get('kind')}:{h.get('symbol')}"
        cur = best.get(key)
        if cur is None or (h.get("as_of") or "") > (cur.get("as_of") or ""):
            best[key] = h
    kept = list(best.values())
    dropped = [f"{h.get('name') or h.get('symbol')} from {h.get('_source', 'a source')} (older copy)"
               for h in holdings if h not in kept]
    return [classify(h) for h in kept], dropped
