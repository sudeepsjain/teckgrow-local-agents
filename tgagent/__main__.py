"""Command line: `tgagent <command>`. Run `tgagent ui` for the guided setup page."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__, paths


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _report(msg, frac=None):
    pct = f" {frac:.0%}" if isinstance(frac, float) else ""
    print(f"\r{msg}{pct}".ljust(100), end="" if isinstance(frac, float) and frac < 1 else "\n", flush=True)


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="tgagent", description="Private agents with a small model on your own machine.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="detect processor, GPU, NPU and memory, and recommend a setup")
    p = sub.add_parser("plan", help="choose or change the setup")
    p.add_argument("--processor", choices=["gpu", "npu", "cpu"])
    p.add_argument("--model")
    p.add_argument("--prefer", choices=["speed", "battery"], default="speed")
    sub.add_parser("install", help="download and verify the runtime and model for the setup")
    sub.add_parser("start", help="start the local model server")
    sub.add_parser("stop", help="stop the model server this tool started")
    sub.add_parser("status", help="show the setup and whether the model is running")
    sub.add_parser("selftest", help="test the model and installed agents on this machine")
    a = sub.add_parser("agents", help="list, install or remove agents")
    a.add_argument("action", choices=["list", "install", "remove", "sample", "ingest"])
    a.add_argument("id", nargs="?")
    a.add_argument("--delete-data", action="store_true")
    q = sub.add_parser("ask", help="ask an agent a question")
    q.add_argument("id")
    q.add_argument("question")
    c = sub.add_parser("config", help="show or change settings")
    c.add_argument("--catalogue", help="path or https URL of the agent catalogue")
    u = sub.add_parser("ui", help="open the guided setup page in your browser")
    u.add_argument("--port", type=int, default=0)
    u.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    paths.ensure()

    if args.cmd == "check":
        from . import hardware, plan
        hw = hardware.detect()
        paths.update(hardware=hw)
        pl = plan.recommend(hw)
        cfg = paths.load()
        if not cfg.get("plan"):
            paths.update(plan=pl.to_dict())
        _print({"hardware": hw, "recommended": pl.to_dict(), "saved_plan": paths.load().get("plan")})
    elif args.cmd == "plan":
        from . import hardware, plan
        hw = paths.load().get("hardware") or hardware.detect()
        pl = plan.recommend(hw, prefer=args.prefer, processor=args.processor, model=args.model).to_dict()
        paths.update(hardware=hw, plan=pl)
        _print(pl)
    elif args.cmd == "install":
        from . import runtime
        pl = paths.load().get("plan")
        if not pl:
            print("Run `tgagent check` first.")
            return 1
        _print(runtime.install(pl, _report))
    elif args.cmd == "start":
        from . import runtime
        _print(runtime.start())
    elif args.cmd == "stop":
        from . import runtime
        print("Stopped." if runtime.stop() else "Nothing to stop.")
    elif args.cmd == "status":
        from . import agents, runtime
        cfg = paths.load()
        _print({"home": str(paths.HOME), "plan": cfg.get("plan"), "running": runtime.is_running(cfg),
                "agents": list(agents.installed()), "large_model": cfg["large_model"]})
    elif args.cmd == "selftest":
        from . import selftest
        r = selftest.run(_report)
        for c in r["checks"] + [c for x in r["agents"].values() for c in x.get("checks", [])]:
            print(f"  [{c['result'].upper():4}] {c['name']}: {c['detail']}")
        print(f"Verdict: {r['verdict']} ({r['seconds']} s)")
        return 0 if r["verdict"] != "fail" else 2
    elif args.cmd == "agents":
        from . import agents
        if args.action == "list":
            have = agents.installed()
            for e in agents.catalogue().get("agents", []):
                mark = f"installed {have[e['id']]['version']}" if e["id"] in have else "available"
                print(f"  {e['id']:<16} {e['version']:<8} {mark:<18} {e['name']}")
        elif not args.id:
            print("Give an agent id.")
            return 1
        elif args.action == "install":
            m = agents.install(args.id, _report)
            print(f"Installed {m['name']} {m['version']}. Its folder: {paths.agent_data(args.id) / 'inbox'}")
        elif args.action == "remove":
            agents.remove(args.id, delete_data=args.delete_data)
            print("Removed.")
        elif args.action == "sample":
            ag = agents.load(args.id)
            print("Added:", ", ".join(ag.sample_data(ag.ctx.inbox)))
        elif args.action == "ingest":
            _print(agents.load(args.id).ingest({}))
    elif args.cmd == "ask":
        from . import agents, pipeline
        r = pipeline.answer(agents.load(args.id), args.question)
        r.pop("payload", None)
        _print(r)
    elif args.cmd == "config":
        if args.catalogue:
            paths.update(catalogue=args.catalogue)
        cfg = paths.load()
        cfg.pop("api_key", None)
        _print(cfg)
    elif args.cmd == "ui":
        from .ui.server import serve
        serve(args.port, open_browser=not args.no_browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
