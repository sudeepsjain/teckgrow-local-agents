"""The records your sources bring in, encrypted, one file per source.

Every record is stamped with the source (connection) it came from, a stable id and, where
the source gives one, the date it is "as of". Agents never read a source directly: they ask
for record types, and get only the types they declared, from sources whose consent is live.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime

from . import paths, store


def _file(conn_id: str):
    return paths.RECORDS / f"{conn_id}.enc"


def stamp(conn: dict, records: dict[str, list]) -> dict[str, list]:
    out = {}
    for rtype, rows in records.items():
        stamped = []
        for r in rows:
            if isinstance(r, dict):
                r = dict(r)
                body = json.dumps(r, sort_keys=True, default=str)
                r["_id"] = hashlib.sha1(f"{conn['id']}|{rtype}|{body}".encode()).hexdigest()[:16]
                r["_conn"] = conn["id"]
                r["_source"] = conn["label"]
            stamped.append(r)
        out[rtype] = stamped
    return out


def save(conn: dict, records: dict[str, list]) -> None:
    store.write(_file(conn["id"]), {"saved_at": datetime.now().isoformat(timespec="seconds"),
                                    "records": stamp(conn, records)})


def delete(conn_id: str) -> bool:
    f = _file(conn_id)
    if f.exists():
        f.unlink()
        return True
    return False


def exists(conn_id: str) -> bool:
    return _file(conn_id).exists()


def counts(conn_id: str) -> dict[str, int]:
    if not exists(conn_id):
        return {}
    return {k: len(v) for k, v in store.read(_file(conn_id))["records"].items()}


def load(types: list[str], conns: list[dict], corrected: bool = True, include_excluded: bool = False) -> dict[str, list]:
    """Records of the given types from the given (live) connections, with your corrections applied.
    Nothing else is returned."""
    out: dict[str, list] = {t: [] for t in types}
    for c in conns:
        if not exists(c["id"]):
            continue
        recs = store.read(_file(c["id"]))["records"]
        for t in types:
            out[t].extend(recs.get(t, []))
    if corrected:
        from . import corrections
        out = corrections.apply(out, include_excluded=include_excluded)
    return out


def _as_of(r) -> str | None:
    if not isinstance(r, dict):
        return None
    for k in ("as_of", "date", "watched_on"):
        v = r.get(k)
        if isinstance(v, str) and len(v) >= 10 and v[4] == "-":
            return v[:10]
    return None


def provenance(data: dict[str, list], needs: list[str], conns: list[dict], stale_days: int | None = 60,
               today: date | None = None) -> dict:
    """Where the records came from, how old they are, and what is missing or broken.
    The explanation has to say so, so this goes into the facts the small model sees."""
    today = today or date.today()
    by_conn: dict[str, dict] = {}
    for rtype, rows in data.items():
        for r in rows:
            if not isinstance(r, dict) or "_conn" not in r:
                continue
            e = by_conn.setdefault(r["_conn"], {"source": r["_source"], "types": set(), "as_of": None})
            e["types"].add(rtype)
            a = _as_of(r)
            if a and (e["as_of"] is None or a > e["as_of"]):
                e["as_of"] = a
    sources, stale = [], []
    for cid, e in by_conn.items():
        sources.append({"source": e["source"], "types": sorted(e["types"]), "as_of": e["as_of"] or "unknown"})
        if stale_days and e["as_of"] and (today - date.fromisoformat(e["as_of"])).days > stale_days:
            stale.append(f"{e['source']} is from {e['as_of']}")
    status = {c["id"]: c.get("status", {}) for c in conns}
    broken = [c["label"] for c in conns if status[c["id"]].get("result") == "broken"]
    missing = [t for t in needs if t not in ("identifiers",) and not data.get(t)]
    return {"sources": sorted(sources, key=lambda s: s["source"]), "stale": stale, "missing": missing,
            "broken": broken}
