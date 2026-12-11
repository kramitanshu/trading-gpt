"""Triple-barrier labels: what price did AFTER bar t. This is the model's answer key.

For each bar t (decision made at its close):
  entry   = open of bar t+1 (you can't trade at a price you've already seen close)
  barrier = B x ATR(t) above and below the entry
  look at bars t+1 .. t+H, never past the day's close (intraday only, no overnight risk)
  label   = 1 "up"   if the upper barrier is touched first
            2 "down" if the lower barrier is touched first
            0 "flat" if neither is touched, or both inside the same bar (can't tell which first)
         = -1 if there is no next bar in the day (no trade possible)

Also stores long_ret / short_ret: the gross return of a long or short trade under the same
rules (exit at the barrier, or at the close of the last bar in the window). If both barriers
are hit in one bar, we assume the stop came first (conservative).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LABEL_NAMES = {0: "flat", 1: "up", 2: "down"}


def triple_barrier(df: pd.DataFrame, barrier_atr: float = 1.5, horizon: int = 12) -> pd.DataFrame:
    n = len(df)
    day = df["date"].to_numpy()
    o, h, l, c = (df[k].to_numpy(dtype="float64") for k in ("open", "high", "low", "close"))
    a = df["atr"].to_numpy(dtype="float64")

    nxt_same_day = np.zeros(n, dtype=bool)
    nxt_same_day[:-1] = day[1:] == day[:-1]
    entry = np.full(n, np.nan)
    entry[:-1] = o[1:]
    valid = nxt_same_day & np.isfinite(a) & (a > 0) & np.isfinite(entry)
    up_lvl = entry + barrier_atr * a
    dn_lvl = entry - barrier_atr * a

    label = np.where(valid, 0, -1).astype("int8")
    long_ret = np.full(n, np.nan)
    short_ret = np.full(n, np.nan)
    done = ~valid
    last_close = np.full(n, np.nan)

    for k in range(1, horizon + 1):
        idx = np.arange(n) + k
        inb = idx < n
        idx_c = np.minimum(idx, n - 1)
        same = inb & (day[idx_c] == day)
        active = ~done & same
        if not active.any():
            break
        hk, lk, ck = h[idx_c], l[idx_c], c[idx_c]
        hit_up = active & (hk >= up_lvl)
        hit_dn = active & (lk <= dn_lvl)
        both = hit_up & hit_dn
        only_up = hit_up & ~both
        only_dn = hit_dn & ~both

        label[only_up] = 1
        label[only_dn] = 2
        # both in one bar: label flat, trade outcome = stopped out (conservative)
        long_ret[only_up] = up_lvl[only_up] / entry[only_up] - 1
        short_ret[only_up] = 1 - up_lvl[only_up] / entry[only_up]
        long_ret[only_dn] = dn_lvl[only_dn] / entry[only_dn] - 1
        short_ret[only_dn] = 1 - dn_lvl[only_dn] / entry[only_dn]
        long_ret[both] = dn_lvl[both] / entry[both] - 1
        short_ret[both] = 1 - up_lvl[both] / entry[both]

        done |= hit_up | hit_dn
        still = active & ~(hit_up | hit_dn)
        last_close[still] = ck[still]

    timeout = valid & np.isnan(long_ret)
    long_ret[timeout] = last_close[timeout] / entry[timeout] - 1
    short_ret[timeout] = 1 - last_close[timeout] / entry[timeout]
    return pd.DataFrame({"label": label, "long_ret": long_ret.astype("float32"),
                         "short_ret": short_ret.astype("float32")}, index=df.index)
