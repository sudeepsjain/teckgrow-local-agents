"""The chat: your questions, the answers, and what your routines found, encrypted on this machine.

Each item is one exchange: the question, which agent you asked (or "any"), the full result,
and, if you approved a hard question, what the large model sent back. Clearing the chat
deletes the file; the activity log keeps its counts-only record.
"""
from __future__ import annotations

import secrets
import threading
from datetime import datetime
from pathlib import Path

from . import paths, store

KEEP = 200
_LOCK = threading.Lock()


def _file() -> Path:
    return paths.DATA / "chat.enc"


def history() -> list[dict]:
    f = _file()
    return store.read(f) if f.exists() else []


def add(kind: str, question: str, result: dict, **extra) -> dict:
    item = {"id": secrets.token_hex(6), "at": datetime.now().isoformat(timespec="seconds"), "kind": kind,
            "question": question, "result": result, **extra}
    with _LOCK:
        items = (history() + [item])[-KEEP:]
        store.write(_file(), items)
    return item


def update(item_id: str, **changes) -> dict | None:
    with _LOCK:
        items = history()
        for it in items:
            if it["id"] == item_id:
                it.update(changes)
                store.write(_file(), items)
                return it
    return None


def find_pending(pending_id: str) -> dict | None:
    return next((it for it in reversed(history()) if (it.get("result") or {}).get("pending_id") == pending_id), None)


def clear() -> None:
    with _LOCK:
        _file().unlink(missing_ok=True)
