"""Fetch historical candles from Fyers in API-sized chunks."""
from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd

from tgpt.fyers.ratelimit import RateLimiter

IST = ZoneInfo("Asia/Kolkata")

INTRADAY_RESOLUTIONS = {"1", "2", "3", "5", "10", "15", "20", "30", "45", "60", "120", "180", "240"}
DAILY_RESOLUTIONS = {"D", "1D", "1W", "1M"}
# Fyers: up to 100 days per request for minute resolutions, 366 for daily and above.
MAX_DAYS = {"intraday": 100, "daily": 366}
# Minute data is available from this date (Fyers docs).
INTRADAY_START = date(2017, 7, 3)

CANDLE_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]


class FyersError(RuntimeError):
    pass


class RateLimited(FyersError):
    """Raised to stop early: repeated per-minute breaches get the account blocked for the day."""


class AuthError(FyersError):
    pass


def max_days_for(resolution: str) -> int:
    if resolution in INTRADAY_RESOLUTIONS:
        return MAX_DAYS["intraday"]
    if resolution in DAILY_RESOLUTIONS:
        return MAX_DAYS["daily"]
    raise ValueError(f"Unsupported resolution {resolution!r}")


def date_chunks(start: date, end: date, max_days: int) -> list[tuple[date, date]]:
    """Split [start, end] into inclusive ranges that each span fewer than max_days days."""
    if end < start:
        return []
    span = timedelta(days=max_days - 1)
    chunks, cur = [], start
    while cur <= end:
        stop = min(cur + span, end)
        chunks.append((cur, stop))
        cur = stop + timedelta(days=1)
    return chunks


def candles_to_frame(candles: list[list], with_oi: bool = False) -> pd.DataFrame:
    cols = CANDLE_COLUMNS + (["oi"] if with_oi else [])
    if not candles:
        df = pd.DataFrame({c: pd.Series(dtype="float64") for c in cols})
        df["ts"] = pd.Series(dtype="datetime64[ns, Asia/Kolkata]")
        return df
    df = pd.DataFrame([row[: len(cols)] for row in candles], columns=cols)
    df["ts"] = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert(IST)
    for c in cols[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    return df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


def _is_auth_error(resp: dict) -> bool:
    msg = str(resp.get("message", "")).lower()
    return resp.get("code") in (401, 403, -401, -403, -15, -16, -17) or "token" in msg or "authenticate" in msg


class HistoryClient:
    def __init__(
        self,
        fyers,
        limiter: RateLimiter,
        max_retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.fyers = fyers
        self.limiter = limiter
        self.max_retries = max_retries
        self.sleep = sleep
        self.rate_limit_hits = 0

    def fetch_chunk(self, symbol: str, resolution: str, frm: date, to: date, with_oi: bool = False) -> list[list]:
        payload = {
            "symbol": symbol,
            "resolution": resolution,
            "date_format": "1",
            "range_from": frm.isoformat(),
            "range_to": to.isoformat(),
            "cont_flag": "1",
        }
        if with_oi:
            payload["oi_flag"] = "1"

        resp = self.call("history", payload, f"{symbol} {frm}..{to}")
        return resp.get("candles") or []

    def call(self, method: str, payload: dict, what: str) -> dict:
        """Call any Fyers data method with rate limiting, retries and clear errors.
        Returns the response dict for status ok / no_data (code 200 counts as ok)."""
        last = None
        for attempt in range(self.max_retries):
            self.limiter.acquire()
            try:
                resp = getattr(self.fyers, method)(data=payload)
            except Exception as exc:  # network hiccup
                last = exc
                self.sleep(2 * 2**attempt)
                continue
            if not isinstance(resp, dict):
                last = resp
                self.sleep(2 * 2**attempt)
                continue
            status = resp.get("s")
            if status in ("ok", "no_data"):
                return resp
            last = resp
            code = resp.get("code")
            if code in (429, -429) or "limit" in str(resp.get("message", "")).lower():
                self.rate_limit_hits += 1
                if self.rate_limit_hits >= 2:
                    raise RateLimited(
                        "Hit the Fyers rate limit twice. Stopping so the account isn't blocked for the day; "
                        "re-run later and finished work will be skipped."
                    )
                self.sleep(65)  # let the per-minute window clear
                continue
            if _is_auth_error(resp):
                raise AuthError(f"Fyers auth failed ({resp}). Run: python -m tgpt fyers-login")
            if isinstance(code, int) and code >= 500:
                self.sleep(2 * 2**attempt)
                continue
            raise FyersError(f"{what}: {resp}")
        raise FyersError(f"{what}: gave up after {self.max_retries} tries; last response {last!r}")
