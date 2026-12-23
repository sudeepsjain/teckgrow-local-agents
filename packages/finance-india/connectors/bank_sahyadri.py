"""Sahyadri Bank (made-up) savings statement, CSV with a short preamble."""
from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path

NAME = "Sahyadri Bank"
HEADER = ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]


def detect(path: Path) -> bool:
    if path.suffix.lower() != ".csv":
        return False
    head = path.read_text(encoding="utf-8", errors="replace")[:200]
    return head.startswith("Sahyadri Bank")


def parse(path: Path, options: dict | None = None) -> dict:
    from . import ConnectorError, num

    lines = path.read_text(encoding="utf-8").splitlines()
    meta = {}
    for ln in lines[:6]:
        if m := re.match(r"Account No\s*:\s*(\d+)", ln):
            meta["account"] = m.group(1)
        if m := re.match(r"Account Holder\s*:\s*(.+)", ln):
            meta["holder"] = m.group(1).strip()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.startswith("Date,Narration"))
    except StopIteration:
        raise ConnectorError(f"{NAME}: header row not found in {path.name}; the format may have changed")
    rows = list(csv.reader(lines[start:]))
    if rows[0] != HEADER:
        raise ConnectorError(f"{NAME}: unexpected columns {rows[0]}; the format may have changed")
    account = meta.get("account", "unknown")
    txns = []
    for i, r in enumerate(rows[1:]):
        if not r or not r[0].strip():
            continue
        d = datetime.strptime(r[0], "%d/%m/%y").date()
        amt = num(r[5]) - num(r[4])
        txns.append({
            "id": f"sahyadri-{account[-4:]}-{i:04d}", "source": path.name, "institution": NAME,
            "account": account, "date": d.isoformat(), "narration": r[1], "ref": r[2],
            "amount": round(amt, 2), "balance": num(r[6]),
        })
    if not txns:
        raise ConnectorError(f"{NAME}: no transactions found in {path.name}")
    return {
        "transactions": txns,
        "accounts": [{"institution": NAME, "account": account, "type": "savings",
                      "balance": txns[-1]["balance"], "as_of": txns[-1]["date"], "source": path.name}],
        "identifiers": [v for v in (account, meta.get("holder")) if v],
    }
