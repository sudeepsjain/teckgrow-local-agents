"""Consolidated Account Statement (CAS) PDF, password-protected, parsed on the device.

Real CAMS/KFintech statements have a richer layout; for those, the open-source
`casparser` library is the better parser (run locally, never a hosted service).
This connector reads the layout of the made-up sample statement.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from pypdf import PdfReader

NAME = "CAS (mutual funds)"

SCHEME_RE = re.compile(r"^(?P<code>[A-Z0-9]+-[A-Z]+) - (?P<name>.+?)\s+ISIN: (?P<isin>\S+)")
FOLIO_RE = re.compile(r"Folio No: (?P<folio>[\d /]+?)\s{2,}")
CLOSE_RE = re.compile(r"Closing Unit Balance: (?P<units>[\d,.]+)\s+NAV on (?P<date>[\d\w-]+): INR (?P<nav>[\d,.]+)\s+"
                      r"Cost Value: INR (?P<cost>[\d,.]+)\s+Market Value: INR (?P<mv>[\d,.]+)")
TXN_RE = re.compile(r"^(?P<date>\d{2}-\w{3}-\d{4})\s+Systematic Investment Purchase\s+(?P<amt>[\d,.]+)\s+(?P<units>[\d.]+)")


def detect(path: Path) -> bool:
    return path.suffix.lower() == ".pdf" and path.name.lower().startswith("cas")


def asset_class(name: str) -> tuple[str, str]:
    n = name.lower()
    if "liquid" in n:
        return "debt", "Liquid"
    if "debt" in n or "duration" in n or "gilt" in n:
        return "debt", "Debt"
    if "elss" in n:
        return "equity", "ELSS (tax saver)"
    if "index" in n or "nifty" in n:
        return "equity", "Index (diversified)"
    return "equity", "Diversified equity"


def parse(path: Path, options: dict | None = None) -> dict:
    from . import ConnectorError, num

    password = (options or {}).get("password")

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        if not password:
            raise ConnectorError(f"{NAME}: {path.name} is password-protected; enter its password when you refresh this source")
        if not reader.decrypt(password):
            raise ConnectorError(f"{NAME}: wrong password for {path.name}")
    lines = [ln.strip() for page in reader.pages for ln in (page.extract_text() or "").splitlines()]
    holdings, purchases, identifiers = [], [], []
    folio = scheme = None
    for ln in lines:
        if m := FOLIO_RE.search(ln + "  "):
            folio = m.group("folio").strip()
            identifiers.append(folio.split("/")[0].strip())
        elif m := SCHEME_RE.match(ln):
            scheme = m.groupdict()
        elif (m := TXN_RE.match(ln)) and scheme:
            purchases.append({"code": scheme["code"], "date": datetime.strptime(m["date"], "%d-%b-%Y").date().isoformat(),
                              "amount": num(m["amt"]), "units": num(m["units"]), "source": path.name})
        elif (m := CLOSE_RE.search(ln)) and scheme:
            cls, sector = asset_class(scheme["name"])
            holdings.append({
                "source": path.name, "institution": NAME, "kind": "fund", "symbol": scheme["code"],
                "name": scheme["name"], "isin": scheme["isin"], "folio": folio,
                "units": num(m["units"]), "price": num(m["nav"]), "value": num(m["mv"]), "cost": num(m["cost"]),
                "as_of": datetime.strptime(m["date"], "%d-%b-%Y").date().isoformat(),
                "asset_class": cls, "sector": sector,
            })
            scheme = None
        elif m := re.match(r"PAN: ([A-Z]{5}\d{4}[A-Z])$", ln):
            identifiers.append(m.group(1))
        elif m := re.match(r"Email Id: (\S+)\s+Mobile: (.+)$", ln):
            identifiers += [m.group(1), m.group(2).strip()]
    if not holdings:
        raise ConnectorError(f"{NAME}: no scheme balances found in {path.name}; the layout may have changed")
    return {"holdings": holdings, "sip_purchases": purchases, "identifiers": identifiers}
