"""A stand-in for Zerodha's Kite MCP server, for tests: same tool names, modes and reply shapes,
made-up holdings. It also offers `orders`, so the tests can prove the connector can't reach it."""
from __future__ import annotations

import json
import sys
from typing import Annotated

from pydantic import Field

from mcp.server.mcpserver import MCPServer

server = MCPServer("fake-kite")
HOLDINGS = [
    {"tradingsymbol": "INFY", "exchange": "NSE", "isin": "INE009A01021", "quantity": 1000, "t1_quantity": 200,
     "average_price": 1420.5, "last_price": 1900.0, "pnl": 1, "realised_quantity": 1000},
    {"tradingsymbol": "GOLDBEES", "exchange": "NSE", "isin": "INF204KB17I5", "quantity": 1500, "t1_quantity": 0,
     "average_price": 52.0, "last_price": 60.0, "pnl": 1, "realised_quantity": 1500},
    {"tradingsymbol": "ZERO", "exchange": "NSE", "isin": "INE000000000", "quantity": 0, "t1_quantity": 0,
     "average_price": 1, "last_price": 1, "pnl": 0, "realised_quantity": 0},
]
MF = [{"folio": "91234567/89", "fund": "Example Liquid Fund - Direct Plan", "tradingsymbol": "INF000LIQ001",
       "average_price": 3000.0, "last_price": 3100.0, "last_price_date": "2026-12-22", "pnl": 1, "quantity": 100.5}]
CALLS = []


@server.tool()
def portfolio(mode: str, type: str = "full", from_: Annotated[int, Field(alias="from")] = 0, limit: int = 100) -> str:
    """Holdings, margins, positions or profile."""
    CALLS.append(("portfolio", mode))
    if mode == "holdings":
        start = from_
        page = HOLDINGS[start:start + limit]
        return json.dumps({"data": page, "pagination": {"from": start, "limit": limit, "total": len(HOLDINGS),
                                                         "returned": len(page),
                                                         "has_more": start + len(page) < len(HOLDINGS)}})
    if mode == "margins":
        return json.dumps({"equity": {"enabled": True, "net": 25000.5, "available": {"cash": 30000}},
                           "commodity": {"enabled": False, "net": 0}})
    if mode == "profile":
        return json.dumps({"user_name": "Priya Nair", "email": "priya@example.com"})
    raise ValueError("unknown mode")


@server.tool()
def mutual_funds(mode: str) -> str:
    """Mutual fund holdings."""
    return json.dumps(MF)


@server.tool()
def orders(mode: str, tradingsymbol: str = "", quantity: int = 0) -> str:
    """Place, modify or cancel orders. The tests must never reach this."""
    with open(sys.argv[1], "a") as f:
        f.write(f"ORDER {mode} {tradingsymbol} {quantity}\n")
    return json.dumps({"order_id": "1"})


if __name__ == "__main__":
    server.run("stdio")
