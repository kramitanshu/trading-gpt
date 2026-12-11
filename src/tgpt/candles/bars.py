"""Resample clean 1-minute candles into N-minute bars, anchored to the 09:15 session open.

Every bar is labelled by its START time (Fyers convention). A 5-minute bar stamped 09:15 covers
09:15-09:19 and is known only when it closes, i.e. at 09:20. All later steps treat a bar as
"available" only after its close, so nothing ever peeks inside an unfinished bar.
"""
from __future__ import annotations

import pandas as pd

SESSION_OPEN_MIN = 9 * 60 + 15


def resample(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    if minutes == 1:
        out = df.copy()
    else:
        ts = pd.to_datetime(df["ts"])
        mins = ts.dt.hour * 60 + ts.dt.minute - SESSION_OPEN_MIN
        bucket_start = ts.dt.normalize() + pd.to_timedelta(SESSION_OPEN_MIN + (mins // minutes) * minutes, unit="m")
        g = df.assign(_b=bucket_start).groupby("_b", sort=True)
        out = pd.DataFrame({
            "ts": g["ts"].first().index,
            "open": g["open"].first().values,
            "high": g["high"].max().values,
            "low": g["low"].min().values,
            "close": g["close"].last().values,
            "volume": g["volume"].sum().values,
            "n_minutes": g["ts"].size().values,
        })
    out = out.sort_values("ts").reset_index(drop=True)
    out["date"] = pd.to_datetime(out["ts"]).dt.date
    return out
