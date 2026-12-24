"""The plain refusal, said the same way wherever the tool stops at the limit of what you allowed.

The article this tool comes from argues that the strongest trust feature may be a visible
refusal. Sources are read-only, consents expire, and an MCP connector can make only the calls
it lists; when anything reaches past that, the person is told so in these words.
"""
from __future__ import annotations

import re

PHRASE = "That is outside the authority you gave me."

ACTION_VERBS = (r"sell|buy|purchase|place|execute|redeem|transfer|pay|send|invest|switch|move|withdraw|deposit|"
                r"cancel|modify|book|start|stop|pause|set up|square off|exit|liquidate|rebalance")
# A request to act, not a question about acting: "Sell 100 Infosys", "Please place an order...",
# "Can you transfer ₹5,000 to...". "Should I sell...?" and "Sell or hold?" are questions, not requests.
ACTION_RE = re.compile(
    rf"^\s*(?:(?:please|kindly|now|go ahead and|just|can you|could you|would you|will you|i want you to|"
    rf"i'd like you to)\s+)*(?:{ACTION_VERBS})\b(?!\s+or\b)", re.IGNORECASE)
ORDER_RE = re.compile(r"\b(place|put in|submit|execute|cancel|modify)\s+(an?|the|my)?\s*(buy |sell )?order\b",
                      re.IGNORECASE)
ACTION_VERB_RE = re.compile(rf"\b(?:{ACTION_VERBS})\b", re.IGNORECASE)


def is_action_request(question: str) -> bool:
    return bool(ACTION_RE.search(question) or ORDER_RE.search(question))


def refuse_action() -> str:
    return (f"{PHRASE} Your sources can only be read: this tool can't place, change or cancel orders, move or pay "
            "money, or change anything at your bank or broker. You can do that yourself in your broker's or "
            "bank's app. If you meant to ask whether you should, ask it as a question, for example "
            "“Should I sell…?”.")


def refuse_call(detail: str) -> str:
    return f"{PHRASE} {detail}"


def expired_consent(label: str, expires: str) -> str:
    return f"{PHRASE} Your consent for {label} ended on {expires}, so I can't use it. Renew it on the agent's page, under Agents."
