from dataclasses import dataclass
from datetime import time

import pandas as pd
import numpy as np
MIN_CANDLES = 4

from tgpt.candles.bars import resample

MEMORY_DAYS = 5

@dataclass
class PremiumZone:
    low: float
    high: float
    start: pd.Timestamp
    confirmed: pd.Timestamp     # 4th candle closes -> zone is known from here
    end: pd.Timestamp
    candles: int


MAX_RANGE_PCT = 0.15    # zone width limit = max SL (we'll pick 10% or 15% after testing)


def find_premium_accumulation(bars, min_candles=MIN_CANDLES, max_pct=MAX_RANGE_PCT):
    bars = bars.reset_index(drop=True)
    ts = pd.to_datetime(bars["ts"])
    body_lo = bars[["open", "close"]].min(axis=1).to_numpy(dtype=float)
    body_hi = bars[["open", "close"]].max(axis=1).to_numpy(dtype=float)

    zones = []
    i, n = 0, len(bars)
    while i < n:
        zone_lo, zone_hi = body_lo[i], body_hi[i]
        if zone_hi - zone_lo > max_pct * zone_lo:     # one big candle can't start a zone
            i += 1
            continue

        j = i + 1
        while j < n:
            if j - i >= min_candles:                      # zone confirmed -> frozen
                if body_lo[j] < zone_lo or body_hi[j] > zone_hi:
                    break                                 # body outside = zone broken
            else:                                         # still forming -> box may grow to 15%
                z_lo = min(zone_lo, body_lo[j])
                z_hi = max(zone_hi, body_hi[j])
                if z_hi - z_lo > max_pct * z_lo:
                    break
                zone_lo, zone_hi = z_lo, z_hi
            j += 1

        if j - i < min_candles:
            i += 1
            continue

        zones.append(PremiumZone(low=round(float(zone_lo), 2), high=round(float(zone_hi), 2),
                                 start=ts[i], confirmed=ts[i + min_candles - 1],
                                 end=ts[j - 1], candles=j - i))
        i = j
    return zones

SESSION_START, SESSION_END = time(9, 15), time(15, 30)


def contract_day(chain, typ, strike, day):
    """One contract's 1-min candles for one day, market hours only, no duplicates."""
    c = chain[(chain["typ"] == typ) & (chain["strike"] == strike)]
    ts = pd.to_datetime(c["ts"])
    keep = (ts.dt.date == day) & (ts.dt.time >= SESSION_START) & (ts.dt.time < SESSION_END)
    return c[keep].drop_duplicates("ts").sort_values("ts")
NEW_HIGH_LOOKBACK = 4     # a "new high" = higher than the previous 4 candles


@dataclass
class SupplyZone:
    low: float                    # top candle's low wick
    high: float                   # top candle's high wick
    top_at: pd.Timestamp          # the top candle
    confirmed: pd.Timestamp       # candle that closed below the top candle's low
    candles_to_confirm: int       # 1 = one big candle, more = step by step


def find_supply_zones(bars, lookback=NEW_HIGH_LOOKBACK):
    bars = bars.reset_index(drop=True)
    ts = pd.to_datetime(bars["ts"])
    highs = bars["high"].to_numpy(dtype=float)
    lows = bars["low"].to_numpy(dtype=float)
    closes = bars["close"].to_numpy(dtype=float)

    zones = []
    n = len(bars)
    for t in range(lookback, n):
        if highs[t] <= highs[t - lookback:t].max():
            continue                              # not a new high -> not a top
        for k in range(t + 1, n):
            if highs[k] > highs[t]:
                break                             # higher high first -> no rejection
            if closes[k] < lows[t]:               # the whole top candle is covered
                zones.append(SupplyZone(low=round(float(lows[t]), 2),
                                        high=round(float(highs[t]), 2),
                                        top_at=ts[t], confirmed=ts[k],
                                        candles_to_confirm=k - t))
                break
    return zones
def _departure(z, ts, closes):
    """First close outside the zone after it ended: 'up' (support) or 'down'."""
    hit = ((ts > z.end).to_numpy()) & ((closes > z.high) | (closes < z.low))
    if not hit.any():
        return None, None
    i = int(np.argmax(hit))
    return ("up" if closes[i] > z.high else "down"), ts.iloc[i]

def remembered_zones(chain, typ, strike, until, tf, days=MEMORY_DAYS):
    """Accumulation + supply zones of one contract, from its last `days` days up to `until`."""
    c = chain[(chain["typ"] == typ) & (chain["strike"] == strike)]
    ts = pd.to_datetime(c["ts"])
    t = ts.dt.time
    c = c[(t >= SESSION_START) & (t < SESSION_END) & (ts < until)]
    c = c.drop_duplicates("ts").sort_values("ts")
    if c.empty:
        return [], []

    bars = resample(c[["ts", "open", "high", "low", "close", "volume"]], tf)
    finished = pd.to_datetime(bars["ts"]) + pd.Timedelta(minutes=tf) <= until
    bars = bars[finished]                              # only candles already closed

    keep_days = sorted(bars["date"].unique())[-days:]
    ts_all = pd.to_datetime(bars["ts"])
    closes_all = bars["close"].to_numpy(dtype=float)
    accumulation, supply = [], []
    for day in keep_days:                              # each day on its own
        day_bars = bars[bars["date"] == day]
        accumulation += find_premium_accumulation(day_bars)
        supply += find_supply_zones(day_bars)
    for z in accumulation:
        z.left, z.left_at = _departure(z, ts_all, closes_all)
    return accumulation, supply
left: str | None = None             # "up" = price moved up from it = proven support
left_at: pd.Timestamp | None = None