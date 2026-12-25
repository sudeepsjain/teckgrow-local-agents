"""Routines: questions you want asked on a schedule, such as "What did I spend this month?" on the
last day of each month.

A routine is just a question, an agent (or any agent, chosen by the orchestrator) and a time.
It runs exactly as if you had typed it into the chat, and the answer appears there.

What a routine can't do:
  - act. A request to buy, sell or move money is refused when you create the routine, and
    again by the orchestrator if it ever reaches it;
  - send anything to a large model by itself. A hard question is masked and waits in the chat,
    where its answer has a button to ask the large model.

Routines run while TeckGrow Private AI is open. If it was closed at the scheduled time, the
routine runs once when you next open it, marked late, rather than once for every time missed.
"""
from __future__ import annotations

import calendar
import re
import secrets
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import audit, authority, chat, packages, paths, store

EVERY = ("day", "week", "month")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
AT_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
LATE_AFTER = timedelta(minutes=15)
_LOCK = threading.RLock()


class RoutineError(ValueError):
    pass


def _file() -> Path:
    return paths.DATA / "routines.enc"


def all_routines() -> list[dict]:
    f = _file()
    return store.read(f) if f.exists() else []


def _save(items: list[dict]) -> None:
    store.write(_file(), items)


def get(rid: str) -> dict:
    r = next((x for x in all_routines() if x["id"] == rid), None)
    if not r:
        raise RoutineError("That routine doesn't exist.")
    return r


def next_run(r: dict, after: datetime) -> datetime:
    """The first scheduled time strictly after `after`."""
    hh, mm = (int(x) for x in r["at"].split(":"))
    at = after.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if r["every"] == "day":
        return at if at > after else at + timedelta(days=1)
    if r["every"] == "week":
        at += timedelta(days=(r["weekday"] - after.weekday()) % 7)
        return at if at > after else at + timedelta(days=7)
    y, m = after.year, after.month
    for _ in range(3):
        cand = at.replace(year=y, month=m, day=min(r["day"], calendar.monthrange(y, m)[1]))
        if cand > after:
            return cand
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    raise AssertionError("unreachable")


def describe(r: dict) -> str:
    if r["every"] == "day":
        return f"Every day at {r['at']}"
    if r["every"] == "week":
        return f"Every {WEEKDAYS[r['weekday']]} at {r['at']}"
    return f"On day {r['day']} of every month at {r['at']}"


def _clean(name: str, question: str, agent: str, every: str, at: str, weekday, day) -> dict:
    question = (question or "").strip()
    if not question:
        raise RoutineError("Type the question the routine should ask.")
    if len(question) > 500:
        raise RoutineError("Keep the question under 500 characters.")
    if authority.is_action_request(question):
        raise RoutineError(authority.PHRASE + " A routine can only ask questions about your data; it can't "
                           "buy, sell, pay or move anything.")
    if agent and agent not in packages.agents_meta():
        raise RoutineError("That agent isn't installed.")
    if every not in EVERY:
        raise RoutineError("Choose every day, week or month.")
    if not AT_RE.match(at or ""):
        raise RoutineError("Give the time as HH:MM, such as 09:00.")
    weekday, day = int(weekday or 0), int(day or 1)
    if not 0 <= weekday <= 6 or not 1 <= day <= 31:
        raise RoutineError("Choose a weekday, or a day of the month from 1 to 31.")
    return {"name": (name or "").strip()[:80] or question[:60], "question": question, "agent": agent or "",
            "every": every, "at": at, "weekday": weekday, "day": day}


def add(name: str, question: str, agent: str = "", every: str = "week", at: str = "09:00", weekday=0, day=1,
        now: datetime | None = None) -> dict:
    now = now or datetime.now()
    r = {"id": secrets.token_hex(4), **_clean(name, question, agent, every, at, weekday, day), "enabled": True,
         "created": now.isoformat(timespec="seconds"), "last_run": None, "last_status": None, "last_item": None}
    r["next_run"] = next_run(r, now).isoformat(timespec="minutes")
    with _LOCK:
        _save(all_routines() + [r])
    audit.log("routine_added", routine=r["id"], schedule=describe(r), agent=r["agent"] or "any")
    return r


def update(rid: str, now: datetime | None = None, **changes) -> dict:
    now = now or datetime.now()
    with _LOCK:
        items = all_routines()
        r = next((x for x in items if x["id"] == rid), None)
        if not r:
            raise RoutineError("That routine doesn't exist.")
        if "enabled" in changes:
            r["enabled"] = bool(changes.pop("enabled"))
        if changes:
            r.update(_clean(**{k: changes.get(k, r[k]) for k in
                               ("name", "question", "agent", "every", "at", "weekday", "day")}))
        r["next_run"] = next_run(r, now).isoformat(timespec="minutes")
        _save(items)
    audit.log("routine_changed", routine=rid, schedule=describe(r), enabled=r["enabled"])
    return r


def remove(rid: str) -> None:
    with _LOCK:
        items = all_routines()
        if not any(x["id"] == rid for x in items):
            raise RoutineError("That routine doesn't exist.")
        _save([x for x in items if x["id"] != rid])
    audit.log("routine_removed", routine=rid)


def due(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    return [r for r in all_routines() if r["enabled"] and datetime.fromisoformat(r["next_run"]) <= now]


def run(rid: str, now: datetime | None = None, late: bool = False, answer=None) -> dict:
    """Ask the routine's question now, put the answer in the chat, and schedule the next run."""
    from . import pipeline
    now = now or datetime.now()
    r = get(rid)
    try:
        result = (answer or pipeline.answer)(r["question"], agent_id=r["agent"] or None)
    except Exception as e:                       # recorded in the chat, so a failing routine is seen
        result = {"status": "error", "answer": f"The routine couldn't run: {e}", "route": {}}
    item = chat.add("routine", r["question"], result, routine={"id": rid, "name": r["name"], "schedule": describe(r)},
                    agent_choice=r["agent"], late=late)
    with _LOCK:
        items = all_routines()
        for x in items:
            if x["id"] == rid:
                x.update(last_run=now.isoformat(timespec="minutes"), last_status=result.get("status"),
                         last_item=item["id"], next_run=next_run(x, now).isoformat(timespec="minutes"))
        _save(items)
    audit.log("routine_ran", routine=rid, status=result.get("status"), agent=result.get("agent"), late=late)
    return item


def run_due(now: datetime | None = None, answer=None) -> list[dict]:
    now = now or datetime.now()
    out = []
    for r in due(now):
        late = now - datetime.fromisoformat(r["next_run"]) > LATE_AFTER
        out.append(run(r["id"], now=now, late=late, answer=answer))
    return out
