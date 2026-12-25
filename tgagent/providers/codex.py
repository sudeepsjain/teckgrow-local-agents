"""Codex, installed on this PC, using your ChatGPT subscription.

Started for one answer with:
  exec --json                 one task, one JSON event per line
  --sandbox read-only         it can't change anything
  --ignore-user-config        your config.toml isn't loaded, so no MCP servers from it
  -c web_search=disabled      no web search
  --ephemeral                 nothing saved to disk
  --skip-git-repo-check -C    run in an empty temporary folder
Codex has no switch that removes its shell entirely, so every step it takes is watched: the
only steps allowed are thinking and writing its answer. Running a command, changing a file,
calling an MCP tool or searching the web stops it at once and its answer is discarded.
Our instructions go at the top of the prompt (Codex has no option to replace its own).
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .base import Provider, ToolAttempt, child_env, find_exe, run_cli

EXTRA = [Path(os.environ.get("APPDATA", "")) / "npm" / "codex.cmd"]
ALLOWED_ITEMS = {"agent_message", "reasoning", "todo_list"}


class Codex(Provider):
    id = "codex"
    name = "Codex"
    uses = "your ChatGPT subscription, through Codex installed on this PC"
    kind = "cli"
    ENV_DROP = ("OPENAI_API_KEY", "CODEX_API_KEY")

    def exe(self) -> str | None:
        return find_exe("codex", EXTRA)

    def available(self) -> tuple[bool, str]:
        exe = self.exe()
        if not exe:
            return False, "Not found. Install Codex and sign in with ChatGPT, then check again."
        try:
            r = subprocess.run([exe, "login", "status"], capture_output=True, text=True, timeout=30,
                               env=child_env(self.ENV_DROP), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            return False, "Found, but it didn't report whether you're signed in."
        if r.returncode != 0:
            return False, "Found, but not signed in. Run `codex login` and sign in."
        return True, "Signed in."

    def command(self, model: str) -> list[str]:
        cmd = [self.exe(), "exec", "--json", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
               "--ignore-user-config", "-c", "web_search=disabled"]
        return cmd + (["-m", model] if model else []) + ["-"]

    def ask(self, system, user, model="", report=lambda m, f=None: None) -> dict:
        if not self.exe():
            return {"error": "Codex isn't installed on this PC."}
        state: dict = {"messages": []}

        def on_event(evt):
            t = evt.get("type", "")
            if t in ("item.started", "item.updated", "item.completed"):
                item = evt.get("item") or {}
                kind = item.get("type") or item.get("item_type") or "?"
                if kind not in ALLOWED_ITEMS:
                    raise ToolAttempt(f"it tried to take a step that isn't allowed ({kind})")
                if t == "item.completed" and kind == "agent_message":
                    state["messages"].append(item.get("text") or "")
            elif t == "turn.started":
                report("Codex started. Waiting for its answer…")
            elif t == "turn.completed":
                state["usage"] = evt.get("usage") or {}
            elif t in ("turn.failed", "error"):
                e = evt.get("error")
                state["error"] = (e.get("message") if isinstance(e, dict) else e) or evt.get("message") or t

        err = run_cli(self.command(model), self.prompt(system, user), on_event, env=child_env(self.ENV_DROP))
        if state.get("error"):
            return {"error": f"Codex returned an error: {str(state['error'])[:400]}"}
        if not state["messages"]:
            return {"error": "Codex stopped without an answer. " + err[-300:]}
        u = state.get("usage", {})
        return {"text": state["messages"][-1], "usage": {"input_tokens": u.get("input_tokens"),
                                                       "output_tokens": u.get("output_tokens")}}
