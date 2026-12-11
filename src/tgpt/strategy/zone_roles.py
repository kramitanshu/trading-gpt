"""Is a zone a real base (support) at candle k?  Pick the version with --zones:
box       : current rule - the first close outside the zone after it ended was above it
structure : formed at a low (price came DOWN into it from the last swing high), and
            proven by a later swing high at least one zone-width above it
atr       : formed at a low (price was >= ATR_DIP average ranges above it shortly before), and
            proven by a later rise of >= ATR_RISE average ranges above it
Only candles before k are used (no look-ahead). The numbers are starting values to test.
"""
from dataclasses import dataclass

import numpy as np

SWING_N = 2      # swing high = higher than the 2 candles on each side
ATR_N = 14       # average candle range over the last 14 candles
ATR_DIP = 2.0    # 'formed at a low': price was >= 2 ranges above the zone top before it
ATR_RISE = 2.0   # 'proven': price later rose >= 2 ranges above the zone top
ATR_LOOK = 20    # how many candles back to look for that earlier high


@dataclass
class Prices:
    highs: np.ndarray
    lows: np.ndarray
    closes: np.ndarray
    swing_highs: np.ndarray   # positions of swing-high candles
    avg_range: np.ndarray     # average (high - low) up to each candle


def prepare(bars, n=SWING_N, atr_n=ATR_N):
    h = bars["high"].to_numpy(dtype=float)
    l = bars["low"].to_numpy(dtype=float)
    c = bars["close"].to_numpy(dtype=float)
    sh = [i for i in range(n, len(h) - n)
          if h[i] > h[i - n:i].max() and h[i] >= h[i + 1:i + n + 1].max()]
    rng = (bars["high"] - bars["low"]).rolling(atr_n, min_periods=1).mean().to_numpy()
    return Prices(h, l, c, np.array(sh, dtype=int), rng)


def left_upward(z, e, k, p):
    after = p.closes[e + 1:k]
    out = np.flatnonzero((after > z.high) | (after < z.low))
    return len(out) > 0 and after[out[0]] > z.high


def support_box(z, s, e, k, p):
    return left_upward(z, e, k, p)


def support_structure(z, s, e, k, p, n=SWING_N):
    if not left_upward(z, e, k, p):
        return False
    before = p.swing_highs[p.swing_highs + n < s]
    if len(before) == 0 or p.closes[before[-1]:s].min() < z.low:
        return False
    width = z.high - z.low
    after = p.swing_highs[(p.swing_highs > e) & (p.swing_highs + n < k)]
    return bool(len(after)) and p.highs[after].max() >= z.high + width


def support_atr(z, s, e, k, p, dip=ATR_DIP, rise=ATR_RISE, look=ATR_LOOK):
    if not left_upward(z, e, k, p) or s == 0 or e + 1 >= k:
        return False
    r = p.avg_range[e]
    came_down = p.highs[max(0, s - look):s].max() >= z.high + dip * r
    went_up = p.highs[e + 1:k].max() >= z.high + rise * r
    return bool(came_down and went_up)

def formed_at_low(z, s, p, n=SWING_N):
    """Price came DOWN into the zone from the last swing high, without closing below it first."""
    before = p.swing_highs[p.swing_highs + n < s]
    return len(before) > 0 and p.closes[before[-1]:s].min() >= z.low


def support_low(z, s, e, k, p):
    return formed_at_low(z, s, p)                          # spring: at a low, no rally needed


def support_low_box(z, s, e, k, p):
    return formed_at_low(z, s, p) and left_upward(z, e, k, p)   # at a low + the old poke rule
RULES = {"box": support_box, "structure": support_structure, "atr": support_atr,
         "low": support_low, "low_box": support_low_box}