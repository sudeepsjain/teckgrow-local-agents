"""Portfolio: what you own and owe, and how it is spread.

Reads holdings (from a broker export, the CAS, or Zerodha's MCP server: whichever sources
you've added), bank and broker balances, and assets and loans you typed in. If two sources
report the same instrument, the newer one is used. For hard questions, amounts are shown
to the large model only as a share of your total investments.
"""
from __future__ import annotations

import re

from tgagent import masking
from tgagent.masking import Vault

from ..lib import calculators as calc
from ..lib.common import PREFIX, FinanceAgent, lakh, rupees_in, shape


class Agent(FinanceAgent):
    name = "Portfolio"
    data_description = "investments (shares, ETFs, mutual funds, EPF, NPS), bank and broker balances, and loans"
    intents = {
        "net_worth": "what you own minus what you owe",
        "balances": "bank and broker cash balances",
        "allocation": "split across equity, debt, cash and gold",
        "concentration": "biggest holdings and sector exposure",
        "holdings": "what you hold and what each is worth",
    }
    routing_hints = ["Questions about spending, income, SIP instalments, emergency money or goals belong to "
                     "the cashflow agent, if it is listed."]
    escalate = (r"\b(sell|buy|switch|rebalance|exit|too (much|concentrated|risky)|which (fund|stock|option)|"
                r"outlook|research|tax)\b")
    llm_instructions = (
        "The person is in India. Amounts are shown as a percentage of their total investments: keep those units "
        "and never guess rupee figures. Explain trade-offs and say what a SEBI-registered adviser should check. "
        "Don't tell the person what to buy or sell.")
    routing_tests = [("What is my net worth?", "routine"), ("What are my bank balances?", "routine"),
                     ("Should I buy more gold?", "hard")]
    examples = ["What is my net worth?", "How is my money split across equity, debt and gold?",
                "What are my biggest holdings?", "Is my portfolio too concentrated in IT?"]

    correctable = {
        "holdings": {"value": "number", "asset_class": ["equity", "debt", "gold", "cash", "mixed", "real_estate"]},
        "accounts": {"balance": "number"},
        "assets": {"value": "number"},
        "liabilities": {"value": "number"},
    }

    def view(self, data: dict) -> dict:
        s, dropped = shape(data)
        s["duplicates_ignored"] = dropped
        return s

    def snapshot(self, rows: dict, totals: dict) -> dict:
        nw = calc.net_worth(totals)
        summary = [["Net worth", lakh(nw["net_worth"])], ["Investments", lakh(nw["investments"])],
                   ["Bank and broker cash", lakh(nw["bank_balances"])], ["Loans", lakh(nw["liabilities"])]]
        if totals.get("duplicates_ignored"):
            summary.append(["Counted once", f"{len(totals['duplicates_ignored'])} holding(s) reported by two sources"])
        for a in rows["accounts"]:
            a["account_ending"] = "…" + str(a.get("account", ""))[-4:]
        return {"summary": summary, "sections": [
            {"title": "Holdings", "type": "holdings", "rows": sorted(rows["holdings"], key=lambda h: -h["value"]),
             "columns": [["name", "Name"], ["kind", "Kind"], ["units", "Units", "number"], ["value", "Value", "money"],
                         ["asset_class", "Class"], ["as_of", "As of"]]},
            {"title": "Bank and broker cash", "type": "accounts", "rows": rows["accounts"],
             "columns": [["institution", "Where"], ["account_ending", "Account"], ["balance", "Balance", "money"],
                         ["as_of", "As of"]]},
            {"title": "Assets without a statement", "type": "assets", "rows": rows["assets"],
             "columns": [["name", "Name"], ["asset_class", "Class"], ["value", "Value", "money"], ["as_of", "As of"]]},
            {"title": "Loans", "type": "liabilities", "rows": rows["liabilities"],
             "columns": [["name", "Name"], ["value", "Outstanding", "money"], ["as_of", "As of"]]},
        ]}

    def facts(self, intent: str, question: str, data: dict) -> dict:
        fn = {"net_worth": calc.net_worth, "balances": calc.balances, "allocation": calc.allocation,
              "concentration": calc.concentration, "holdings": calc.investments}.get(intent)
        out = fn(data) if fn else {"net_worth": calc.net_worth(data), "allocation": calc.allocation(data),
                                   "concentration": calc.concentration(data)}
        if data.get("duplicates_ignored"):
            out["note_duplicates_ignored"] = "; ".join(data["duplicates_ignored"][:5])
        return out

    def build_vault(self, data: dict) -> Vault:
        v = self.base_vault(data)
        total = calc.investments(data)["total"] or 1

        def pct(rupees: float) -> str:
            return f"{100 * rupees / total:.1f}% of investments"

        def restore(text: str) -> str:
            return re.sub(r"(\d+(?:\.\d+)?)% of investments",
                          lambda m: f"{m.group(0)} (≈ {lakh(float(m.group(1)) * total / 100)})", text)

        v.convert = lambda text: rupees_in(text, pct)
        v.restore = restore
        v.pct = pct
        return v

    def masked_context(self, data: dict, v: Vault, question: str) -> str:
        pct = v.pct
        inv = calc.investments(data)
        nw = calc.net_worth(data)
        alloc = calc.allocation(data)["classes"]
        prof = data.get("profile", {})
        lines = [
            "Units: amounts are shown as a percentage of PERSON_1's total investments.",
            f"PERSON_1: risk preference {prof.get('risk', 'unknown')}.",
            f"Bank and broker cash {pct(nw['bank_balances'])}; loans {pct(nw['liabilities'])}.",
            "Allocation of all assets including cash: " + ", ".join(f"{k} {c['pct']}%" for k, c in alloc.items()) + ".",
            "Holdings (share of investments):",
        ]
        for h in inv["holdings"]:
            label = v.token(PREFIX[h["kind"]], h["name"]) if h["kind"] in PREFIX else h["name"]
            gain = f", unrealised gain {100 * (h['value'] / h['cost'] - 1):.0f}%" if h.get("cost") else ""
            lines.append(f"- {label}: {h['sector']}, {h['asset_class']}, {h['pct']}%{gain}")
        return "\n".join(lines)

    def selftest(self, sample: dict) -> dict:
        data = self.view(sample)
        nw = calc.net_worth(data)
        ok = nw["investments"] > 0 and nw["bank_balances"] > 0
        checks = [{"name": "Portfolio: holdings from every sample source", "result": "pass" if ok else "fail",
                   "detail": f"Investments {lakh(nw['investments'])}, bank balances {lakh(nw['bank_balances'])}, "
                             f"net worth {lakh(nw['net_worth'])}."}]
        vault = self.build_vault(data)
        q = "Should I sell ₹5 lakh of my Infosys shares?"
        masked = masking.mask_text(q, vault)
        leaks = masking.leak_check(masked + "\n" + self.masked_context(data, vault, q), vault, self.leak_extra)
        checks.append({"name": "Portfolio: masking before anything leaves",
                       "result": "pass" if "Infosys" not in masked and not leaks else "fail",
                       "detail": f"Masked question: {masked}" + (f" Problems: {leaks}" if leaks else "")})
        return {"checks": checks, "passed": all(c["result"] != "fail" for c in checks)}
