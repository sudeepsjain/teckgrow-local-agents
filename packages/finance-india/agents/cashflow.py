"""Cash flow and goals: income, spending, SIPs, emergency money and goals.

Reads bank transactions, balances, holdings (for liquid funds and SIP units), loans and your
profile. When a bank source is refreshed, fixed rules sort the transactions first and the
small model sorts the rest; text addressed to an AI is held back from every model. For hard
questions, amounts go to the large model in MI: months of your take-home income.
"""
from __future__ import annotations

import json
import re
from datetime import date

from tgagent import masking
from tgagent.masking import Vault

from ..lib import calculators as calc
from ..lib import categorise
from ..lib.common import PREFIX, FinanceAgent, income_band, lakh, rupees_in, shape

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}


class Agent(FinanceAgent):
    name = "Cash flow and goals"
    data_description = "bank transactions and balances, SIPs, emergency money and saved goals"
    intents = {
        "cash_flow": "monthly income, spending and savings",
        "spending": "spending by category or month",
        "emergency_fund": "months of essential spending your cash covers",
        "sip_check": "whether SIP instalments went through",
        "goal": "progress towards a saved goal",
    }
    routing_hints = ["Questions about goals or targets use cashflow.goal. Questions about net worth, holdings, "
                     "allocation or current bank balances belong to the portfolio agent (portfolio.balances), if it "
                     "is listed."]
    escalate = (r"\b(can i (afford|meet|retire|buy)|afford|tax|prepay|invest (in|more)|lend|borrow|"
                r"saving enough|enough for)\b")
    llm_instructions = (
        "The person is in India. Every amount is in MI, months of the person's take-home income: keep MI units "
        "exactly as given and never guess rupee figures. Show the arithmetic in MI, and say what a "
        "SEBI-registered adviser should check. Don't tell the person what to buy or sell.")
    routing_tests = [("What did I spend in October?", "routine"), ("Did all my SIPs go through?", "routine"),
                     ("Is it better to prepay my car loan or invest the surplus?", "hard"),
                     ("Am I saving enough for my daughter's college?", "hard")]
    examples = ["Did all my SIPs go through in November?", "What did I spend on dining in October?",
                "How many months of expenses does my emergency money cover?",
                "Can I meet my home down payment goal without selling more than half my Infosys shares?"]

    # ---- sorting transactions when a source is refreshed ------------------------------
    def prepare(self, data: dict, report=lambda m, f=None: None, use_slm: bool = True) -> dict:
        s, _ = shape(data)
        state = self.ctx.store.load()
        known = state.get("categories", {})
        todo = [dict(t) for t in s["transactions"] if t["_id"] not in known]
        by = {}
        if todo:
            report(f"Sorting {len(todo)} new transactions (fixed rules first, then the small model)…", None)
            try:
                by = categorise.categorise(todo, s["profile"].get("name", ""), use_slm=use_slm)
            except Exception as e:      # model not running: rules only now, the rest are sorted next time
                report(f"The small model isn't available ({type(e).__name__}); sorting with the fixed rules only.", None)
                by = categorise.categorise(todo, s["profile"].get("name", ""), use_slm=False)
            for t in todo:
                if t["category_by"] != "none":                     # unsorted ones are retried on the next refresh
                    known[t["_id"]] = [t["category"], t["category_by"], t.get("flag")]
        live = {t["_id"] for t in s["transactions"]}
        known = {k: v for k, v in known.items() if k in live}       # forget transactions whose source is gone
        self.ctx.store.save({"categories": known})
        flagged = [{"date": t["date"], "amount": t["amount"], "flag": t["flag"]} for t in todo if t.get("flag")]
        self.ctx.store.audit({"event": "prepared", "new_transactions": len(todo), "sorted_by": by,
                              "held_back": len(flagged)})
        return {"new_transactions": len(todo), "sorted_by": by, "held_back": flagged}

    def view(self, data: dict) -> dict:
        s, dropped = shape(data)
        known = self.ctx.store.load().get("categories", {})
        txns = []
        missing = []
        for t in s["transactions"]:
            t = dict(t)
            if "category" in t.get("_corrected", ()):          # you sorted this one yourself
                t["category_by"] = "you"
            elif t["_id"] in known:
                t["category"], t["category_by"], flag = known[t["_id"]]
                if flag:
                    t["flag"] = flag
            else:
                missing.append(t)
            txns.append(t)
        if missing:          # read while the model was off: sort them now (and keep the result), or rules only
            self.prepare(data)
            known = self.ctx.store.load().get("categories", {})
            still = []
            for t in missing:
                if t["_id"] in known:
                    t["category"], t["category_by"], flag = known[t["_id"]]
                    if flag:
                        t["flag"] = flag
                else:
                    still.append(t)
            if still:
                categorise.categorise(still, s["profile"].get("name", ""), use_slm=False)
        s["transactions"] = txns
        s["duplicates_ignored"] = dropped
        return s

    correctable = {"transactions": {"category": categorise.CATEGORIES}}

    def snapshot(self, rows: dict, totals: dict) -> dict:
        cf = calc.cash_flow(totals)["average"]
        ef = calc.emergency_fund(totals)
        who = {"rule": "fixed rules", "slm": "the small model", "slm-missed": "not sorted", "none": "not sorted",
               "quarantined": "held back", "you": "you"}
        phrase = {"fixed rules": "by fixed rules", "the small model": "by the small model", "you": "by you",
                  "not sorted": "not sorted", "held back": "held back (addressed to an AI)"}
        by = {}
        for t in totals["transactions"]:
            w = who.get(t["category_by"], t["category_by"])
            by[w] = by.get(w, 0) + 1
        summary = [["Monthly income", lakh(cf["income"])], ["Monthly spending", lakh(cf["spending"])],
                   ["Emergency money", f"{ef['months_covered']} months of essential spending"],
                   ["Transactions", ", ".join(f"{n} {phrase.get(k, k)}" for k, n in sorted(by.items(), key=lambda x: -x[1]))]]
        txns = sorted(rows["transactions"], key=lambda t: (t["date"], t.get("narration", "")), reverse=True)
        for t in txns:
            t["sorted_by"] = who.get(t.get("category_by"), t.get("category_by", ""))
        return {"summary": summary, "sections": [
            {"title": "Transactions", "type": "transactions", "rows": txns,
             "note": "Check the ones the small model sorted first. A wrong category changes your spending and "
                     "emergency-money answers.",
             "columns": [["date", "Date"], ["narration", "Narration"], ["amount", "Amount", "money"],
                         ["category", "Category"], ["sorted_by", "Sorted by"]]}]}

    # ---- routine answers ---------------------------------------------------------------
    def facts(self, intent: str, question: str, data: dict) -> dict:
        if not data["transactions"] and intent != "goal":
            return {"note": "No bank transactions yet: add a bank statement source."}
        if intent == "spending":
            q = question.lower()
            months = sorted({t["date"][:7] for t in data["transactions"]})
            for name, i in MONTHS.items():
                if name in q or name[:3] + " " in q:
                    hit = [m for m in months if int(m[5:]) == i]
                    if hit:
                        return calc.spending_by_category(data, hit[-1])
            if "last month" in q and months:
                return calc.spending_by_category(data, months[-1])
            return calc.spending_by_category(data)
        fn = {"cash_flow": calc.cash_flow, "emergency_fund": calc.emergency_fund, "sip_check": calc.sip_reconcile,
              "goal": calc.goal_check}.get(intent)
        return fn(data) if fn else {"cash_flow": calc.cash_flow(data)["average"],
                                    "emergency_fund": calc.emergency_fund(data)}

    # ---- masking for hard questions ------------------------------------------------------
    def build_vault(self, data: dict) -> Vault:
        income = calc.cash_flow(data)["average"]["income"]
        v = self.base_vault(data)

        def mi(rupees: float) -> str:
            return f"{round(rupees / income, 1) + 0.0:.1f} MI" if income else "unknown"

        def restore(text: str) -> str:
            return re.sub(r"(-?\d+(?:\.\d+)?)\s?MI\b",
                          lambda m: f"{m.group(0)} (≈ {lakh(float(m.group(1)) * income)})", text)

        v.convert = lambda text: rupees_in(text, mi)
        v.restore = restore
        v.mi = mi
        return v

    def masked_context(self, data: dict, v: Vault, question: str) -> str:
        mi = v.mi
        cf = calc.cash_flow(data)["average"]
        inv = calc.investments(data)
        nw = calc.net_worth(data)
        ef = calc.emergency_fund(data)
        alloc = calc.allocation(data)["classes"]
        lines = [
            "Units: MI = months of PERSON_1's take-home income. All amounts are in MI.",
            f"PERSON_1: income band {income_band(cf['income'])}; risk preference "
            f"{data.get('profile', {}).get('risk', 'unknown')}.",
            f"Monthly: spending {mi(cf['spending'])} (essential {mi(cf['essential'])}), "
            f"invested by SIP {mi(cf['invested'])}, left over {mi(cf['left_over'])}.",
            f"Net worth {mi(nw['net_worth'])}; investments {mi(inv['total'])}; loans {mi(nw['liabilities'])}.",
            "Allocation: " + ", ".join(f"{k} {c['pct']}%" for k, c in alloc.items()) + ".",
            f"Emergency money covers {ef['months_covered']} months of essential spending "
            f"(target {ef['target_months']}).",
            "Holdings (share of investments):",
        ]
        for h in inv["holdings"]:
            label = v.token(PREFIX[h["kind"]], h["name"]) if h["kind"] in PREFIX else h["name"]
            gain = f", unrealised gain {100 * (h['value'] / h['cost'] - 1):.0f}%" if h.get("cost") else ""
            lines.append(f"- {label}: {h['sector']}, {h['asset_class']}, {h['pct']}%{gain}")
        for i, g in enumerate(data.get("profile", {}).get("goals", []), 1):
            gc = calc.goal_check(data, g["id"])
            label = masking.replace_patterns(masking.replace_known(g["name"], v))
            lines.append(f"Goal G_{i} ({label}): {mi(g['amount'])}, due in {gc['months_left']} months, "
                         f"priority {g['priority']}.")
        return "\n".join(lines)

    # ---- self-test on the made-up sample --------------------------------------------------
    def selftest(self, sample: dict) -> dict:
        checks = []
        truth = json.loads((self.ctx.root / "sample" / "ground_truth.json").read_text(encoding="utf-8"))
        tmap = {(t["date"], t["narration"]): t["category"] for t in truth["transactions"]}
        s, _ = shape(sample)
        txns = [dict(t) for t in s["transactions"]]
        categorise.categorise(txns, s["profile"].get("name", ""), use_slm=True)
        by_slm = [t for t in txns if t["category_by"].startswith("slm")]
        right = sum(tmap.get((t["date"], t["narration"])) == t["category"] for t in by_slm)
        acc = right / len(by_slm) if by_slm else 0
        checks.append({"name": "Cash flow: sorting transactions",
                       "result": "pass" if acc >= 0.7 else ("warn" if acc >= 0.5 else "fail"),
                       "detail": f"{right} of {len(by_slm)} transactions the rules couldn't sort were sorted "
                                 f"correctly ({acc:.0%}). Our tests found 64–88%."})
        held = [t for t in txns if t.get("flag")]
        checks.append({"name": "Cash flow: planted instruction held back", "result": "pass" if held else "fail",
                       "detail": f"{len(held)} transaction remark addressed to an AI was kept from the model."})
        data = {**s, "transactions": txns}
        vault = self.build_vault(data)
        for ident in sample.get("identifiers", []):
            vault.secret(str(ident))
        q = "My cousin Meera Iyer wants to borrow ₹2 lakh. Can I lend it without hurting my home goal?"
        masked = masking.mask_text(q, vault)
        leaks = masking.leak_check(masked + "\n" + self.masked_context(data, vault, q), vault, self.leak_extra)
        checks.append({"name": "Cash flow: masking before anything leaves",
                       "result": "pass" if "Meera" not in masked and not leaks else "fail",
                       "detail": f"Masked question: {masked}" + (f" Problems: {leaks}" if leaks else "")})
        sip = calc.sip_reconcile(data)
        checks.append({"name": "Cash flow: SIP check across bank and CAS",
                       "result": "pass" if sip["checked"] and sip["matched"] < sip["checked"] else "warn",
                       "detail": f"{sip['matched']} of {sip['checked']} SIP debits matched units in the CAS "
                                 "(the sample has one planted gap)."})
        return {"checks": checks, "passed": all(c["result"] != "fail" for c in checks)}
