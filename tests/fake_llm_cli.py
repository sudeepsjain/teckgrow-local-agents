"""Stands in for Claude Code or Codex in tests: records how it was started, then plays a script.

TG_FAKE_MODE: claude-ok | claude-tools-init | claude-tool-use | codex-ok | codex-command
TG_FAKE_LOG:  where to write what it saw (argv, its folder, stdin, environment flags)
"""
import json, os, sys, time

mode, log = os.environ["TG_FAKE_MODE"], os.environ["TG_FAKE_LOG"]
stdin = sys.stdin.read()
json.dump({"argv": sys.argv[1:], "cwd_files": os.listdir("."), "stdin": stdin,
           "env": {k: os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CLAUDECODE",
                                                  "CLAUDE_CODE_DISABLE_CLAUDE_MDS")}}, open(log, "w"))
out = lambda e: (print(json.dumps(e)), sys.stdout.flush())
if mode.startswith("claude"):
    out({"type": "system", "subtype": "init", "tools": ["Read", "Bash"] if mode == "claude-tools-init" else [],
         "mcp_servers": [], "model": "fake"})
    if mode == "claude-tool-use":
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "C:/statements/bank.csv"}}]}})
        time.sleep(30)
    out({"type": "assistant", "message": {"content": [{"type": "text", "text": "PERSON_1 has 5 holdings."}]}})
    out({"type": "result", "subtype": "success", "is_error": False, "result": "PERSON_1 has 5 holdings.",
         "usage": {"input_tokens": 40, "output_tokens": 9}})
else:
    out({"type": "thread.started", "thread_id": "t"})
    out({"type": "turn.started"})
    out({"type": "item.completed", "item": {"id": "i1", "type": "reasoning", "text": "count them"}})
    if mode == "codex-command":
        out({"type": "item.started", "item": {"id": "i2", "type": "command_execution", "command": "type C:\\statements\\bank.csv"}})
        time.sleep(30)
    out({"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "PERSON_1 has 5 holdings."}})
    out({"type": "turn.completed", "usage": {"input_tokens": 50, "output_tokens": 8}})
