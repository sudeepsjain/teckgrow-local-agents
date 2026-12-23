"""What an agent is.

An agent is a folder with an `agent.json` manifest and an `agent.py` that defines `Agent`,
a subclass of BaseAgent. The core does the shared work: running the small model, routing,
masking, the leak check, the injection guard, the encrypted store and the large-model call.
The agent supplies what is specific to its data:

    ingest()          read the files in its inbox into records
    facts()           compute the facts for a routine question, in plain code
    build_vault()     the identifiers it knows about, for masking
    masked_context()  the minimum, masked summary a large model needs for a hard question

Agents can be about anything: bank statements, a film diary, a reading list.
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
    root: Path          # the agent's code folder
    store: Store

    @property
    def inbox(self) -> Path:
        return self.store.inbox


class BaseAgent:
    # Set by the subclass
    name: str = "Agent"
    data_description: str = "data"            # "bank statements and investments", "film diary"
    intents: dict[str, str] = {}              # intent -> what routine questions it covers
    routing_hints: list[str] = []             # extra lines for the router prompt
    escalate: str | None = None               # regex: questions that always go to the large model
    explain_style: str = ""                   # extra instructions for local explanations
    llm_instructions: str = ""                # extra instructions for the large model
    examples: list[str] = []                  # sample questions for the UI

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.manifest: dict = {}

    # ---- required ---------------------------------------------------------------------
    def ingest(self) -> dict:
        raise NotImplementedError

    def facts(self, intent: str, question: str, data: dict) -> dict:
        raise NotImplementedError

    def build_vault(self, data: dict) -> Vault:
        return Vault()

    def masked_context(self, data: dict, vault: Vault, question: str) -> str:
        raise NotImplementedError

    # ---- optional ---------------------------------------------------------------------
    def format_value(self, path: str, value) -> str:
        """How a fact is shown to the small model. `path` is the dotted path, e.g. "top_holding.pct"."""
        return str(value)

    def leak_extra(self, text: str) -> list[str]:
        return []

    def sample_data(self, dest: Path) -> list[str]:
        """Write made-up demo files into dest; return their names."""
        return []

    def selftest(self) -> dict:
        """Agent-specific checks on this machine. Return {"checks": [...], "passed": bool}."""
        return {"checks": [], "passed": True}

    def escalate_rx(self) -> re.Pattern | None:
        return re.compile(self.escalate, re.IGNORECASE) if self.escalate else None
