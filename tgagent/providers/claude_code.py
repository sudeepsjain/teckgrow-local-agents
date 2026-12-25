"""Claude Code, installed on this PC, using your Claude subscription.

Started for one answer with every tool off and nothing loaded that could reach your files:
  -p --max-turns 1                one answer, then exit
  --tools ""                      no built-in tools: no reading files, no shell, no editing, no web
  --disallowedTools mcp__*        and no MCP tools
  --strict-mcp-config             no MCP servers from your settings, projects or plugins
  --disable-slash-commands        no skills or commands
  --no-session-persistence        nothing saved to disk
  --system-prompt-file            our instructions replace Claude Code's own
  --settings                      hooks, claude.ai connectors and auto-memory off
  CLAUDE_CODE_DISABLE_CLAUDE_MDS  none of your CLAUDE.md or memory files are added
It runs in an empty temporary folder. The first event lists the tools and MCP servers it has;
if either list isn't empty, or it tries to call a tool, it is stopped and the answer discarded.
API-key variables are removed from its environment, so it uses the subscription you signed in with.
(Claude Code's --bare mode would isolate it further, but it can't use a subscription login.)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .base import Provider, ToolAttempt, child_env, find_exe, run_cli

HOME = Path(os.environ.get("USERPROFILE") or Path.home())
EXTRA = [HOME / ".local" / "bin" / "claude.exe", Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd"]
TOOL_BLOCKS = {"tool_use", "server_tool_use", "mcp_tool_use"}


class ClaudeCode(Provider):
    id = "claude-code"
    name = "Claude Code"
    uses = "your Claude subscription, through Claude Code installed on this PC"
    kind = "cli"
    # extra isolation flags, kept in one place so they're easy to audit
    ISOLATION = ["--max-turns", "1", "--tools", "", "--disallowedTools", "mcp__*", "--strict-mcp-config",
                 "--disable-slash-commands", "--no-session-persistence"]
    SETTINGS = {"disableAllHooks": True, "disableClaudeAiConnectors": True, "autoMemoryEnabled": False}
    ENV_DROP = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                "CLAUDE_CODE_USE_FOUNDRY", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")
    ENV_SET = {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}

    def env(self) -> dict:
        return {**child_env(self.ENV_DROP), **self.ENV_SET}

    def exe(self) -> str | None:
        return find_exe("claude", EXTRA)

    def available(self) -> tuple[bool, str]:
        exe = self.exe()
        if not exe:
            return False, "Not found. Install Claude Code and sign in, then check again."
        try:
            r = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, text=True, timeout=30,
                               env=self.env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            st = json.loads(r.stdout or "{}")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return False, "Found, but it didn't report whether you're signed in."
        if not st.get("loggedIn"):
            return False, "Found, but not signed in. Run `claude` once and sign in."
        plan = st.get("subscriptionType") or st.get("authMethod") or "signed in"
        return True, f"Signed in ({plan})."

    def command(self, system_file: Path, settings_file: Path, model: str) -> list[str]:
        cmd = [self.exe(), "-p", "--output-format", "stream-json", "--verbose", *self.ISOLATION,
               "--settings", str(settings_file), "--system-prompt-file", str(system_file)]
        return cmd + (["--model", model] if model else [])

    def ask(self, system, user, model="", report=lambda m, f=None: None) -> dict:
        if not self.exe():
            return {"error": "Claude Code isn't installed on this PC."}
        state: dict = {}

        def on_event(evt):
            t = evt.get("type")
            if t == "system" and evt.get("subtype") == "init":
                tools, mcps = evt.get("tools") or [], evt.get("mcp_servers") or []
                if tools or mcps:
                    raise ToolAttempt("it started with tools available ("
                                      + ", ".join([str(x) for x in tools] + [str(m.get("name", m)) if isinstance(m, dict) else str(m) for m in mcps])
                                      + ")")
                state["checked"] = True
                report("Claude Code started with no tools. Waiting for its answer…")
            elif t == "assistant":
                for block in (evt.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") in TOOL_BLOCKS:
                        raise ToolAttempt(f"it tried to use the tool {block.get('name', '?')}")
            elif t == "result":
                state["result"] = evt

        sysdir = Path(tempfile.mkdtemp(prefix="tg-sys-"))
        try:
            sf, st = sysdir / "system.txt", sysdir / "settings.json"
            sf.write_text(system, encoding="utf-8")
            st.write_text(json.dumps(self.SETTINGS), encoding="utf-8")
            err = run_cli(self.command(sf, st, model), user, on_event, env=self.env())
        finally:
            shutil.rmtree(sysdir, ignore_errors=True)
        res = state.get("result")
        if not state.get("checked"):
            return {"error": "Claude Code didn't confirm it started without tools, so its answer wasn't used. " + err[-300:]}
        if not res:
            return {"error": "Claude Code stopped without an answer. " + err[-300:]}
        if res.get("is_error") or res.get("subtype") != "success":
            return {"error": "Claude Code returned an error: " + str(res.get("result") or res.get("subtype"))[:400]}
        u = res.get("usage") or {}
        return {"text": res.get("result") or "", "usage": {"input_tokens": u.get("input_tokens"),
                                                        "output_tokens": u.get("output_tokens")}}
