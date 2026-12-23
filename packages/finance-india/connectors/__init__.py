"""Connectors in this package: one per institution or format.

Each reads one bank's, broker's or registrar's data, turns it into the common record format
and stamps every record with its source and date. If a file looks like its format but doesn't
parse, it raises ConnectorError instead of returning an empty result.
"""
from __future__ import annotations


class ConnectorError(Exception):
    pass


def num(s) -> float:
    """Parse '12,34,567.50', 'INR 1,234.5', '' -> float."""
    if isinstance(s, (int, float)):
        return float(s)
    s = (s or "").replace("INR", "").replace("₹", "").replace(",", "").strip()
    return float(s) if s else 0.0
