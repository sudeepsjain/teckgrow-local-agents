"""What connectors and agents are.

A CONNECTOR brings one source's data in, as records of the types it declares in package.json.
It never answers questions. Two kinds:

    folder   module functions:
               detect(path) -> bool                  is this file in my format?
               parse(path, options) -> {type: [records]}
             Raise an exception if a file looks like yours but doesn't parse: the source is then
             reported as broken instead of quietly returning nothing.

    mcp      module function:
               async fetch(call, report) -> {type: [records]}
             `call(tool, arguments)` reaches the MCP server, but only for the tools and argument
             values listed in the manifest's mcp.allow; anything else raises. The model never
             sees these tools: connectors are plain code, run when you refresh a source.

An AGENT answers questions from the record types it declares (`needs`). It never reads a
source, so a new connector feeds it with no change. A subclass of BaseAgent supplies:

    intents            routine topics it covers, for the orchestrator's router
    prepare()          optional: derive things from new records (e.g. sort transactions)
    facts()            compute the facts for a routine question, in plain code
    build_vault()      the identifiers it knows about, for masking
    masked_context()   the minimum, masked summary a large model needs for a hard question
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .masking import Vault
from .store import Store


@dataclass
class Context:
    agent_id: str
    package: str
    root: Path          # the package's folder
    store: Store        # the agent's own encrypted state and outbox


class BaseAgent:
    # Set by the subclass
    name: str = "Agent"
    data_description: str = "data"            # "holdings and bank balances", "film diary"
    intents: dict[str, str] = {}              # intent -> what routine questions it covers
    routing_hints: list[str] = []             # extra lines for the router prompt
    escalate: str | None = None               # regex: questions that always go to the large model
    explain_style: str = ""                   # extra instructions for local explanations
    llm_instructions: str = ""                # extra instructions for the large model
    examples: list[str] = []                  # sample questions for the UI
    routing_tests: list[tuple[str, str]] = [] # (question, "routine" | "hard") for the self-test
    stale_days: int | None = 60               # warn when a source's newest record is older; None: never
    correctable: dict[str, dict] = {}         # record type -> {field: "number" | [allowed values]} you may correct

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.manifest: dict = {}
        self.needs: list[str] = []

    # ---- required ---------------------------------------------------------------------
    def facts(self, intent: str, question: str, data: dict) -> dict:
        raise NotImplementedError

    def masked_context(self, data: dict, vault: Vault, question: str) -> str:
        raise NotImplementedError

    # ---- optional ---------------------------------------------------------------------
    def prepare(self, data: dict, report=lambda m, f=None: None) -> dict:
        """Called after a source this agent needs is refreshed. Save derived data with
        self.ctx.store.save(); return a short summary for the person."""
        return {}

    def view(self, data: dict) -> dict:
        """The records plus anything prepare() derived, as facts() and masked_context() expect."""
        return data

    def build_vault(self, data: dict) -> Vault:
        return Vault()

    def format_value(self, path: str, value) -> str:
        """How a fact is shown to the small model. `path` is the dotted path, e.g. "top_holding.pct"."""
        return str(value)

    def leak_extra(self, text: str) -> list[str]:
        return []

    def selftest(self, sample: dict) -> dict:
        """Agent-specific checks on this machine, given the package's made-up sample records.
        Return {"checks": [...], "passed": bool}."""
        return {"checks": [], "passed": True}

    def snapshot(self, rows: dict, totals: dict) -> dict:
        """What this agent sees, for you to check, correct and confirm. `rows` is the view including records
        you left out (marked `_excluded`); `totals` is the view without them. Return
        {"summary": [[label, text]], "sections": [{"title", "type", "columns": [[key, label]], "rows": [record]}]}.
        The default lists every record of each type the agent reads."""
        sections = []
        for t in self.needs:
            recs = [r for r in rows.get(t, []) if isinstance(r, dict)]
            if not recs or t == "identifiers":
                continue
            keys = [k for k in recs[0] if not k.startswith("_") and k not in ("source",)][:6]
            sections.append({"title": t.replace("_", " ").capitalize(), "type": t,
                             "columns": [[k, k.replace("_", " ").capitalize()] for k in keys], "rows": recs})
        return {"summary": [], "sections": sections}

    def escalate_rx(self) -> re.Pattern | None:
        return re.compile(self.escalate, re.IGNORECASE) if self.escalate else None
