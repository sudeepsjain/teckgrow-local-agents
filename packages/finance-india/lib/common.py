"""Shared by the finance agents: shaping records for the calculators, formatting, masking helpers."""
from __future__ import annotations

import re

from tgagent.agent_api import BaseAgent

from . import instruments

RUPEES_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)(?:\s*(lakh|lakhs|lac|crore|crores|cr|k)\b)?"
                       r"|([\d,]+(?:\.\d+)?)\s*(lakh|lakhs|lac|crore|crores|cr)\b", re.IGNORECASE)
UNIT = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7, "k": 1e3}
PREFIX = {"stock": "EQ", "etf": "ETF", "fund": "MF"}
COUNT_KEYS = {"checked", "matched", "missing", "count", "transactions", "files", "holdings_count", "films"}


def lakh(x: float) -> str:
    return f"₹{x / 1e5:,.1f} lakh" if abs(x) >= 1e5 else f"₹{x:,.0f}"


def income_band(monthly: float) -> str:
    lo = int(monthly // 50_000) * 50_000
    return f"₹{lo / 1e5:g}–{(lo + 50_000) / 1e5:g} lakh a month"


def rupees_in(text: str, to_units) -> str:
    """Replace every rupee amount in text with to_units(rupees)."""
    def one(m: re.Match) -> str:
        num, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        return to_units(float(num.replace(",", "")) * UNIT.get((unit or "").lower(), 1))
    return RUPEES_RE.sub(one, text)


def shape(data: dict) -> tuple[dict, list[str]]:
    """Records from all sources -> the one picture the calculators expect."""
    holdings, dropped = instruments.reconcile(data.get("holdings", []))
    for h in holdings:
        h.setdefault("source", h.get("_source", ""))
        h.setdefault("cost", None)
    for k in ("accounts", "assets", "liabilities"):
        for r in data.get(k, []):
            r.setdefault("source", r.get("_source", ""))
    prof = next((p for p in data.get("profile", []) if isinstance(p, dict)), {})
    s = {**data, "holdings": holdings, "profile": prof}
    for k in ("accounts", "assets", "liabilities", "transactions", "sip_purchases"):
        s.setdefault(k, [])
    return s, dropped


class FinanceAgent(BaseAgent):
    explain_style = "Copy rupee amounts with their ₹ sign and 'lakh' exactly as given."

    def format_value(self, path: str, v) -> str:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            p = path.lower()
            last = p.rsplit(".", 1)[-1]
            if "pct" in p:
                return f"{v}%"
            if "months" in last:
                return f"{v} months"
            if last in COUNT_KEYS:
                return str(v)
            return lakh(v)
        return str(v)

    def leak_extra(self, text: str) -> list[str]:
        return ["exact rupee amount"] if re.search(r"₹\s?[\d,]{5,}", text) else []

    def base_vault(self, s: dict):
        from tgagent.masking import Vault
        from . import calculators as calc
        v = Vault()
        prof = s.get("profile", {})
        if prof.get("name"):
            v.token("PERSON", prof["name"])
        for p in prof.get("known_people", []):
            v.token("PERSON", p)
        if prof.get("employer"):
            v.token("ORG", prof["employer"])
        for k in ("pan", "email", "mobile", "address"):
            v.secret(prof.get(k))
        for h in calc.investments(s)["holdings"]:
            if h["kind"] in PREFIX:
                tok = v.token(PREFIX[h["kind"]], h["name"])
                if h["symbol"] != h["name"]:
                    v.aliases[h["symbol"]] = tok
        return v
