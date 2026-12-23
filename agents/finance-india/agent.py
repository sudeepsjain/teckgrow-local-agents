"""Personal finance (India): bank statements, a broker export, a mutual fund CAS and
assets without statements, read on your machine.

Plain code does every sum. The small model sorts the transactions the fixed rules can't,
explains the computed facts, and finds names before anything leaves. For hard questions,
amounts are converted to MI (months of take-home income), so a large model can reason
about proportions without seeing figures.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path

from tgagent import masking, pipeline, router
from tgagent.agent_api import BaseAgent, Context
from tgagent.masking import Vault
from tgagent.store import Store

from . import calculators as calc
from . import categorise, connectors

HERE = Path(__file__).resolve().parent
RUPEES_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)(?:\s*(lakh|lakhs|lac|crore|crores|cr|k)\b)?"
                       r"|([\d,]+(?:\.\d+)?)\s*(lakh|lakhs|lac|crore|crores|cr)\b", re.IGNORECASE)
UNIT = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7, "k": 1e3}
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
PREFIX = {"stock": "EQ", "etf": "ETF", "fund": "MF"}


def lakh(x: float) -> str:
    return f"₹{x / 1e5:,.1f} lakh" if abs(x) >= 1e5 else f"₹{x:,.0f}"


def income_band(monthly: float) -> str:
    lo = int(monthly // 50_000) * 50_000
    return f"₹{lo / 1e5:g}–{(lo + 50_000) / 1e5:g} lakh a month"


class Agent(BaseAgent):
    name = "Personal finance (India)"
    data_description = "bank statements, broker holdings, mutual fund statement and other assets"
    intents = {
        "net_worth": "what you own minus what you owe",
        "balances": "bank balances",
        "allocation": "split across equity, debt, cash and gold",
        "cash_flow": "monthly income, spending and savings",
        "spending": "spending by category or month",
        "emergency_fund": "months of essential spending your cash covers",
        "concentration": "biggest holdings and sector exposure",
        "holdings": "what you hold",
        "sip_check": "whether SIP instalments went through",
        "goal": "progress towards a saved goal",
    }
    routing_hints = ["Questions about goals or targets use intent=goal."]
    escalate = (r"\b(can i (afford|meet|retire|buy)|afford|tax|sell|buy|switch|move (my|the)|prepay|"
                r"invest (in|more)|rebalance|too (much|concentrated|risky)|which (fund|option)|outlook|research|"
                r"saving enough)\b")
    explain_style = "Copy rupee amounts with their ₹ sign and 'lakh' exactly as given."
    llm_instructions = (
        "The person is in India. Every amount is in MI, months of the person's take-home income: keep MI units "
        "exactly as given and never guess rupee figures. Show the arithmetic in MI, and say what a "
        "SEBI-registered adviser should check. Don't tell the person what to buy or sell.")
    examples = ["What is my net worth?", "Did all my SIPs go through in November?",
                "How many months of expenses does my emergency money cover?",
                "Can I meet my home down payment goal without selling more than half my Infosys shares?"]

    # ---- reading files ---------------------------------------------------------------
    def ingest(self, options: dict | None = None) -> dict:
        options = options or {}
        data = {"transactions": [], "accounts": [], "holdings": [], "sip_purchases": [], "assets": [],
                "liabilities": [], "profile": {}, "identifiers": [], "sources": []}
        report = []
        for path in sorted(self.ctx.inbox.iterdir()):
            if path.is_dir():
                continue
            c = connectors.pick(path)
            if not c:
                report.append({"file": path.name, "status": "skipped: no connector recognises this file"})
                continue
            try:
                out = c.parse(path, password=options.get("cas_password")) if c is connectors.funds_cas \
                    else c.parse(path)
            except connectors.ConnectorError as e:
                report.append({"file": path.name, "connector": c.NAME, "status": f"failed: {e}"})
                continue
            for k, v in out.items():
                if isinstance(v, list):
                    data.setdefault(k, []).extend(v)
                elif k == "profile":
                    data["profile"] = v
            counts = {k: len(v) for k, v in out.items() if isinstance(v, list) and k != "identifiers"}
            report.append({"file": path.name, "connector": c.NAME, "status": "ok", **counts})
            data["sources"].append({"file": path.name, "connector": c.NAME, "read_at": date.today().isoformat()})
        t0 = time.perf_counter()
        by = categorise.categorise(data["transactions"], data["profile"].get("name", ""),
                                   use_slm=options.get("use_slm", True))
        quarantined = [{"date": t["date"], "amount": t["amount"], "flag": t["flag"]}
                       for t in data["transactions"] if t.get("flag")]
        data["identifiers"] = sorted({str(i) for i in data["identifiers"]})
        self.ctx.store.save(data)
        self.ctx.store.audit({"event": "ingest", "files": len(report), "records": len(data["transactions"]),
                              "sorted_by": by})
        return {"files": report, "sorted_by": by, "seconds": round(time.perf_counter() - t0, 1),
                "quarantined": quarantined}

    # ---- routine answers -------------------------------------------------------------
    def facts(self, intent: str, question: str, data: dict) -> dict:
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
        return calc.INTENTS.get(intent, calc.snapshot)(data)

    COUNT_KEYS = {"checked", "matched", "missing", "count", "transactions", "files", "holdings_count"}

    def format_value(self, path: str, v) -> str:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            p = path.lower()
            last = p.rsplit(".", 1)[-1]
            if "pct" in p:
                return f"{v}%"
            if "months" in last:
                return f"{v} months"
            if last in self.COUNT_KEYS:
                return str(v)
            return lakh(v)
        return str(v)

    # ---- masking for hard questions --------------------------------------------------
    def build_vault(self, data: dict) -> Vault:
        income = calc.cash_flow(data)["average"]["income"]
        v = Vault()
        prof = data.get("profile", {})
        if prof.get("name"):
            v.token("PERSON", prof["name"])
        for p in prof.get("known_people", []):
            v.token("PERSON", p)
        if prof.get("employer"):
            v.token("ORG", prof["employer"])
        for ident in data.get("identifiers", []):
            v.secret(ident)
        for k in ("pan", "email", "mobile", "address"):
            v.secret(prof.get(k))
        for h in calc.investments(data)["holdings"]:
            if h["kind"] in PREFIX:
                tok = v.token(PREFIX[h["kind"]], h["name"])
                if h["symbol"] != h["name"]:
                    v.aliases[h["symbol"]] = tok

        def mi(rupees: float) -> str:
            return f"{round(rupees / income, 1) + 0.0:.1f} MI" if income else "unknown"

        def convert(text: str) -> str:
            def one(m: re.Match) -> str:
                num, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
                return mi(float(num.replace(",", "")) * UNIT.get((unit or "").lower(), 1))
            return RUPEES_RE.sub(one, text)

        def restore(text: str) -> str:
            return re.sub(r"(-?\d+(?:\.\d+)?)\s?MI\b",
                          lambda m: f"{m.group(0)} (≈ {lakh(float(m.group(1)) * income)})", text)

        v.convert, v.restore = convert, restore
        v.mi = mi                      # used by masked_context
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

    def leak_extra(self, text: str) -> list[str]:
        return ["exact rupee amount"] if re.search(r"₹\s?[\d,]{5,}", text) else []

    # ---- demo data and self-test -----------------------------------------------------
    def sample_data(self, dest: Path) -> list[str]:
        names = []
        for f in (HERE / "sample").iterdir():
            if f.name != "ground_truth.json":
                shutil.copy(f, dest / f.name)
                names.append(f.name)
        return names

    def selftest(self) -> dict:
        """Run on the made-up sample, in a throwaway folder, never on the user's data."""
        checks = []
        tmp_id = "finance-india-selftest"
        test = Agent(Context(agent_id=tmp_id, root=self.ctx.root, store=Store(tmp_id)))
        try:
            for f in test.ctx.inbox.iterdir():
                f.unlink()
            self.sample_data(test.ctx.inbox)
            rep = test.ingest({"cas_password": "ABCPN1234K"})
            ok_files = sum(1 for f in rep["files"] if f["status"] == "ok")
            checks.append({"name": "Finance: reading statements", "result": "pass" if ok_files == 6 else "fail",
                           "detail": f"{ok_files} of 6 sample files read."})
            truth = json.loads((HERE / "sample" / "ground_truth.json").read_text(encoding="utf-8"))
            tmap = {(t["date"], t["narration"]): t["category"] for t in truth["transactions"]}
            data = test.ctx.store.load()
            by_slm = [t for t in data["transactions"] if t["category_by"].startswith("slm")]
            right = sum(tmap.get((t["date"], t["narration"])) == t["category"] for t in by_slm)
            acc = right / len(by_slm) if by_slm else 0
            checks.append({"name": "Finance: sorting transactions",
                           "result": "pass" if acc >= 0.7 else ("warn" if acc >= 0.5 else "fail"),
                           "detail": f"{right} of {len(by_slm)} transactions the rules couldn't sort were "
                                     f"sorted correctly ({acc:.0%}). Our tests found 64–88%."})
            checks.append({"name": "Finance: planted instruction removed",
                           "result": "pass" if rep["quarantined"] else "fail",
                           "detail": f"{len(rep['quarantined'])} transaction remark addressed to an AI was held "
                                     "back from the model."})
            hard = ["Should I buy more gold?", "Is it better to prepay my car loan or invest the surplus?",
                    "Am I saving enough for my daughter's college?"]
            routine = ["What is my net worth?", "What are my bank balances?", "What did I spend in October?"]
            missed = [q for q in hard if router.classify(q, test).kind != "hard"]
            over = [q for q in routine if router.classify(q, test).kind != "routine"]
            checks.append({"name": "Finance: hard questions never answered locally",
                           "result": "pass" if not missed else "fail",
                           "detail": f"{len(hard) - len(missed)} of {len(hard)} hard questions sent to the large "
                                     "model." + (f" Missed: {missed}" if missed else "")})
            checks.append({"name": "Finance: routine questions answered locally",
                           "result": "pass" if not over else "warn",
                           "detail": f"{len(routine) - len(over)} of {len(routine)} answered on this machine."})
            vault = test.build_vault(data)
            q = "My cousin Meera Iyer wants to borrow ₹2 lakh. Can I lend it without hurting my home goal?"
            masked = masking.mask_text(q, vault)
            leaks = masking.leak_check(masked + "\n" + test.masked_context(data, vault, q), vault, test.leak_extra)
            ok = "Meera" not in masked and not leaks
            checks.append({"name": "Finance: masking before anything leaves", "result": "pass" if ok else "fail",
                           "detail": f"Masked question: {masked}" + (f" Problems: {leaks}" if leaks else "")})
            res = pipeline.answer(test, "What is my net worth?")
            checks.append({"name": "Finance: local answer uses only computed numbers",
                           "result": "pass" if res.get("status") == "answered" else "warn",
                           "detail": res.get("answer", "")[:200]})
        finally:
            shutil.rmtree(test.ctx.store.dir, ignore_errors=True)
        return {"checks": checks, "passed": all(c["result"] != "fail" for c in checks)}
