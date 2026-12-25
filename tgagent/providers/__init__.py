"""Large-model providers. The masked request goes to the one you choose; nothing else changes.

Masking, the leak check, your approval, restoring names and the number check all happen in
the tool, the same way for every provider.
"""
from __future__ import annotations

from .base import Provider, ToolAttempt
from .claude_api import ClaudeAPI
from .claude_code import ClaudeCode
from .codex import Codex

REGISTRY: dict[str, Provider] = {p.id: p for p in (ClaudeAPI(), ClaudeCode(), Codex())}
DEFAULT = "claude-api"


def get(provider_id: str | None) -> Provider:
    return REGISTRY.get(provider_id or DEFAULT) or REGISTRY[DEFAULT]


def settings(cfg: dict) -> dict:
    """The large-model settings, upgraded from 0.2's {"enabled", "model"}."""
    lm = dict(cfg.get("large_model") or {})
    lm.setdefault("enabled", False)
    lm.setdefault("provider", DEFAULT)
    models = dict(lm.get("models") or {})
    models.setdefault("claude-api", lm.get("model") or ClaudeAPI.default_model)
    models.setdefault("claude-code", "")
    models.setdefault("codex", "")
    lm["models"] = models
    lm.pop("model", None)
    return lm


def listing(cfg: dict, check: bool = True) -> list[dict]:
    lm = settings(cfg)
    out = []
    for p in REGISTRY.values():
        ok, detail = p.available() if check else (None, "")
        out.append({"id": p.id, "name": p.name, "uses": p.uses, "kind": p.kind, "available": ok, "detail": detail,
                    "model": lm["models"].get(p.id, ""), "selected": p.id == lm["provider"]})
    return out
