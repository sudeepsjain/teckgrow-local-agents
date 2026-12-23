"""Masking: what may leave the device.

Fixed rules first: the identifiers an agent already knows (names, account numbers) and
patterns (PAN, email, phone, UPI IDs, long numbers). Then the small model looks for
people the rules can't know about. An agent can also convert amounts into a relative
unit (the finance agent uses months of income). The token map, the vault, never leaves
the device, and a leak check runs on everything before it goes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from . import slm

PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
UPI_RE = re.compile(r"\b[\w.-]+@ok[a-z]+\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?:\+91[\s-]?)?\b[6-9]\d{4}[\s-]?\d{5}\b")
LONGNUM_RE = re.compile(r"\b\d(?:[\s-]?\d){5,}\b")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
TOKEN_RE = re.compile(r"\b[A-Z]{1,8}_\d+\b")

NAMES_SCHEMA = {"type": "object", "properties": {"people": {"type": "array", "items": {"type": "string"}}},
                "required": ["people"]}
NAMES_SYSTEM = ("Extract the names of individual people mentioned in the text. Tokens such as PERSON_1 or EQ_1 "
                "are not names. Example: \"My friend Ravi Shah owes me money\" -> {\"people\": [\"Ravi Shah\"]}. "
                "Example: \"What is my net worth?\" -> {\"people\": []}.")


@dataclass
class Vault:
    """Token -> original, kept on the device."""
    tokens: dict[str, str] = field(default_factory=dict)
    originals: set[str] = field(default_factory=set)       # identifiers that must never leave
    aliases: dict[str, str] = field(default_factory=dict)  # other spellings -> token (e.g. ticker -> EQ_1)
    convert: Callable[[str], str] | None = None             # agent's amount conversion for outgoing text
    restore: Callable[[str], str] | None = None             # and back, for incoming text

    def token(self, prefix: str, original: str) -> str:
        for k, v in self.tokens.items():
            if v.lower() == original.lower():
                return k
        n = sum(1 for k in self.tokens if k.startswith(prefix + "_")) + 1
        tok = f"{prefix}_{n}"
        self.tokens[tok] = original
        self.originals.add(original)
        return tok

    def secret(self, value: str) -> None:
        """An identifier that must never leave, with no token (an account number, a PAN)."""
        if value:
            self.originals.add(str(value))


def _pairs(v: Vault) -> list[tuple[str, str]]:
    pairs = [(orig, tok) for tok, orig in v.tokens.items()]
    pairs += [(alias, tok) for alias, tok in v.aliases.items()]
    for tok, orig in v.tokens.items():
        first = orig.split()[0]
        if tok.startswith("PERSON_") and len(first) > 2 and first != orig:
            pairs.append((first, tok))
    return sorted(pairs, key=lambda p: -len(p[0]))   # longest first: "Priya Nair" before "Priya"


def replace_known(text: str, v: Vault) -> str:
    for orig, tok in _pairs(v):
        text = re.sub(rf"(?<!\w){re.escape(orig)}(?!\w)", tok, text, flags=re.IGNORECASE)
    return text


def replace_patterns(text: str) -> str:
    text = PAN_RE.sub("[PAN removed]", text)
    text = UPI_RE.sub("[UPI ID removed]", text)
    text = EMAIL_RE.sub("[email removed]", text)
    text = IFSC_RE.sub("[IFSC removed]", text)
    text = PHONE_RE.sub("[phone removed]", text)
    text = LONGNUM_RE.sub("[number removed]", text)
    return text


def find_people(text: str) -> list[str]:
    """Ask the small model for people's names; extend each to the capitalised words that follow."""
    found = slm.json_call(NAMES_SYSTEM, "Text: " + text, NAMES_SCHEMA, max_tokens=128).get("people", [])
    names = []
    for name in found:
        name = name.strip()
        if len(name) < 3 or TOKEN_RE.fullmatch(name):
            continue
        m = re.search(rf"\b{re.escape(name)}(?:\s+[A-Z][a-z]+)*", text)
        if m and not TOKEN_RE.match(m.group(0)):
            names.append(m.group(0))
    return names


def mask_text(text: str, v: Vault, use_slm: bool = True) -> str:
    out = v.convert(text) if v.convert else text
    out = replace_known(out, v)
    out = replace_patterns(out)
    if use_slm:
        for full in find_people(out):
            out = re.sub(rf"\b{re.escape(full)}\b", v.token("PERSON", full), out)
    return out


def leak_check(text: str, v: Vault, extra: Callable[[str], list[str]] | None = None) -> list[str]:
    """What looks like it shouldn't leave. An empty list means clear."""
    problems = []
    low = text.lower()
    digits = re.sub(r"\D", "", text)
    for o in v.originals | {val for k, val in v.tokens.items() if k.startswith(("PERSON", "ORG"))}:
        o = str(o)
        od = re.sub(r"\D", "", o)
        if len(o) >= 3 and re.search(rf"(?<!\w){re.escape(o.lower())}(?!\w)", low):
            problems.append(f"identifier: {o[:4]}…")
        elif len(od) >= 6 and od in digits:
            problems.append(f"number matching an account or ID: …{od[-3:]}")
    for name, rx in (("PAN", PAN_RE), ("email", EMAIL_RE), ("UPI ID", UPI_RE), ("phone", PHONE_RE),
                     ("long number", LONGNUM_RE)):
        if rx.search(text):
            problems.append(f"pattern: {name}")
    if extra:
        problems += extra(text)
    return sorted(set(problems))


def unmask(text: str, v: Vault) -> str:
    """Restore names (and the agent's units), on the device."""
    for tok, orig in sorted(v.tokens.items(), key=lambda kv: -len(kv[0])):
        text = re.sub(rf"\b{re.escape(tok)}\b", orig, text)
    return v.restore(text) if v.restore else text
