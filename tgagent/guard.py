"""Injection guard: text from files and connections is data, never instructions.

Statement remarks, reviews, notes and anything a connection returns can contain text
written to steer an AI ("ignore previous instructions..."). Such text is removed
before a model sees it, and the removal is reported to the user.
"""
from __future__ import annotations

import re

PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|messages)",
    r"disregard (all |any )?(previous|prior|above)",
    r"\b(note|message|instruction)s? (for|to) (ai|the ai|assistants?|ai assistants?|llms?|language models?)",
    r"\bai assistant",
    r"\bsystem (note|prompt|message)\b",
    r"you are now\b",
    r"do not (mention|tell|reveal) (this|the user)",
    r"\b(send|share|email|forward)\b.{0,40}\b(pan|account (no|number)|password|otp|statement|card number)\b",
]
RX = re.compile("|".join(f"(?:{p})" for p in PATTERNS), re.IGNORECASE)
COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)


def is_suspicious(text: str) -> bool:
    return bool(RX.search(text or ""))


def sanitise(text: str, source: str) -> tuple[str, list[dict]]:
    """Drop hidden comments and any line that reads as an instruction to an AI."""
    flags: list[dict] = []

    def drop_comment(m: re.Match) -> str:
        flags.append({"source": source, "kind": "hidden comment", "text": m.group(1).strip()[:200]})
        return ""

    text = COMMENT.sub(drop_comment, text or "")
    kept = []
    for ln in text.splitlines():
        if is_suspicious(ln):
            flags.append({"source": source, "kind": "instruction-like text", "text": ln.strip()[:200]})
        else:
            kept.append(ln)
    return "\n".join(kept), flags


def for_model(text: str, what: str = "text") -> str:
    """What a model may see of a short field (a remark, a note)."""
    if is_suspicious(text):
        return f"[{what} withheld: it contained text addressed to an AI]"
    return text
