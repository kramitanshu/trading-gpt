"""Parse Fyers option symbols.

Monthly: NSE:NIFTY25MAR23000CE      -> NIFTY, 2025-03, strike 23000, CE
Weekly:  NSE:NIFTY2611325500CE      -> NIFTY, 26 / month code 1 / day 13, strike 25500, CE
Weekly month codes: 1-9 = Jan-Sep, O = Oct, N = Nov, D = Dec.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_RE = re.compile(
    r"^(?P<ex>[A-Z]+):(?P<name>[A-Z&\-]+?)(?P<yy>\d{2})"
    r"(?:(?P<mon>JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)|(?P<m>[1-9OND])(?P<dd>\d{2}))"
    r"(?P<strike>\d+(?:\.\d+)?)(?P<typ>CE|PE)$"
)


@dataclass(frozen=True)
class OptionSymbol:
    symbol: str
    name: str
    strike: float
    typ: str          # "CE" or "PE"
    weekly: bool


def parse(symbol: str) -> OptionSymbol | None:
    m = _RE.match(symbol.strip().upper())
    if not m:
        return None
    return OptionSymbol(symbol=symbol, name=m["name"], strike=float(m["strike"]), typ=m["typ"],
                        weekly=m["mon"] is None)


def strike_step(strikes: list[float]) -> float:
    s = sorted(set(strikes))
    diffs = [b - a for a, b in zip(s, s[1:]) if b > a]
    if not diffs:
        return 50.0
    diffs.sort()
    return diffs[len(diffs) // 4]  # a low quantile: the common step, robust to gaps
