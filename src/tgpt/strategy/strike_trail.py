"""Strike trail (agreed 2 Dec 2026):
- anchor = spot close of the 5-min candle ending at 09:45
- each time a 5-min candle CLOSES another 50 pts beyond the anchor,
  the opposite-side strike moves 50 pts towards spot (up move -> PE up, down move -> CE down)
- ratchet: it never moves back
- from that candle's close, the old strike is dropped for NEW setups (open trades run normally)
"""
from datetime import time

import pandas as pd

from tgpt.candles.bars import resample

COLS = ["ts", "open", "high", "low", "close", "volume"]
CHECK_TF = 5
TRAIL_STEP = 50
START = time(9, 45)


def trail_strikes(spot, day, ce0, pe0, step=TRAIL_STEP, check_tf=CHECK_TF):
    """Returns [(typ, strike, active_from, active_to)]; None = open-ended."""
    s = spot[pd.to_datetime(spot["ts"]).dt.date == day]
    bars = resample(s[COLS], check_tf)
    ts = pd.to_datetime(bars["ts"])
    close_at = ts + pd.Timedelta(minutes=check_tf)

    before = bars[ts.dt.time < START]
    if before.empty:
        return [("CE", ce0, None, None), ("PE", pe0, None, None)]
    anchor = before["close"].iloc[-1]

    steps = {"CE": [(ce0, None)], "PE": [(pe0, None)]}      # (strike, active_from)
    up = down = 0
    for c, t, at in zip(bars["close"], ts, close_at):
        if t.time() < START:
            continue
        u = int((c - anchor) // step)
        dn = int((anchor - c) // step)
        if u > up:
            up = u
            steps["PE"].append((pe0 + up * step, at))
        if dn > down:
            down = dn
            steps["CE"].append((ce0 - down * step, at))

    out = []
    for typ, lst in steps.items():
        for i, (strike, frm) in enumerate(lst):
            to = lst[i + 1][1] if i + 1 < len(lst) else None
            out.append((typ, strike, frm, to))
    return out


def in_window(sig, start, end, tf):
    """A signal is known when its reclaim candle closes."""
    seen = sig.reclaim_at + pd.Timedelta(minutes=tf)
    return (start is None or seen >= start) and (end is None or seen < end)