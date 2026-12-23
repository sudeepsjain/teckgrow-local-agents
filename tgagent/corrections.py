"""Your corrections to the data your sources brought in.

A correction never changes a source or its records. It is kept separately (encrypted) and
applied whenever an agent reads its records: set a field (a transaction's category, a
holding's value) or leave a record out. Each one can be undone, and each is in the activity
log. Agents say which fields can be corrected (BaseAgent.correctable); nothing else can be.
"""
from __future__ import annotations

import threading
from datetime import datetime

from . import audit, paths, store

_LOCK = threading.Lock()


def _file():
    return paths.DATA / "corrections.enc"


def all_corrections() -> dict[str, dict]:
    f = _file()
    return store.read(f) if f.exists() else {}


def _save(c: dict) -> None:
    paths.ensure()
    store.write(_file(), c)


def _check_value(spec, value):
    if spec == "number":
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError("Enter a number.") from None
        if v != v or abs(v) > 1e12:
            raise ValueError("Enter a sensible number.")
        return v
    if isinstance(spec, (list, tuple)):
        if spec and all(isinstance(x, (int, float)) for x in spec):
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError("Choose one of the listed values.") from None
        if value not in spec:
            raise ValueError("Choose one of the listed values.")
        return value
    raise ValueError("That field can't be corrected.")


def set_field(agent, rtype: str, record_id: str, field: str, value, note: str = "") -> dict:
    """Correct one field of one record the agent can see. Only fields the agent declares correctable."""
    spec = (agent.correctable.get(rtype) or {}).get(field)
    if spec is None:
        raise ValueError(f"{agent.name} doesn't allow correcting {field} on {rtype}.")
    _require_record(agent, rtype, record_id)
    value = _check_value(spec, value)
    with _LOCK:
        c = all_corrections()
        e = c.setdefault(record_id, {"type": rtype, "set": {}, "exclude": False})
        e["set"][field] = value
        e["at"], e["by_agent"] = datetime.now().isoformat(timespec="seconds"), agent.ctx.agent_id
        if note:
            e["note"] = note[:200]
        _save(c)
    audit.log("corrected", record=record_id, type=rtype, field=field, agent=agent.ctx.agent_id)
    return e


def exclude(agent, rtype: str, record_id: str, excluded: bool = True) -> dict:
    """Leave a record out of every answer (a duplicate, a transaction that isn't yours), or bring it back."""
    if rtype not in agent.needs:
        raise ValueError(f"{agent.name} doesn't read {rtype}.")
    _require_record(agent, rtype, record_id)
    with _LOCK:
        c = all_corrections()
        e = c.setdefault(record_id, {"type": rtype, "set": {}, "exclude": False})
        e["exclude"] = bool(excluded)
        e["at"], e["by_agent"] = datetime.now().isoformat(timespec="seconds"), agent.ctx.agent_id
        _save(c)
    audit.log("excluded" if excluded else "included", record=record_id, type=rtype, agent=agent.ctx.agent_id)
    return e


def undo(record_id: str) -> None:
    with _LOCK:
        c = all_corrections()
        if c.pop(record_id, None) is not None:
            _save(c)
            audit.log("correction_undone", record=record_id)


def apply(data: dict[str, list], include_excluded: bool = False) -> dict[str, list]:
    """Records with your corrections applied. Corrected records carry `_corrected` (the fields you set);
    left-out ones are dropped, or kept with `_excluded` when include_excluded (to show them for undo)."""
    c = all_corrections()
    if not c:
        return data
    out = {}
    for rtype, rows in data.items():
        kept = []
        for r in rows:
            e = c.get(r.get("_id")) if isinstance(r, dict) else None
            if e:
                r = {**r, **e["set"], "_corrected": sorted(e["set"])}
                if e["exclude"]:
                    if not include_excluded:
                        continue
                    r["_excluded"] = True
            kept.append(r)
        out[rtype] = kept
    return out


def _require_record(agent, rtype: str, record_id: str) -> None:
    from . import connections, records
    rows = records.load([rtype], connections.live(), corrected=False).get(rtype, [])
    if not any(isinstance(r, dict) and r.get("_id") == record_id for r in rows):
        raise ValueError("That record isn't in this agent's data any more. Refresh the page.")
