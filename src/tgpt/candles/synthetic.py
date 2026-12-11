"""Synthetic 1-minute candles for tests and dry runs (random walk with intraday volatility)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def make_minutes(days: int = 40, start: str = "2024-01-01", price: float = 1000.0, seed: int = 0,
                 index: bool = False) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=days)
    rows = []
    p = price
    for d in dates:
        p *= np.exp(rng.normal(0, 0.006))  # overnight gap
        ts = pd.date_range(pd.Timestamp(f"{d.date()} 09:15", tz="Asia/Kolkata"), periods=375, freq="min")
        u = np.linspace(-1, 1, 375)
        vol = 0.0008 * (1 + 1.5 * u ** 2)  # U-shaped intraday volatility
        r = rng.normal(0, vol)
        close = p * np.exp(np.cumsum(r))
        open_ = np.concatenate([[p], close[:-1]])
        wig = np.abs(rng.normal(0, vol * 0.6)) * close
        high = np.maximum(open_, close) + wig
        low = np.minimum(open_, close) - np.abs(rng.normal(0, vol * 0.6)) * close
        v = np.zeros(375) if index else rng.lognormal(8, 0.6, 375) * (1 + u ** 2)
        rows.append(pd.DataFrame({"ts": ts, "open": open_, "high": high, "low": low, "close": close, "volume": v}))
        p = close[-1]
    return pd.concat(rows, ignore_index=True)
