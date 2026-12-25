"""The orchestrator's answer() pipeline, shared by every agent.

    route = router.classify(question, agents)   # on the device: which agent, which topic, routine or hard
    data = records.load(agent.needs)            # only the record types that agent declared, from live consents
    facts = agent.facts(route.intent)           # plain code does the maths; provenance is added to the facts
    if route is a request to act:               # sources are read-only: say so plainly
        return "That is outside the authority you gave me..."
    if route is routine:
        draft = slm.explain(facts)              # every number checked against the facts
    else:
        masked = mask(question, context)        # rules first, then the small model
        if leak_check(masked) finds anything:   # stop: nothing is sent
            ...
        save the exact payload; the chat sends it when sending is on, the CLI asks first
    send(): names restored on the device, and every number in the large model's answer checked against
    the masked facts it was given (or simple arithmetic on them); numbers that can't be checked are marked.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from . import authority, connections, corrections, llm, masking, packages, records, router, slm, snapshot

EXPLAIN_SYSTEM = (
    "You explain a person's own data to them in plain English. Use only the facts given. Copy every number "
    "exactly as it appears in the facts, with its units; never calculate, round or invent a number. Answer in "
    "2 to 4 short sentences, addressed as 'you'. Mention the date the data is as of if one is given. No advice."
)
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

PENDING: dict[str, dict] = {}     # hard questions prepared for sending: id -> {vault, file}


def flatten(obj, fmt, prefix: str = "") -> list[str]:
    """Nested facts -> 'path: formatted value' lines the small model can copy from.
    fmt(path, value) gets the full dotted path, so an agent can format by context."""
    lines = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}{k}"
            if isinstance(v, (dict, list)):
                lines += flatten(v, fmt, path + ".")
            else:
                lines.append(f"{path}: {fmt(path, v)}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:25]):
            if isinstance(v, dict):
                lines.append(f"{prefix.rstrip('.')}[{i}]: " + ", ".join(
                    f"{k}={fmt(prefix + k, x)}" for k, x in v.items() if not isinstance(x, (dict, list))))
            else:
                lines.append(f"{prefix.rstrip('.')}[{i}]: {v}")
    return lines


def _norm(n: str) -> str:
    n = n.replace(",", "").rstrip(".")
    return n[:-2] if n.endswith(".0") else n


def verify_numbers(answer: str, facts_text: str, question: str = "") -> list[str]:
    """Every number in an explanation must come from the computed facts (or the question)."""
    allowed = {_norm(x) for x in NUM_RE.findall(facts_text + " " + question)}
    bad = []
    for x in NUM_RE.findall(answer):
        n = _norm(x)
        if n in allowed or re.fullmatch(r"(19|20)\d\d", n) or (n.isdigit() and int(n) <= 12):
            continue
        bad.append(x)
    return bad


def data_dates(prov: dict) -> str:
    """How fresh each kind of data is, by month only: a full date looks like an account number to the
    leak check, and the large model doesn't need the day."""
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return "; ".join(sorted({f"{', '.join(t for t in x['types'] if t != 'identifiers')} as of "
                             f"{months[int(x['as_of'][5:7]) - 1]} {x['as_of'][:4]}"
                             for x in prov["sources"] if re.match(r"\d{4}-\d\d", x.get("as_of") or "")}))


def ready_agents() -> list:
    """Agents with at least one record they need, from a source whose consent is live."""
    conns = connections.live()
    out = []
    for aid, meta in packages.agents_meta().items():
        have = set()
        for c in conns:
            have |= {t for t, n in records.counts(c["id"]).items() if n}
        if have & (set(meta["needs"]) - {"identifiers", "profile"}):
            out.append(packages.load_agent(aid))
    return out


def agent_data(agent) -> tuple[dict, dict]:
    """The records the agent declared (and nothing else), its derived view, and their provenance."""
    conns = connections.live()
    raw = records.load(agent.needs, conns)
    providers = _providers(agent.needs)
    prov = records.provenance(raw, agent.needs, [c for c in conns if c["connector"] in providers],
                              stale_days=agent.stale_days)
    prov["expired"] = [authority.expired_consent(c["label"], c["consent"]["expires"])
                       for c in connections.all_connections()
                       if c["connector"] in providers and not connections.consent_live(c)]
    return agent.view(raw), prov


def raw_records(agent) -> dict:
    """The agent's records as the sources gave them, before your corrections (for the snapshot fingerprint)."""
    return records.load(agent.needs, connections.live(), corrected=False)


def snapshot_view(agent_id: str) -> dict:
    """What an agent sees, for you to check, correct and confirm."""
    agent = packages.load_agent(agent_id)
    conns = connections.live()
    rows = agent.view(records.load(agent.needs, conns, include_excluded=True))
    totals = agent.view(records.load(agent.needs, conns))
    snap = agent.snapshot(rows, totals)
    sections = []
    for sec in snap.get("sections", []):
        cols = [c[0] for c in sec["columns"]]
        sections.append({**sec, "editable": agent.correctable.get(sec["type"], {}), "rows": [
            {"id": r["_id"], "cells": {k: r.get(k) for k in cols}, "source": r.get("_source", ""),
             "corrected": r.get("_corrected", []), "excluded": bool(r.get("_excluded"))}
            for r in sec["rows"] if isinstance(r, dict) and "_id" in r]})
    return {"agent": agent_id, "agent_name": agent.name, "summary": snap.get("summary", []), "sections": sections,
            "status": snapshot.status(agent_id, raw_records(agent))}


def confirm_snapshot(agent_id: str) -> dict:
    agent = packages.load_agent(agent_id)
    return snapshot.confirm(agent_id, raw_records(agent))


def _providers(types: list[str]) -> set[str]:
    return {cid for cid, m in packages.connectors().items() if set(m["provides"]) & set(types)}


def _all_identifiers() -> list[str]:
    """Identifiers every source reported (account numbers, PAN...), for masking whichever agent answers."""
    ids = records.load(["identifiers"], connections.live())["identifiers"]
    return sorted({str(i) for i in ids if i})


def provenance_lines(prov: dict) -> list[str]:
    """Warnings the explanation must mention. Which sources were used is shown next to every answer
    by the interface, not left to the small model, which tends to credit the wrong source."""
    lines = [f"warning_old_data: {s}" for s in prov["stale"]]
    lines += [f"warning_consent_ended: {e}" for e in prov.get("expired", [])]
    lines += [f"warning_missing: no {t} from any source" for t in prov["missing"]]
    lines += [f"warning_broken_source: {b} failed at its last refresh" for b in prov["broken"]]
    return lines


def answer(question: str, agent_id: str | None = None, use_rules: bool = True) -> dict:
    t0 = time.perf_counter()
    # route across every installed agent, so a question about data you haven't connected yet goes to
    # the agent that would hold it (and says so) instead of the closest agent that has data
    agents = [packages.load_agent(a) for a in packages.agents_meta()]
    if agent_id:
        agents = [a for a in agents if a.ctx.agent_id == agent_id]
    if not agents:
        raise ValueError("No agent to ask: install a package first.")
    route = router.classify(question, agents, use_rules=use_rules)
    agent = next(a for a in agents if a.ctx.agent_id == route.agent)
    out: dict = {"question": question, "route": route.to_dict(), "agent": agent.ctx.agent_id,
                 "agent_name": agent.name}
    if route.kind == "action":
        out.update(status="refused", answer=authority.refuse_action(), seconds=round(time.perf_counter() - t0, 1))
        return out
    if agent.ctx.agent_id not in {a.ctx.agent_id for a in ready_agents()}:
        kinds = ", ".join(t for t in agent.needs if t not in ("identifiers", "profile"))
        out.update(status="no_data", seconds=round(time.perf_counter() - t0, 1),
                   answer=f"This is a question for the {agent.name} agent, which has no data yet. Add a source "
                          f"that brings in {kinds}, or try its sample data, then ask again.")
        return out
    data, prov = agent_data(agent)
    out["provenance"] = prov
    snap = snapshot.status(agent.ctx.agent_id, raw_records(agent))
    out["snapshot"] = snap

    if route.kind == "routine":
        facts = agent.facts(route.intent, question, data)
        facts_text = "\n".join(flatten(facts, agent.format_value) + provenance_lines(prov))
        system = EXPLAIN_SYSTEM + (" " + agent.explain_style if agent.explain_style else "")
        draft = slm.text_call(system, f"Facts:\n{facts_text}\n\nQuestion: {question}")
        bad = verify_numbers(draft, facts_text, question)
        out["facts"] = facts_text
        if bad:
            out.update(status="withheld", answer=facts_text, unverified_numbers=bad, draft=draft,
                       note="The explanation used numbers that aren't in the computed facts, so the facts are "
                            "shown instead.")
        else:
            out.update(status="answered", answer=draft)
        out["seconds"] = round(time.perf_counter() - t0, 1)
        return out

    vault = agent.build_vault(data)
    for ident in _all_identifiers():
        vault.secret(ident)
    masked_q = masking.mask_text(question, vault)
    ctx = agent.masked_context(data, vault, question)
    dates = data_dates(prov)
    if dates:
        ctx += "\nData dates: " + dates + "."
    if prov["missing"]:
        ctx += "\nNot available: " + ", ".join(prov["missing"]) + "."
    ctx += ("\nData status: checked and confirmed by PERSON_1." if snap["state"] == "confirmed" else
            "\nData status: not yet confirmed by PERSON_1; say if a conclusion depends on figures that may be wrong.")
    problems = masking.leak_check(ctx + "\n" + masked_q, vault, agent.leak_extra)
    out.update(masked_question=masked_q, masked_context=ctx, leak_problems=problems)
    if problems:
        out.update(status="blocked", answer="Stopped: this would share more than it should (" + "; ".join(problems)
                   + "). Nothing was saved for sending.")
    else:
        payload = llm.build(agent, ctx, masked_q)
        f = llm.save_outbox(agent, payload)
        pid = uuid.uuid4().hex[:12]
        PENDING[pid] = {"vault": vault, "file": f, "agent": agent.ctx.agent_id, "given": ctx + "\n" + masked_q}
        out.update(status="ready_to_send", pending_id=pid, outbox=str(f), payload=payload,
                   answer="This question needs the large model. Nothing has been sent. Review exactly what "
                          "would be sent below.")
    out["seconds"] = round(time.perf_counter() - t0, 1)
    return out


def send(pending_id: str, report=lambda m, f=None: None) -> dict:
    item = PENDING.get(pending_id)
    if not item:
        return {"status": "error", "answer": "That request has expired. Ask the question again."}
    agent = packages.load_agent(item["agent"])
    # check again, on exactly what will leave: the saved file is what gets sent
    payload = json.loads(Path(item["file"]).read_text(encoding="utf-8"))
    problems = masking.leak_check(payload["messages"][0]["content"], item["vault"], agent.leak_extra)
    if problems:
        return {"status": "error", "answer": "Stopped: the saved request now contains something that shouldn't "
                                             "leave (" + "; ".join(problems) + "). Nothing was sent."}
    res = llm.send(agent, Path(item["file"]), report)
    if res.get("error"):
        return {"status": "error", "answer": res["error"], "provider": res.get("provider")}
    PENDING.pop(pending_id, None)
    checks = check_numbers(res["text"], item["given"])
    unchecked = [c["text"] for c in checks if c["status"] == "unchecked"]
    n_ok = len(checks) - len(unchecked)
    note = (f"Names were restored on this device. Number check: {n_ok} of {len(checks)} numbers in the answer "
            "match your data or simple arithmetic on it.")
    if unchecked:
        note += (" These couldn't be checked, so treat them as the large model's own estimates: "
                 + ", ".join(unchecked) + ".")
    return {"status": "answered_by_large_model", "answer": masking.unmask(res["text"], item["vault"]),
            "provider": res.get("provider"), "seconds": res.get("seconds"),
            "number_check": checks, "unchecked": unchecked, "note": note}


# ---- checking the large model's numbers ---------------------------------------------------------
UNIT_NUM_RE = re.compile(r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?)(\s?%|\s?MI\b|\s(?:months?|years?)\b)?")


def _numbers(text: str) -> list[tuple[str, float, str, int]]:
    """(text as written, value, unit, decimals) for every number in a masked text."""
    out = []
    for m in UNIT_NUM_RE.finditer(text):
        raw, unit = m.group(1), (m.group(2) or "").strip()
        if not re.fullmatch(r"-?\d{1,3}(,\d{2,3})*(\.\d+)?|-?\d+(\.\d+)?", raw):
            continue
        v = float(raw.replace(",", ""))
        unit = {"month": "months", "year": "years"}.get(unit, unit)
        out.append((m.group(0).strip(), v, unit, len(raw.split(".")[1]) if "." in raw else 0))
    return out


def _candidates(by_unit: dict[str, list[float]], unit: str, decimals: int) -> list[tuple[float, str]]:
    """Values one step of arithmetic away from the given numbers, in the answer's unit, then the same
    scaled by a small factor (half, a quarter, per month of a year)."""
    def fmt(x):
        return f"{x:g}"
    out = []
    same = by_unit.get(unit, [])
    for i, a in enumerate(same):
        for b in same[i:]:
            out += [(a + b, f"{fmt(a)} + {fmt(b)}"), (abs(a - b), f"{fmt(max(a, b))} − {fmt(min(a, b))}")]
    shares = []
    if unit == "MI":
        shares = [(a * p / 100, f"{fmt(a)} MI × {fmt(p)}%") for a in by_unit.get("MI", []) for p in by_unit.get("%", [])]
        out += shares
        out += [(a / m, f"{fmt(a)} MI ÷ {fmt(m)} months") for a in by_unit.get("MI", [])
                for m in by_unit.get("months", []) if m]
    if unit in ("%", "") and decimals:                          # ratios are dense: only with a decimal shown
        mi = by_unit.get("MI", [])
        out += [((100 * a / b) if unit == "%" else a / b, f"{fmt(a)} ÷ {fmt(b)}" + (" × 100" if unit == "%" else ""))
                for a in mi for b in mi if b and a != b]
    if unit == "months" and decimals:
        out += [(a / b, f"{fmt(a)} MI ÷ {fmt(b)} MI a month") for a in by_unit.get("MI", [])
                for b in by_unit.get("MI", []) if b and a != b]
    base = [(v, f"{fmt(v)}") for v in same] + shares            # scale only given numbers and shares of them
    for v, h in base:                                         # half of it, or per month / per year
        out += [(v / 2, f"({h}) ÷ 2"), (v / 12, f"({h}) ÷ 12"), (v * 12, f"({h}) × 12")]
    return out


def check_numbers(answer: str, given: str) -> list[dict]:
    """Every number in the large model's (masked) answer, checked against the masked facts and question it
    was given: one of those numbers, or a short piece of arithmetic on them in matching units.
    Years, list numbers and small counts are skipped. Anything else is marked unchecked."""
    by_unit: dict[str, list[float]] = {}
    for _, v, u, _ in _numbers(given):
        by_unit.setdefault(u, []).append(v)
    out = []
    for text, v, unit, dec in _numbers(answer):
        if not unit and (re.fullmatch(r"(19|20)\d\d", text) or (v.is_integer() and 0 <= v <= 12)):
            continue
        tol = 0.5 * 10 ** -dec + 1e-9

        def close(c: float) -> bool:
            return abs(v - c) <= max(tol, 0.002 * abs(c))

        plain = by_unit.get("", [])
        if any(close(g) for g in by_unit.get(unit, []) + plain) or (
                not unit and any(close(g) for vals in by_unit.values() for g in vals)):
            out.append({"text": text, "status": "given", "how": "in your data"})
            continue
        how = next((h for c, h in _candidates(by_unit, unit, dec) if close(c)), None)
        out.append({"text": text, "status": "computed" if how else "unchecked", "how": how or "not in your data"})
    return out
