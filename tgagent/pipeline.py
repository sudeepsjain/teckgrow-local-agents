"""The orchestrator's answer() pipeline, shared by every agent.

    route = router.classify(question, agents)   # on the device: which agent, which topic, routine or hard
    data = records.load(agent.needs)            # only the record types that agent declared, from live consents
    facts = agent.facts(route.intent)           # plain code does the maths; provenance is added to the facts
    if route is routine:
        draft = slm.explain(facts)              # every number checked against the facts
    else:
        masked = mask(question, context)        # rules first, then the small model
        if leak_check(masked) finds anything:   # stop: nothing is sent
            ...
        save the exact payload, show it, and send only when the person approves
"""
from __future__ import annotations

import re
import time
import uuid
from pathlib import Path

from . import connections, llm, masking, packages, records, router, slm

EXPLAIN_SYSTEM = (
    "You explain a person's own data to them in plain English. Use only the facts given. Copy every number "
    "exactly as it appears in the facts, with its units; never calculate, round or invent a number. Answer in "
    "2 to 4 short sentences, addressed as 'you'. Mention the date the data is as of if one is given. No advice."
)
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

PENDING: dict[str, dict] = {}     # hard questions waiting for approval: id -> {vault, file}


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
                             for x in prov["sources"] if x.get("as_of")}))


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
    prov = records.provenance(raw, agent.needs, [c for c in conns if c["connector"] in _providers(agent.needs)],
                              stale_days=agent.stale_days)
    return agent.view(raw), prov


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
    if agent.ctx.agent_id not in {a.ctx.agent_id for a in ready_agents()}:
        kinds = ", ".join(t for t in agent.needs if t not in ("identifiers", "profile"))
        out.update(status="no_data", seconds=round(time.perf_counter() - t0, 1),
                   answer=f"This is a question for the {agent.name} agent, which has no data yet. Add a source "
                          f"that brings in {kinds}, or try its sample data, then ask again.")
        return out
    data, prov = agent_data(agent)
    out["provenance"] = prov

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
    problems = masking.leak_check(ctx + "\n" + masked_q, vault, agent.leak_extra)
    out.update(masked_question=masked_q, masked_context=ctx, leak_problems=problems)
    if problems:
        out.update(status="blocked", answer="Stopped: this would share more than it should (" + "; ".join(problems)
                   + "). Nothing was saved for sending.")
    else:
        payload = llm.build(agent, ctx, masked_q)
        f = llm.save_outbox(agent, payload)
        pid = uuid.uuid4().hex[:12]
        PENDING[pid] = {"vault": vault, "file": f, "agent": agent.ctx.agent_id}
        out.update(status="ready_to_send", pending_id=pid, outbox=str(f), payload=payload,
                   answer="This question needs the large model. Nothing has been sent. Review exactly what "
                          "would be sent below.")
    out["seconds"] = round(time.perf_counter() - t0, 1)
    return out


def send(pending_id: str) -> dict:
    item = PENDING.get(pending_id)
    if not item:
        return {"status": "error", "answer": "That request has expired. Ask the question again."}
    agent = packages.load_agent(item["agent"])
    res = llm.send(agent, Path(item["file"]))
    if res.get("error"):
        return {"status": "error", "answer": res["error"]}
    PENDING.pop(pending_id, None)
    return {"status": "answered_by_large_model", "answer": masking.unmask(res["text"], item["vault"]),
            "note": "Names were restored on this device. The large model worked on masked figures; check its "
                    "arithmetic against your own numbers."}
