"""Data-quality checks and cleaning for intraday NSE candles (regular session 09:15-15:30 IST)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

import pandas as pd

SESSION_START = time(9, 15)
SESSION_END = time(15, 30)
SESSION_MINUTES = 375
# Below this share of broken candles, the data is fine and clean_intraday() repairs them.
BAD_OHLC_WARN_SHARE = 0.0001  # 0.01%


@dataclass
class QualityReport:
    rows: int = 0
    first: str | None = None
    last: str | None = None
    trading_days: int = 0
    duplicates: int = 0
    bad_ohlc: int = 0
    non_positive_prices: int = 0
    outside_session: int = 0
    weekend_rows: int = 0
    short_days: dict[str, int] = field(default_factory=dict)  # date -> candles found
    missing_weekdays: list[str] = field(default_factory=list)  # holidays or gaps

    def status(self) -> str:
        """OK = clean. WARN = small issues that clean-data fixes. FIX = look into it."""
        if self.duplicates or self.non_positive_prices:
            return "FIX"
        if self.rows and self.bad_ohlc / self.rows > BAD_OHLC_WARN_SHARE:
            return "FIX"
        # weekend_rows alone is not a problem: full weekend sessions (e.g. Budget day) are real trading days
        if self.bad_ohlc or self.outside_session or self.short_days:
            return "WARN"
        return "OK"

    def ok(self) -> bool:
        return self.status() != "FIX"

    def summary(self) -> str:
        return "\n".join([
            f"rows={self.rows} days={self.trading_days} range={self.first} -> {self.last}",
            f"duplicates={self.duplicates} bad_ohlc={self.bad_ohlc} non_positive={self.non_positive_prices} "
            f"outside_session={self.outside_session} weekend_rows={self.weekend_rows}",
            f"short days={len(self.short_days)} (special sessions like Muhurat, DR drills, halts)",
            f"weekdays with no data={len(self.missing_weekdays)} (mostly exchange holidays)",
        ])


def bad_ohlc_mask(df: pd.DataFrame) -> pd.Series:
    oc_max = df[["open", "close"]].max(axis=1)
    oc_min = df[["open", "close"]].min(axis=1)
    return (df["high"] < oc_max) | (df["low"] > oc_min) | (df["high"] < df["low"])


def check_intraday(df: pd.DataFrame, resolution_minutes: int = 1) -> QualityReport:
    rep = QualityReport(rows=len(df))
    if df.empty:
        return rep
    ts = pd.to_datetime(df["ts"])
    rep.first, rep.last = str(ts.min()), str(ts.max())
    rep.duplicates = int(ts.duplicated().sum())
    rep.bad_ohlc = int(bad_ohlc_mask(df).sum())
    rep.non_positive_prices = int((df[["open", "high", "low", "close"]] <= 0).any(axis=1).sum())
    t = ts.dt.time
    rep.outside_session = int(((t < SESSION_START) | (t >= SESSION_END)).sum())
    rep.weekend_rows = int((ts.dt.day_of_week >= 5).sum())

    days = ts.dt.date
    counts = days.value_counts().sort_index()
    rep.trading_days = len(counts)
    expected = SESSION_MINUTES // resolution_minutes
    rep.short_days = {str(d): int(n) for d, n in counts.items() if n < expected * 0.9}

    all_weekdays = pd.bdate_range(counts.index.min(), counts.index.max()).date
    have = set(counts.index)
    rep.missing_weekdays = [str(d) for d in all_weekdays if d not in have]
    return rep


@dataclass
class CleanStats:
    rows_in: int = 0
    rows_out: int = 0
    ohlc_widened: int = 0      # small mismatch: high/low widened to include open/close
    ohlc_clamped: int = 0      # big glitch: open/close pulled back inside the real high/low
    dropped_outside_session: int = 0
    dropped_special_days: list[str] = field(default_factory=list)
    kept_weekend_sessions: list[str] = field(default_factory=list)  # e.g. Budget-day Saturdays/Sundays


def repair_ohlc(df: pd.DataFrame, max_widen_pct: float = 0.5) -> tuple[pd.DataFrame, int, int]:
    """Fix candles whose open/close lie outside high/low.

    Small mismatches (e.g. the 09:15 auction price vs continuous-trading high/low) are real trades,
    so high/low are widened. Big ones (> max_widen_pct of price) are vendor glitches; widening would
    create a fake spike that triggers stop-losses, so open/close are clamped into [low, high] instead.
    """
    out = df.copy()
    lo = out[["low", "high"]].min(axis=1)   # also handles high < low
    hi = out[["low", "high"]].max(axis=1)
    oc_max = out[["open", "close"]].max(axis=1)
    oc_min = out[["open", "close"]].min(axis=1)
    excess = pd.concat([(oc_max - hi), (lo - oc_min)], axis=1).max(axis=1).clip(lower=0)
    bad = bad_ohlc_mask(out)
    big = bad & (excess / hi * 100 > max_widen_pct)
    small = bad & ~big

    out.loc[small, "high"] = pd.concat([hi, oc_max], axis=1).max(axis=1)[small]
    out.loc[small, "low"] = pd.concat([lo, oc_min], axis=1).min(axis=1)[small]
    out.loc[big, "high"] = hi[big]
    out.loc[big, "low"] = lo[big]
    out.loc[big, "open"] = out.loc[big, "open"].clip(lo[big], hi[big])
    out.loc[big, "close"] = out.loc[big, "close"].clip(lo[big], hi[big])
    return out, int(small.sum()), int(big.sum())


def clean_intraday(df: pd.DataFrame, resolution_minutes: int = 1,
                   drop_special_days: bool = True, min_day_share: float = 0.5) -> tuple[pd.DataFrame, CleanStats]:
    """Return a training-ready copy. The raw data is never modified.

    1. Repair broken candles (see repair_ohlc).
    2. Drop candles outside 09:15-15:30 (evening Muhurat sessions, stray pre-open prints).
    3. Drop special days shorter than `min_day_share` of a normal session (Muhurat hour, DR drills).
       Full-length weekend sessions such as Union Budget days are real trading days and are KEPT.
    """
    stats = CleanStats(rows_in=len(df))
    if df.empty:
        return df.copy(), stats
    out = df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    out, stats.ohlc_widened, stats.ohlc_clamped = repair_ohlc(out)

    t = pd.to_datetime(out["ts"]).dt.time
    outside = (t < SESSION_START) | (t >= SESSION_END)
    stats.dropped_outside_session = int(outside.sum())
    out = out[~outside].reset_index(drop=True)

    if drop_special_days and not out.empty:
        days = pd.to_datetime(out["ts"]).dt.date
        counts = days.value_counts()
        expected = SESSION_MINUTES // resolution_minutes
        special = sorted(d for d, n in counts.items() if n < expected * min_day_share)
        stats.dropped_special_days = [str(d) for d in special]
        out = out[~days.isin(special)].reset_index(drop=True)

    if not out.empty:
        ts = pd.to_datetime(out["ts"])
        stats.kept_weekend_sessions = sorted({str(d) for d in ts[ts.dt.day_of_week >= 5].dt.date})
    stats.rows_out = len(out)
    return out, stats
