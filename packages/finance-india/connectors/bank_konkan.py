"""Konkan Co-op Bank (made-up) statement: CSV, preamble rows, dd-Mon-yyyy dates, Indian digit grouping."""
from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path

NAME = "Konkan Co-op Bank"
HEADER = ["Txn Date", "Description", "Debit", "Credit", "Balance"]


def detect(path: Path) -> bool:
    if path.suffix.lower() != ".csv":
        return False
    return path.read_text(encoding="utf-8", errors="replace")[:60].startswith("Konkan Co-operative Bank")


def parse(path: Path, options: dict | None = None) -> dict:
    from . import ConnectorError, num

    rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
    meta = {}
    for r in rows[:4]:
        for cell in r:
            if m := re.match(r"A/c No:\s*(\d+)", cell):
                meta["account"] = m.group(1)
            if m := re.match(r"Name:\s*(.+)", cell):
                meta["holder"] = m.group(1).strip()
    try:
        start = rows.index(HEADER)
    except ValueError:
        raise ConnectorError(f"{NAME}: header row {HEADER} not found in {path.name}; the format may have changed")
    account = meta.get("account", "unknown")
    txns = []
    for i, r in enumerate(rows[start + 1:]):
        if len(r) < 5 or not r[0]:
            continue
        d = datetime.strptime(r[0], "%d-%b-%Y").date()
        txns.append({
            "id": f"konkan-{account[-4:]}-{i:04d}", "source": path.name, "institution": NAME,
            "account": account, "date": d.isoformat(), "narration": r[1], "ref": "",
            "amount": round(num(r[3]) - num(r[2]), 2), "balance": num(r[4]),
        })
    if not txns:
        raise ConnectorError(f"{NAME}: no transactions found in {path.name}")
    return {
        "transactions": txns,
        "accounts": [{"institution": NAME, "account": account, "type": "savings",
                      "balance": txns[-1]["balance"], "as_of": txns[-1]["date"], "source": path.name}],
        "identifiers": [v for v in (account, meta.get("holder")) if v],
    }
