"""One append-only, readable history: what was accessed, by whom, for what, and what was done.

Every consent, fetch, revocation, routing decision and send is recorded here. Entries hold
counts and labels, never the data itself.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime

from . import paths

_LOCK = threading.Lock()


def log(event: str, **fields) -> None:
    paths.ensure()
    line = json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "event": event, **fields}, default=str)
    with _LOCK, paths.AUDIT.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def tail(n: int = 50, **match) -> list[dict]:
    if not paths.AUDIT.exists():
        return []
    rows = [json.loads(x) for x in paths.AUDIT.read_text(encoding="utf-8").splitlines() if x.strip()]
    rows = [r for r in rows if all(r.get(k) == v for k, v in match.items())]
    return rows[-n:]
