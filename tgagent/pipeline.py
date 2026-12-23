"""The answer() pipeline, shared by every agent.

    route = router.classify(question)           # on the device
    facts = agent.facts(route.intent)           # plain code does the maths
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

from . import llm, masking, router, slm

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


def answer(agent, question: str, use_rules: bool = True) -> dict:
    t0 = time.perf_counter()
    data = agent.ctx.store.load()
    route = router.classify(question, agent, use_rules=use_rules)
    out: dict = {"question": question, "route": route.to_dict()}

    if route.kind == "routine":
        facts = agent.facts(route.intent, question, data)
        facts_text = "\n".join(flatten(facts, agent.format_value))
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
    masked_q = masking.mask_text(question, vault)
    ctx = agent.masked_context(data, vault, question)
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


def send(agent, pending_id: str) -> dict:
    item = PENDING.get(pending_id)
    if not item or item["agent"] != agent.ctx.agent_id:
        return {"status": "error", "answer": "That request has expired. Ask the question again."}
    res = llm.send(agent, Path(item["file"]))
    if res.get("error"):
        return {"status": "error", "answer": res["error"]}
    PENDING.pop(pending_id, None)
    return {"status": "answered_by_large_model", "answer": masking.unmask(res["text"], item["vault"]),
            "note": "Names were restored on this device. The large model worked on masked figures; check its "
                    "arithmetic against your own numbers."}
