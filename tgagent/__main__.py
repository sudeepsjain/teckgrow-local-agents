"""Command line: `tgagent <command>`. Run `tgagent ui` for the guided setup page."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__, paths


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def packages_load(agent_id):
    from . import packages
    return packages.load_agent(agent_id)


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
    pk = sub.add_parser("packages", help="list, install or remove packages (connectors and agents)")
    pk.add_argument("action", choices=["list", "install", "remove", "sample"])
    pk.add_argument("id", nargs="?")
    pk.add_argument("--delete-data", action="store_true")
    so = sub.add_parser("sources", help="your sources and their consents")
    so.add_argument("action", choices=["list", "connectors", "add", "refresh", "renew", "revoke"])
    so.add_argument("id", nargs="?", help="a connector id (add) or a source id")
    so.add_argument("--path", help="the folder to read (folder connectors)")
    so.add_argument("--pattern", help="which files, such as *.csv")
    so.add_argument("--label")
    so.add_argument("--days", type=int, default=90, help="how long the consent lasts: 30, 90 or 365")
    so.add_argument("--yes", action="store_true", help="give consent without the prompt")
    q = sub.add_parser("ask", help="ask a question; the orchestrator picks the agent")
    q.add_argument("question")
    q.add_argument("--agent", help="ask one agent only")
    q.add_argument("--json", action="store_true", help="print the full result as JSON")
    ck = sub.add_parser("data", help="see what an agent sees, and confirm it matches reality")
    ck.add_argument("agent")
    ck.add_argument("--confirm", action="store_true", help="confirm this data matches reality")
    ck.add_argument("--all", action="store_true", help="show every row, not the first 15 of each section")
    co = sub.add_parser("correct", help="correct a record, leave it out, or undo a correction")
    co.add_argument("agent")
    co.add_argument("record", help="the record id (the first 6 or more characters, from `tgagent data`)")
    co.add_argument("--set", metavar="FIELD=VALUE")
    co.add_argument("--exclude", action="store_true", help="leave this record out of every answer")
    co.add_argument("--include", action="store_true", help="bring a left-out record back")
    co.add_argument("--undo", action="store_true", help="remove your correction")
    au = sub.add_parser("audit", help="show the recent history of access, routing and sending")
    au.add_argument("-n", type=int, default=30)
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
        from . import connections, packages, runtime
        cfg = paths.load()
        _print({"home": str(paths.HOME), "plan": cfg.get("plan"), "running": runtime.is_running(cfg),
                "packages": list(packages.installed()), "agents": list(packages.agents_meta()),
                "sources": [f"{c['label']} ({c['status']['result']})" for c in connections.all_connections()],
                "large_model": cfg["large_model"]})
    elif args.cmd == "selftest":
        from . import selftest
        r = selftest.run(_report)
        for c in r["checks"] + [c for x in r["agents"].values() for c in x.get("checks", [])]:
            print(f"  [{c['result'].upper():4}] {c['name']}: {c['detail']}")
        print(f"Verdict: {r['verdict']} ({r['seconds']} s)")
        return 0 if r["verdict"] != "fail" else 2
    elif args.cmd == "packages":
        from . import connections, packages
        if args.action == "list":
            have = packages.installed()
            for e in packages.catalogue().get("packages", []):
                mark = f"installed {have[e['id']]['version']}" if e["id"] in have else "available"
                print(f"  {e['id']:<16} {e['version']:<8} {mark:<18} {e['name']}")
                for c in e.get("connectors", []):
                    print(f"      connector {c['id']:<22} {c['kind']:<7} provides {', '.join(c['provides'])}")
                for a in e.get("agents", []):
                    print(f"      agent     {a['id']:<22} needs {', '.join(a['needs'])}")
        elif not args.id:
            print("Give a package id.")
            return 1
        elif args.action == "install":
            m = packages.install(args.id, _report)
            print(f"Installed {m['name']} {m['version']}. Add a source with `tgagent sources add <connector> --path <folder>`.")
        elif args.action == "remove":
            packages.remove(args.id, delete_data=args.delete_data)
            print("Removed, with the sources that used its connectors.")
        elif args.action == "sample":
            for r in connections.add_samples(args.id, _report):
                print(f"  {r['result']:<8} {r['message']}")
    elif args.cmd == "sources":
        from . import connections, packages
        if args.action == "connectors":
            for cid, m in packages.connectors().items():
                print(f"  {cid:<24} {m['kind']:<7} provides {', '.join(m['provides'])}  ({m['name']})")
        elif args.action == "list":
            for c in connections.all_connections():
                live = "live" if connections.consent_live(c) else "EXPIRED"
                print(f"  {c['id']}  {c['label']:<40} {c['status']['result']:<8} consent {live} until "
                      f"{c['consent']['expires']}  {c['consent']['where']}")
        elif not args.id:
            print("Give a connector id (for add) or a source id.")
            return 1
        elif args.action == "add":
            meta = packages.connectors().get(args.id)
            if not meta:
                print(f"No connector {args.id}. See `tgagent sources connectors`.")
                return 1
            cfg = {"path": args.path, "pattern": args.pattern}
            text = connections.consent_text(meta, {"path": args.path or "?", "pattern": args.pattern or
                                                   meta.get("folder", {}).get("pattern", "*")})
            print(f"Consent for {meta['name']}:")
            for k in ("where", "sees", "can_do", "network", "purpose", "tools", "never"):
                if k in text:
                    print(f"  {k:<8} {text[k] if isinstance(text[k], str) else ', '.join(text[k])}")
            print(f"  until    {args.days} days from today; revoke any time with `tgagent sources revoke <id>`")
            if not args.yes and input("Give this consent? [y/N] ").strip().lower() != "y":
                print("Nothing was added.")
                return 1
            c = connections.add(args.id, cfg, label=args.label or "", expires_days=args.days)
            print(f"Added {c['id']}. Read it now with `tgagent sources refresh {c['id']}`.")
        elif args.action == "refresh":
            c = connections.get(args.id)
            meta = packages.connectors()[c["connector"]]
            opts = {}
            for o in meta.get("refresh_options", []):
                import getpass
                v = getpass.getpass(o["label"] + ": ") if o.get("secret") else input(o["label"] + ": ")
                if v:
                    opts[o["id"]] = v
            r = connections.refresh(args.id, opts, _report)
            print(f"{r['result']}: {r['message']}")
            for f in r.get("files", []):
                print(f"  {f['status']:<8} {f['file']}  {f['detail']}")
        elif args.action == "renew":
            c = connections.renew(args.id, args.days)
            print(f"Consent renewed until {c['consent']['expires']}.")
        elif args.action == "revoke":
            connections.revoke(args.id)
            print("Revoked: the source, its records and any stored sign-in were deleted.")
    elif args.cmd == "ask":
        from . import pipeline, runtime
        if not runtime.is_running(paths.load()):
            print("The small model isn't running. Start it with `tgagent start`.")
            return 1
        r = pipeline.answer(args.question, agent_id=args.agent)
        r.pop("payload", None)
        if "--json" in sys.argv:
            _print(r)
            return 0
        print(f"[{r['agent_name']} agent · {r['route']['intent']} · {r['status'].replace('_', ' ')}]")
        print(r["answer"])
        prov = r.get("provenance")
        if prov:
            print("Based on: " + "; ".join(f"{s['source']} (as of {s['as_of']})" for s in prov["sources"]))
            for w in prov["stale"] + [f"no {t} from any source" for t in prov["missing"]] + prov["broken"]:
                print("Warning: " + w)
        if r.get("masked_question"):
            print("\nWould send (masked):\n" + r["masked_question"] + "\n\n" + r["masked_context"])
            print(f"\nNothing was sent. The exact request is saved in {r.get('outbox')}. "
                  "To send it, use the setup page (tgagent ui).")
    elif args.cmd == "data":
        from . import pipeline
        v = pipeline.snapshot_view(args.agent)          # build (and show) the data before confirming it
        snap = pipeline.confirm_snapshot(args.agent) if args.confirm else None
        print(f"{v['agent_name']}: {(snap or v['status'])['text']}")
        for k, val in v["summary"]:
            print(f"  {k}: {val}")
        for sec in v["sections"]:
            cols = sec["columns"]
            print(f"\n{sec['title']} ({len(sec['rows'])})" + (f"  correctable: {', '.join(sec['editable'])}" if sec["editable"] else ""))
            for r in sec["rows"] if args.all else sec["rows"][:15]:
                mark = " [left out]" if r["excluded"] else (" [corrected: " + ", ".join(r["corrected"]) + "]" if r["corrected"] else "")
                print(f"  {r['id'][:8]}  " + " | ".join(str(r["cells"].get(c[0], ""))[:40] for c in cols) + mark)
            if not args.all and len(sec["rows"]) > 15:
                print(f"  … {len(sec['rows']) - 15} more (use --all)")
        if not args.confirm:
            print(f"\nIf this matches reality: tgagent data {args.agent} --confirm")
    elif args.cmd == "correct":
        from . import corrections, pipeline
        agent = packages_load(args.agent)
        v = pipeline.snapshot_view(args.agent)
        hits = [(sec["type"], r["id"]) for sec in v["sections"] for r in sec["rows"] if r["id"].startswith(args.record)]
        if len(hits) != 1:
            print("No record with that id." if not hits else "That id matches more than one record: give more characters.")
            return 1
        rtype, rid = hits[0]
        if args.undo:
            corrections.undo(rid)
        elif args.exclude or args.include:
            corrections.exclude(agent, rtype, rid, excluded=args.exclude)
        elif args.set and "=" in args.set:
            field, value = args.set.split("=", 1)
            corrections.set_field(agent, rtype, rid, field.strip(), value.strip())
        else:
            print("Say what to do: --set FIELD=VALUE, --exclude, --include or --undo.")
            return 1
        print("Done. Your sources and files weren't changed; `tgagent correct ... --undo` reverses it.")
    elif args.cmd == "audit":
        from . import audit
        for e in audit.tail(args.n):
            print(json.dumps(e, ensure_ascii=False))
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
