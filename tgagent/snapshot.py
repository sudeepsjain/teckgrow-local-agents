"""Confirming that an agent's picture of your data matches reality.

The first phase of the roadmap ends when you confirm the snapshot: you look at what an agent
sees (with your corrections), and say "this is right". The confirmation is tied to a
fingerprint of exactly those records and corrections, so new or changed data shows up as
"changed since you confirmed" until you look again.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from . import audit, corrections, paths, store


def _file():
    return paths.DATA / "confirmations.enc"


def _all() -> dict:
    f = _file()
    return store.read(f) if f.exists() else {}


def fingerprint(raw: dict[str, list]) -> str:
    """Raw records (ids change when content changes) plus the corrections that apply to them."""
    ids = sorted(r["_id"] for rows in raw.values() for r in rows if isinstance(r, dict) and "_id" in r)
    c = corrections.all_corrections()
    mine = {i: c[i] for i in ids if i in c}
    body = json.dumps({"ids": ids, "corr": {i: [e["set"], e["exclude"]] for i, e in mine.items()}},
                      sort_keys=True, default=str)
    return hashlib.sha1(body.encode()).hexdigest()


def status(agent_id: str, raw: dict[str, list]) -> dict:
    e = _all().get(agent_id)
    if not e:
        return {"state": "unconfirmed", "text": "You haven't confirmed this data yet."}
    if e["fingerprint"] == fingerprint(raw):
        return {"state": "confirmed", "at": e["at"], "text": f"You confirmed this data on {e['at'][:10]}."}
    return {"state": "changed", "at": e["at"],
            "text": f"New or changed data since you confirmed it on {e['at'][:10]}. Check it again."}


def confirm(agent_id: str, raw: dict[str, list]) -> dict:
    allc = _all()
    allc[agent_id] = {"at": datetime.now().isoformat(timespec="seconds"), "fingerprint": fingerprint(raw)}
    paths.ensure()
    store.write(_file(), allc)
    audit.log("snapshot_confirmed", agent=agent_id,
              records=sum(len(v) for v in raw.values()))
    return status(agent_id, raw)
