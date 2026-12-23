"""Bank statements (CSV): one module per bank layout. This version knows the two sample banks."""
from __future__ import annotations

from pathlib import Path

from . import bank_konkan, bank_sahyadri

LAYOUTS = [bank_sahyadri, bank_konkan]


def _which(path: Path):
    return next((b for b in LAYOUTS if b.detect(path)), None)


def detect(path: Path) -> bool:
    return path.suffix.lower() == ".csv" and _which(path) is not None


def parse(path: Path, options: dict | None = None) -> dict:
    return _which(path).parse(path, options)
