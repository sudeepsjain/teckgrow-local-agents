"""One connector agent per institution.

Each connector reads one bank's, broker's or registrar's format, turns it into the
common record format and stamps every record with its source file and date. If a
file looks like its format but doesn't parse, it raises ConnectorError instead of
returning an empty result.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import bank_konkan, bank_sahyadri, broker_kite, funds_cas, manual

CONNECTORS = [bank_sahyadri, bank_konkan, broker_kite, funds_cas, manual]


class ConnectorError(Exception):
    pass


def num(s: str) -> float:
    """Parse '12,34,567.50', 'INR 1,234.5', '' -> float."""
    s = (s or "").replace("INR", "").replace("₹", "").replace(",", "").strip()
    return float(s) if s else 0.0


def pick(path: Path):
    for c in CONNECTORS:
        if c.detect(path):
            return c
    return None


ACCOUNT_RE = re.compile(r"\d{6,}")
