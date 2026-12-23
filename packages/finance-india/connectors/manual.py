"""Assets and liabilities typed in by the user (EPF, NPS, loans), and the profile."""
from __future__ import annotations

import csv
import json
from pathlib import Path

NAME = "Manual entries"


def detect(path: Path) -> bool:
    return path.name in ("manual_assets.csv", "profile.json")


def parse(path: Path, options: dict | None = None) -> dict:
    from . import ConnectorError, num

    if path.name == "profile.json":
        prof = json.loads(path.read_text(encoding="utf-8"))
        ids = [prof.get(k) for k in ("name", "pan", "email", "mobile", "address", "employer")]
        ids += prof.get("known_people", [])
        return {"profile": prof, "identifiers": [i for i in ids if i]}
    rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
    if not rows or "value" not in rows[0]:
        raise ConnectorError(f"{NAME}: {path.name} needs columns kind,name,asset_class,value,as_of")
    assets, liabilities = [], []
    for r in rows:
        rec = {"name": r["name"], "asset_class": r["asset_class"], "value": num(r["value"]),
               "as_of": r["as_of"], "source": path.name, "note": r.get("note", "")}
        (liabilities if r["kind"] == "liability" else assets).append(rec)
    return {"assets": assets, "liabilities": liabilities, "identifiers": []}
