"""Plain code does the maths. Every result carries its sources and dates.

Neither model computes a number the user sees: the small model explains these
results, and the large model reasons over masked versions of them.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from .categorise import ESSENTIAL

INCOME = {"salary", "interest"}
NOT_SPENDING = {"salary", "interest", "refund", "transfer_own", "investment"}


def _months(txns):
    return sorted({t["date"][:7] for t in txns})


def balances(s: dict) -> dict:
    accts = s.get("accounts", [])
    return {"accounts": [{"institution": a["institution"], "balance": a["balance"], "as_of": a["as_of"]} for a in accts],
            "total": round(sum(a["balance"] for a in accts), 2)}


def investments(s: dict) -> dict:
    rows = [{"name": h["name"], "symbol": h["symbol"], "kind": h["kind"], "value": h["value"], "cost": h["cost"],
             "asset_class": h["asset_class"], "sector": h["sector"], "as_of": h["as_of"], "source": h["source"]}
            for h in s.get("holdings", [])]
    rows += [{"name": a["name"], "symbol": a["name"], "kind": "manual", "value": a["value"], "cost": None,
              "asset_class": a["asset_class"], "sector": a["asset_class"].title(), "as_of": a["as_of"],
              "source": a["source"]} for a in s.get("assets", [])]
    total = sum(r["value"] for r in rows)
    for r in rows:
        r["pct"] = round(100 * r["value"] / total, 1) if total else 0
    rows.sort(key=lambda r: -r["value"])
    return {"holdings": rows, "total": round(total, 2)}


def net_worth(s: dict) -> dict:
    b, inv = balances(s)["total"], investments(s)["total"]
    debt = sum(l["value"] for l in s.get("liabilities", []))
    return {"bank_balances": b, "investments": inv, "liabilities": round(debt, 2),
            "net_worth": round(b + inv - debt, 2)}


def allocation(s: dict) -> dict:
    buckets = defaultdict(float)
    for r in investments(s)["holdings"]:
        if r["asset_class"] == "mixed":           # NPS: about half equity, per the statement note
            buckets["equity"] += r["value"] / 2
            buckets["debt"] += r["value"] / 2
        else:
            buckets[r["asset_class"]] += r["value"]
    buckets["cash"] += balances(s)["total"]
    total = sum(buckets.values())
    return {"total_assets": round(total, 2),
            "classes": {k: {"value": round(v, 2), "pct": round(100 * v / total, 1)} for k, v in
                        sorted(buckets.items(), key=lambda kv: -kv[1])}}


def cash_flow(s: dict) -> dict:
    txns = s.get("transactions", [])
    months = _months(txns)
    per = {m: defaultdict(float) for m in months}
    for t in txns:
        m, c, a = t["date"][:7], t.get("category", "other"), t["amount"]
        if c in INCOME and a > 0:
            per[m]["income"] += a
        elif c == "investment":
            per[m]["invested"] += -a
        elif c not in NOT_SPENDING and a < 0:
            per[m]["spending"] += -a
            if c in ESSENTIAL:
                per[m]["essential"] += -a
    rows = []
    for m in months:
        p = per[m]
        rows.append({"month": m, "income": round(p["income"], 2), "spending": round(p["spending"], 2),
                     "essential": round(p["essential"], 2), "invested": round(p["invested"], 2),
                     "left_over": round(p["income"] - p["spending"] - p["invested"], 2)})
    n = len(rows) or 1
    avg = {k: round(sum(r[k] for r in rows) / n, 2) for k in ("income", "spending", "essential", "invested", "left_over")}
    avg["savings_rate_pct"] = round(100 * (avg["invested"] + avg["left_over"]) / avg["income"], 1) if avg["income"] else 0
    return {"months": rows, "average": avg}


def spending_by_category(s: dict, month: str | None = None) -> dict:
    txns = s.get("transactions", [])
    month = month or _months(txns)[-1]
    tot = defaultdict(float)
    for t in txns:
        if t["date"].startswith(month) and t["amount"] < 0 and t.get("category") not in NOT_SPENDING:
            tot[t["category"]] += -t["amount"]
    return {"month": month, "by_category": {k: round(v, 2) for k, v in sorted(tot.items(), key=lambda kv: -kv[1])},
            "total": round(sum(tot.values()), 2)}


def emergency_fund(s: dict) -> dict:
    liquid = balances(s)["total"] + sum(h["value"] for h in s.get("holdings", []) if h["sector"] == "Liquid")
    essential = cash_flow(s)["average"]["essential"]
    target = s.get("profile", {}).get("emergency_months_target", 6)
    months = liquid / essential if essential else 0
    return {"liquid_money": round(liquid, 2), "essential_monthly": round(essential, 2),
            "months_covered": round(months, 1), "target_months": target}


def concentration(s: dict) -> dict:
    inv = investments(s)
    sectors = defaultdict(float)
    for r in inv["holdings"]:
        if r["kind"] in ("stock",):
            sectors[r["sector"]] += r["value"]
    top = inv["holdings"][0] if inv["holdings"] else None
    return {"top_holding": {"name": top["name"], "value": top["value"], "pct": top["pct"]} if top else None,
            "top_5": [{"name": r["name"], "pct": r["pct"]} for r in inv["holdings"][:5]],
            "single_stock_sectors_pct": {k: round(100 * v / inv["total"], 1) for k, v in
                                         sorted(sectors.items(), key=lambda kv: -kv[1])}}


def sip_reconcile(s: dict) -> dict:
    """Match each SIP debit in the bank against units bought in the CAS, by folio and month."""
    folio_to_code = {}
    for h in s.get("holdings", []):
        if h.get("folio"):
            folio_to_code[re.sub(r"\D", "", h["folio"].split("/")[0])] = (h["symbol"], h["name"])
    bought = {(p["code"], p["date"][:7]): p for p in s.get("sip_purchases", [])}
    rows = []
    for t in s.get("transactions", []):
        if t.get("category") != "investment":
            continue
        m = re.search(r"(\d{8,})", t["narration"])
        code, name = folio_to_code.get(m.group(1), (None, None)) if m else (None, None)
        p = bought.get((code, t["date"][:7]))
        rows.append({"date": t["date"], "fund": name or "unknown fund", "amount": -t["amount"],
                     "status": "matched" if p and abs(p["amount"] + t["amount"]) < 1 else "debited, no units in CAS"})
    gaps = [r for r in rows if r["status"] != "matched"]
    return {"checked": len(rows), "matched": len(rows) - len(gaps), "gaps": gaps}


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def goal_check(s: dict, goal_id: str | None = None, today: date | None = None) -> dict:
    today = today or date.today()
    goals = s.get("profile", {}).get("goals", [])
    g = next((x for x in goals if x["id"] == goal_id), goals[0] if goals else None)
    if not g:
        return {"error": "no goals in profile"}
    due = date.fromisoformat(g["due"])
    months_left = months_between(today, due)
    cf = cash_flow(s)["average"]
    liquid = sum(h["value"] for h in s.get("holdings", []) if h["sector"] == "Liquid")
    short_debt = sum(h["value"] for h in s.get("holdings", []) if h["sector"] == "Debt")
    top = investments(s)["holdings"][0]
    saved_by_due = max(cf["left_over"], 0) * months_left
    available = saved_by_due + liquid + short_debt
    return {
        "goal": g["name"], "amount": g["amount"], "due": g["due"], "months_left": months_left,
        "monthly_income": cf["income"], "monthly_left_over": cf["left_over"],
        "left_over_by_due_no_returns": round(saved_by_due, 2),
        "liquid_fund": round(liquid, 2), "short_debt_fund": round(short_debt, 2),
        "available_by_due_no_returns": round(available, 2),
        "shortfall_no_returns": round(max(g["amount"] - available, 0), 2),
        "top_holding": top["name"], "top_holding_value": top["value"],
        "half_top_holding_value": round(top["value"] / 2, 2),
    }


def snapshot(s: dict) -> dict:
    return {"net_worth": net_worth(s), "allocation": allocation(s), "cash_flow": cash_flow(s)["average"],
            "emergency_fund": emergency_fund(s), "concentration": concentration(s)}


INTENTS = {
    "net_worth": net_worth, "balances": balances, "allocation": allocation, "cash_flow": cash_flow,
    "spending": spending_by_category, "emergency_fund": emergency_fund, "concentration": concentration,
    "holdings": investments, "sip_check": sip_reconcile, "goal": goal_check, "general": snapshot,
}
