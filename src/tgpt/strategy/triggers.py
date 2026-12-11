from dataclasses import dataclass
from datetime import time

import pandas as pd
import numpy as np
from tgpt.strategy.premium_zones import (MEMORY_DAYS, SESSION_END, SESSION_START,
                                         find_premium_accumulation)

from tgpt.candles.bars import resample
from tgpt.strategy.premium_zones import contract_day, remembered_zones
from tgpt.strategy.zone_roles import RULES, prepare

MAX_WAIT = 2         # reclaim in the same candle or the next 1-2
NEAR_PCT = 0.05      # setup low within 5% below the base
STOP_BUFFER = 0.5    # stop = setup low - 0.50


@dataclass
class FbdSignal:
    zone_low: float
    zone_high: float
    break_at: pd.Timestamp
    reclaim_at: pd.Timestamp
    candles_to_reclaim: int      # 0 = same candle (wick only)
    setup_low: float
    entry: float
    stop: float

TRADE_START, TRADE_END = time(9, 45), time(15, 15)
MAX_PREMIUM = 200.0


def tradeable(sig, tf):
    """Entry allowed only 09:45-15:15 (reclaim candle closed) and premium <= 200."""
    closed_at = (sig.reclaim_at + pd.Timedelta(minutes=tf)).time()
    return TRADE_START <= closed_at <= TRADE_END and sig.entry <= MAX_PREMIUM

COLS = ["ts", "open", "high", "low", "close", "volume"]


def find_fbds(chain, typ, strike, day, tf, max_wait=MAX_WAIT, near_pct=NEAR_PCT, days=MEMORY_DAYS, zones="box"):
    c = chain[(chain["typ"] == typ) & (chain["strike"] == strike)]
    t = pd.to_datetime(c["ts"])
    c = c[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END) & (t.dt.date <= day)]
    c = c.drop_duplicates("ts").sort_values("ts")
    if c.empty:
        return []

    bars = resample(c[COLS], tf)                                   # candles built ONCE
    keep = sorted(d for d in bars["date"].unique() if d < day)[-(days - 1):] + [day]
    bars = bars[bars["date"].isin(keep)].reset_index(drop=True)
    today = np.flatnonzero((bars["date"] == day).to_numpy())
    if len(today) == 0:
        return []
    t0 = int(today[0])                                             # first candle of today
    ts = pd.to_datetime(bars["ts"])
    pos = {v: i for i, v in enumerate(ts)}                         # time -> candle number
    lows = bars["low"].to_numpy(dtype=float)
    closes = bars["close"].to_numpy(dtype=float)
    p = prepare(bars)
    support = RULES[zones]

    old = []                                                       # earlier days: found ONCE
    for d in keep[:-1]:
        old += find_premium_accumulation(bars[bars["date"] == d])

    signals = []
    for k in range(t0, len(bars)):                                 # k = possible break candle
        zones = old + find_premium_accumulation(bars.iloc[t0:k])   # today's zones before candle k
        for z in zones:
            if not support(z, pos[z.start], pos[z.end], k, p):
                continue                                           # not (yet) a proven base                                           # not proven support (yet)
            if lows[k] >= z.low:
                continue
            if k > 0 and closes[k - 1] < z.low:
                continue
            for r in range(k, min(k + max_wait + 1, len(bars))):
                if closes[r] > z.low:
                    setup_low = float(lows[k:r + 1].min())
                    if setup_low >= z.low * (1 - near_pct):
                        signals.append(FbdSignal(z.low, z.high, ts[k], ts[r], r - k,
                                                 round(setup_low, 2), round(float(closes[r]), 2),
                                                 round(setup_low - STOP_BUFFER, 2)))
                    break

    best = {}                                                      # one signal per reclaim candle
    for s in signals:
        gap = s.zone_low - s.setup_low
        if s.reclaim_at not in best or gap < best[s.reclaim_at][0]:
            best[s.reclaim_at] = (gap, s)
    return [s for _, s in sorted(best.values(), key=lambda x: x[1].reclaim_at)]