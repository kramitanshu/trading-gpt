"""Download expired Nifty / Bank Nifty option contracts with the Fyers Expired F&O Data API.

For each expiry:
  1. expiry_dates                  -> list of expiries for the underlying (NSE data from Oct 2018)
  2. history_underlying_symbols    -> every option contract of that expiry
  3. choose strikes: the spot range over the study window (last N trading days up to expiry),
     widened by K strike steps on each side ("10 strikes up, 10 down")
  4. fno_historical_data           -> 1-minute candles with open interest, IV and Greeks
Files: data/options/<UNDERLYING>/<expiry>/<symbol>.parquet (empty file = Fyers had no data).
Resumable: contracts already on disk are skipped.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from tgpt.fyers.history import AuthError, FyersError, HistoryClient, RateLimited
from tgpt.fyers.store import safe_symbol
from tgpt.options.symbols import parse, strike_step

IST = "Asia/Kolkata"


def expiries(client: HistoryClient, underlying: str, start: date, end: date) -> list[date]:
    out: set[date] = set()
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=365), end)
        resp = client.call("expiry_dates", {"symbol": underlying, "range_from": cur.isoformat(),
                                            "range_to": stop.isoformat(), "date_format": "1"},
                           f"expiry dates {underlying} {cur}..{stop}")
        opts = ((resp.get("data") or {}).get("expiry_dates") or {}).get("options") or []
        out.update(date.fromisoformat(d) for d in opts)
        cur = stop + timedelta(days=1)
    return sorted(d for d in out if start <= d <= end)


def contracts(client: HistoryClient, underlying: str, expiry: date) -> list[str]:
    resp = client.call("history_underlying_symbols", {"symbol": underlying, "expiry_date": expiry.isoformat()},
                       f"contracts {underlying} {expiry}")
    return list(((resp.get("data") or {}).get("contracts") or {}).get("options") or [])


def candles_frame(resp: dict) -> pd.DataFrame:
    default = ["timestamp", "open", "high", "low", "close", "volume", "open_interest", "implied_volatility",
               "delta", "gamma", "theta", "vega"]
    cols = list(resp.get("columns") or default)
    rows = resp.get("candles") or []
    if rows and len(rows[0]) > len(cols):  # no column list sent: use the documented order
        cols = default[: len(rows[0])]
    cols = ["iv" if c in ("implied_volatility", "iv") else ("oi" if c == "open_interest" else c) for c in cols]
    df = pd.DataFrame(rows, columns=cols[: len(rows[0])] if rows else cols)
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df.pop("timestamp"), unit="s", utc=True).dt.tz_convert(IST)
    for c in df.columns:
        if c != "ts":
            df[c] = pd.to_numeric(df[c], errors="coerce").astype("float32")
    return df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


def choose_strikes(symbols: list[str], spot_lo: float, spot_hi: float, k: int) -> list[str]:
    parsed = [p for p in (parse(s) for s in symbols) if p]
    if not parsed:
        return []
    step = strike_step([p.strike for p in parsed])
    lo, hi = spot_lo - k * step, spot_hi + k * step
    return [p.symbol for p in parsed if lo <= p.strike <= hi]


@dataclass
class OptionDownloadSummary:
    expiries: int = 0
    contracts: int = 0
    fetched: int = 0
    skipped: int = 0
    empty: int = 0
    failed: list[str] = field(default_factory=list)
    no_spot: list[str] = field(default_factory=list)


def download_options(client: HistoryClient, root: Path, underlying: str, spot_1min: pd.DataFrame,
                     start: date, end: date, days_before: int = 3, strikes_each_side: int = 10,
                     resolution: str = "1", progress: Callable[[str], None] = print) -> OptionDownloadSummary:
    summ = OptionDownloadSummary()
    spot = spot_1min.copy()
    spot["date"] = pd.to_datetime(spot["ts"]).dt.date
    trading_days = sorted(spot["date"].unique())
    under_dir = root / "options" / safe_symbol(underlying)
    exps = expiries(client, underlying, start, end)
    progress(f"{underlying}: {len(exps)} expiries between {start} and {end}")
    for exp in exps:
        window = [d for d in trading_days if d <= exp][-days_before:]
        if not window or window[-1] < exp - timedelta(days=7):
            summ.no_spot.append(str(exp))
            continue
        summ.expiries += 1
        sp = spot[spot["date"].isin(window)]
        exp_dir = under_dir / exp.isoformat()
        exp_dir.mkdir(parents=True, exist_ok=True)
        chosen = choose_strikes(contracts(client, underlying, exp), float(sp["low"].min()), float(sp["high"].max()),
                                strikes_each_side)
        summ.contracts += len(chosen)
        new = 0
        for sym in chosen:
            path = exp_dir / f"{safe_symbol(sym)}.parquet"
            if path.exists():
                summ.skipped += 1
                continue
            try:
                resp = client.call("fno_historical_data", {
                    "symbol": sym, "resolution": resolution, "date_format": "1",
                    "range_from": window[0].isoformat(), "range_to": exp.isoformat(),
                    "include_oi": "1", "include_greeks": "1"}, f"{sym} {window[0]}..{exp}")
            except (RateLimited, AuthError):
                raise  # these must stop the run
            except FyersError as exc:
                # one bad contract shouldn't stop everything: note it, skip it, retry on the next run
                summ.failed.append(f"{sym}: {exc}")
                progress(f"    skipped {sym}: {str(exc)[-80:]}")
                continue
            df = candles_frame(resp)
            df.insert(0, "symbol", sym)
            tmp = path.with_suffix(".tmp")
            df.to_parquet(tmp, index=False)
            tmp.replace(path)
            summ.fetched += 1
            summ.empty += int(df.empty)
            new += 1
        progress(f"  {exp}: {len(chosen)} contracts ({new} downloaded), days {window[0]}..{window[-1]}")
    return summ


def load_expiry(root: Path, underlying: str, expiry: str) -> pd.DataFrame:
    """All downloaded contracts of one expiry as one long table with strike and type columns."""
    folder = root / "options" / safe_symbol(underlying) / expiry
    frames = []
    for p in sorted(folder.glob("*.parquet")):
        df = pd.read_parquet(p)
        if df.empty:
            continue
        o = parse(df["symbol"].iloc[0])
        if not o:
            continue
        df["strike"], df["typ"] = o.strike, o.typ
        frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def list_expiries(root: Path, underlying: str) -> list[str]:
    folder = root / "options" / safe_symbol(underlying)
    return sorted(p.name for p in folder.iterdir() if p.is_dir()) if folder.exists() else []
