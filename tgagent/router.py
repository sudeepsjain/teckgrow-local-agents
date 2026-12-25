"""The orchestrator's routing: the small model reads every question first.

It picks the agent and the topic, and decides whether the question is routine (answer here),
hard (needs the large model) or a request to act (refused: sources are read-only). Fixed rules then lean towards escalation: decisions,
advice and anything an agent marks as sensitive always go to the large model, because a
small model that underestimates a question answers it fluently and nobody notices. If the
router's output can't be read, the question escalates too.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from . import audit, authority, slm

CORE_ESCALATE = re.compile(
    r"\b(should|shall|would it|is it (better|wise|worth)|recommend|advice|advise|suggest|what should|"
    r"which (is|one) (better|best)|plan|strategy|compare .* (with|to|against))\b", re.IGNORECASE)


@dataclass
class Route:
    kind: str
    agent: str
    intent: str
    reason: str
    escalated_by_rule: bool = False
    slm_kind: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _choices(agents: list) -> list[str]:
    return [f"{a.ctx.agent_id}.{i}" for a in agents for i in [*a.intents, "general"]]


def _system(agents: list) -> str:
    lines = [
        "You route questions for an assistant on the user's laptop that answers from the user's own data. "
        "It has these agents, each with its own data and topics:",
    ]
    for a in agents:
        lines.append(f"- {a.ctx.agent_id} ({a.name}): data = {a.data_description}. Topics: " +
                     "; ".join(f"{a.ctx.agent_id}.{k}: {v}" for k, v in a.intents.items()) +
                     f"; {a.ctx.agent_id}.general: anything else about this data.")
        lines += [f"  {h}" for h in a.routing_hints]
    lines += [
        "topic: the agent and topic that best fit, from the list above.",
        "All arithmetic, counting and look-ups are done by tested code, so needing a calculation (totals, "
        "averages, counts, percentages) or an analysis of transactions does not make a question hard. Agents also "
        "have rules and limits built in (tax rules, rules of thumb): applying them to the user's data, such as the "
        "tax on a sale or cover compared with a rule of thumb, is routine too.",
        "kind=routine: the answer is a fact or summary of the user's own data. Checking whether something "
        "happened, or finding, counting or ranking items, is routine.",
        "kind=hard: the question asks for a judgement, recommendation, plan, trade-off or decision (should I, can I "
        "afford, which is better, is it worth, how should I plan, what should I do), or needs knowledge beyond the "
        "user's own data.",
        "kind=action: the user asks the assistant to DO something rather than answer: place, change or cancel an "
        "order; buy, sell or redeem; move, pay or transfer money; start or stop a SIP. A question about whether to "
        "do it (should I sell...?) is hard, not action.",
        "reason: at most 12 words. Do not answer the question.",
    ]
    return "\n".join(lines)


def _schema(agents: list) -> dict:
    return {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["routine", "hard", "action"]},
        "topic": {"type": "string", "enum": _choices(agents)},
        "reason": {"type": "string", "maxLength": 120}}, "required": ["kind", "topic", "reason"]}


def classify(question: str, agents: list, use_rules: bool = True) -> Route:
    if not agents:
        raise ValueError("No agent has data yet: add a source first.")
    by_id = {a.ctx.agent_id: a for a in agents}
    try:
        out = slm.json_call(_system(agents), f"Question: {question}", _schema(agents), max_tokens=120)
        aid, _, intent = out["topic"].partition(".")
        if aid not in by_id:
            raise KeyError(aid)
        r = Route(kind=out["kind"], agent=aid, intent=intent or "general", reason=str(out.get("reason", ""))[:200],
                  slm_kind=out["kind"])
    except (ValueError, KeyError) as e:
        r = Route(kind="hard", agent=agents[0].ctx.agent_id, intent="general", slm_kind="error",
                  reason=f"router output unreadable ({type(e).__name__}); escalated")
    if r.kind == "action" and not authority.ACTION_VERB_RE.search(question):
        r.kind, r.reason = "hard", "small model said action, but nothing in it asks to act; escalated"
    if use_rules and authority.is_action_request(question):
        r.kind, r.escalated_by_rule, r.reason = "action", r.slm_kind != "action", "asks the tool to act"
    if use_rules and r.kind == "routine":
        rules = [CORE_ESCALATE] + [rx for a in agents if (rx := a.escalate_rx())]   # any agent's rule escalates
        if any(rx.search(question) for rx in rules):
            r.kind, r.escalated_by_rule = "hard", True
            r.reason = "escalated by rule: asks for a decision, advice or a sensitive topic"
    audit.log("route", question_chars=len(question), kind=r.kind, agent=r.agent, intent=r.intent,
              slm_kind=r.slm_kind, escalated_by_rule=r.escalated_by_rule)
    return r
