"""Film diary and watchlist (CSV), read on your machine.

diary.csv:     title, year, genres (separated by |), rating (1-5), watched_on (YYYY-MM-DD),
               watched_with (separated by ;), notes
watchlist.csv: title, year, genres, added_on, suggested_by

Notes are free text you or an app wrote; anything in them addressed to an AI is removed
before the records are saved.
"""
from __future__ import annotations

import csv
from pathlib import Path

from tgagent import guard


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _cols(path: Path) -> set[str]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return set(next(csv.reader(f), []))


def detect(path: Path) -> bool:
    if path.suffix.lower() != ".csv":
        return False
    cols = _cols(path)
    return {"title", "rating", "watched_on"} <= cols or {"title", "added_on"} <= cols


def _genres(s: str) -> list[str]:
    return [g.strip() for g in (s or "").split("|") if g.strip()]


def parse(path: Path, options: dict | None = None) -> dict:
    rows = _rows(path)
    if not rows:
        raise ValueError(f"{path.name} has no rows")
    if "rating" in rows[0]:
        films, flags = [], []
        for r in rows:
            note, f = guard.sanitise(r.get("notes", ""), source=path.name)
            flags += f
            films.append({"title": r["title"].strip(), "year": int(r.get("year") or 0), "genres": _genres(r.get("genres")),
                          "rating": float(r["rating"]), "watched_on": r["watched_on"],
                          "watched_with": [p.strip() for p in (r.get("watched_with") or "").split(";") if p.strip()],
                          "notes": note, "note_held_back": bool(f)})
        return {"films": films}
    return {"watchlist": [{"title": r["title"].strip(), "year": int(r.get("year") or 0), "genres": _genres(r.get("genres")),
                           "added_on": r["added_on"], "suggested_by": (r.get("suggested_by") or "").strip()}
                          for r in rows]}
