"""Per-bar features. Rule: a value at bar t uses only bars <= t (no lookahead).

Prices are scaled by ATR so a 1,000-rupee stock and a 25,000-point index look alike to the model.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ATR_N = 14
VOL_N = 20

# Continuous candle-derived features (used by both model A and model B).
CANDLE_FEATURES = [
    "ret_atr", "body_atr", "range_atr", "upper_wick_atr", "lower_wick_atr", "vol_rel",
    "gap_pct", "dist_pdh_atr", "dist_pdl_atr", "dist_pdc_atr", "dist_orh_atr", "dist_orl_atr",
    "tod_sin", "tod_cos", "first_bar", "is_index",
]


def atr(df: pd.DataFrame, n: int = ATR_N) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
                   axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def add_features(bars: pd.DataFrame, is_index: bool, bars_per_day: int) -> pd.DataFrame:
    df = bars.copy()
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    df["atr"] = atr(df)
    a = df["atr"].replace(0, np.nan)

    df["ret_atr"] = (c - c.shift(1)) / a
    df["body_atr"] = (c - o) / a
    df["range_atr"] = (h - l) / a
    df["upper_wick_atr"] = (h - np.maximum(o, c)) / a
    df["lower_wick_atr"] = (np.minimum(o, c) - l) / a

    if is_index or df["volume"].fillna(0).sum() == 0:
        df["vol_rel"] = 0.0
    else:
        avg = df["volume"].rolling(VOL_N, min_periods=5).mean()
        df["vol_rel"] = np.log1p(df["volume"]) - np.log1p(avg)

    # Day structure: previous day's levels, opening gap, opening range (first 15 minutes).
    day = df["date"]
    daily = df.groupby("date").agg(dh=("high", "max"), dl=("low", "min"), dc=("close", "last"))
    prev = daily.shift(1)
    df["pdh"] = day.map(prev["dh"])
    df["pdl"] = day.map(prev["dl"])
    df["pdc"] = day.map(prev["dc"])
    df["first_bar"] = (day != day.shift(1)).astype(float)
    day_open = df.groupby("date")["open"].transform("first")
    df["gap_pct"] = ((day_open - df["pdc"]) / df["pdc"] * 100).fillna(0.0)

    t = pd.to_datetime(df["ts"])
    minute = t.dt.hour * 60 + t.dt.minute - (9 * 60 + 15)
    bar_minutes = max(1, int(round(375 / bars_per_day)))
    bar_close_min = minute + bar_minutes  # minutes since open at which this bar is complete
    in_or = bar_close_min <= 15
    orh = df["high"].where(in_or).groupby(day).cummax().groupby(day).ffill()
    orl = df["low"].where(in_or).groupby(day).cummin().groupby(day).ffill()
    df["orh"], df["orl"] = orh, orl  # NaN until the first opening-range bar has closed

    for col, lvl in [("dist_pdh_atr", "pdh"), ("dist_pdl_atr", "pdl"), ("dist_pdc_atr", "pdc"),
                     ("dist_orh_atr", "orh"), ("dist_orl_atr", "orl")]:
        df[col] = ((c - df[lvl]) / a).clip(-20, 20)

    df["tod_sin"] = np.sin(2 * np.pi * minute / 375)
    df["tod_cos"] = np.cos(2 * np.pi * minute / 375)
    df["is_index"] = float(is_index)

    for col in CANDLE_FEATURES:
        df[col] = df[col].replace([np.inf, -np.inf], np.nan).astype("float32")
    clip_cols = ["ret_atr", "body_atr", "range_atr", "upper_wick_atr", "lower_wick_atr"]
    df[clip_cols] = df[clip_cols].clip(-10, 10)
    return df
