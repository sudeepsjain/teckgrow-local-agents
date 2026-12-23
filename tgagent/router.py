"""Routing: the small model reads every question first and decides whether it is routine.

Fixed rules then lean towards escalation: decisions, advice and anything the agent marks
as sensitive always go to the large model, because a small model that underestimates a
question answers it fluently and nobody notices. Unreadable output also escalates.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from . import slm

CORE_ESCALATE = re.compile(
    r"\b(should|shall|would it|is it (better|wise|worth)|recommend|advice|advise|suggest|what should|"
    r"which (is|one) (better|best)|plan|strategy|compare .* (with|to|against))\b", re.IGNORECASE)


@dataclass
class Route:
    kind: str
    intent: str
    reason: str
    escalated_by_rule: bool = False
    slm_kind: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _system(agent) -> str:
    intents = list(agent.intents) + ["general"]
    lines = [
        f"You route questions for {agent.name}, an assistant on the user's laptop that answers from the user's "
        f"own {agent.data_description}.",
        "All arithmetic, counting and look-ups are done by tested code, so needing a calculation (totals, "
        "averages, counts, percentages) does not make a question hard.",
        "kind=routine: the answer is a fact or summary of the user's own data. Routine topics: " +
        "; ".join(f"{k}: {v}" for k, v in agent.intents.items()) + ".",
        "Checking whether something happened, or finding, counting or ranking items, is routine.",
        "kind=hard: the question asks for a judgement, recommendation, plan, trade-off or decision (should I, can I "
        "afford, which is better, is it worth, how should I plan, what should I do), or needs knowledge beyond the "
        "user's own data.",
        "intent: the closest of " + ", ".join(intents) + ".",
        *agent.routing_hints,
        "reason: at most 12 words. Do not answer the question.",
    ]
    return "\n".join(lines)


def _schema(agent) -> dict:
    return {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["routine", "hard"]},
        "intent": {"type": "string", "enum": list(agent.intents) + ["general"]},
        "reason": {"type": "string", "maxLength": 120}}, "required": ["kind", "intent", "reason"]}


def classify(question: str, agent, use_rules: bool = True) -> Route:
    try:
        out = slm.json_call(_system(agent), f"Question: {question}", _schema(agent), max_tokens=120)
        r = Route(kind=out["kind"], intent=out["intent"], reason=str(out.get("reason", ""))[:200],
                  slm_kind=out["kind"])
    except (ValueError, KeyError) as e:
        r = Route(kind="hard", intent="general", slm_kind="error",
                  reason=f"router output unreadable ({type(e).__name__}); escalated")
    if use_rules and r.kind == "routine":
        rx = agent.escalate_rx()
        if CORE_ESCALATE.search(question) or (rx and rx.search(question)):
            r.kind, r.escalated_by_rule = "hard", True
            r.reason = "escalated by rule: asks for a decision, advice or a sensitive topic"
    agent.ctx.store.audit({"event": "route", "question_chars": len(question), "kind": r.kind,
                           "intent": r.intent, "slm_kind": r.slm_kind, "escalated_by_rule": r.escalated_by_rule})
    return r
