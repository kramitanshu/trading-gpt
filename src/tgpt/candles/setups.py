"""Book rules as code: setup detectors based on Zerodha Varsity, Module 2 (Technical Analysis).

Each detector returns 1 on the bar where the setup is COMPLETE (at that bar's close), else 0.
Only bars <= t are used. Thresholds are written out so you can compare them with the chapters
and tune them. Varsity describes most patterns on daily charts; here they run on intraday bars,
which is exactly what the edge report and the model will test.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# setup name -> trade direction it suggests (+1 long, -1 short, 0 neutral/context)
SETUPS: dict[str, int] = {
    # Ch 5-7: single candlestick patterns
    "marubozu_bull": +1, "marubozu_bear": -1,
    "doji": 0, "spinning_top": 0,
    "hammer": +1, "hanging_man": -1, "shooting_star": -1,
    # Ch 8-10: multiple candlestick patterns
    "engulfing_bull": +1, "engulfing_bear": -1,
    "harami_bull": +1, "harami_bear": -1,
    "piercing": +1, "dark_cloud": -1,
    "morning_star": +1, "evening_star": -1,
    # Ch 11-12: support/resistance and volume
    "near_support": +1, "near_resistance": -1,
    "breakout_up": +1, "breakout_down": -1,
    "volume_spike": 0,
    # Ch 13-15: moving averages and indicators
    "ma_cross_up": +1, "ma_cross_down": -1,
    "rsi_oversold": +1, "rsi_overbought": -1,
    "macd_cross_up": +1, "macd_cross_down": -1,
    "bb_below_lower": +1, "bb_above_upper": -1,
    # Ch 16 (checklist idea): a pattern confirmed by volume AND a nearby level
    "confluence_long": +1, "confluence_short": -1,
}

TREND_N = 10        # bars used to judge the prior trend
RANGE_N = 20        # bars for breakout ranges
SR_TOL_ATR = 0.3    # "near" a level = within 0.3 ATR
VOL_SPIKE = 2.0     # volume > 2x its 20-bar average


def _rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def _cross_up(a: pd.Series, b: pd.Series) -> pd.Series:
    return (a > b) & (a.shift(1) <= b.shift(1))


def detect(df: pd.DataFrame) -> pd.DataFrame:
    """df needs open/high/low/close/volume/atr and the level columns from features.add_features."""
    o, h, l, c, v, a = df["open"], df["high"], df["low"], df["close"], df["volume"], df["atr"]
    body = (c - o).abs()
    rng = (h - l).replace(0, np.nan)
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    green, red = c > o, c < o
    # Varsity: ignore candles that are too small or too big to mean anything.
    sane = (rng >= 0.5 * a) & (rng <= 3 * a)

    sma = c.rolling(TREND_N).mean()
    downtrend = (c < sma) & (sma < sma.shift(TREND_N // 2))
    uptrend = (c > sma) & (sma > sma.shift(TREND_N // 2))
    # trend BEFORE the pattern (patterns are judged against what came before them)
    down_before, up_before = downtrend.shift(1, fill_value=False), uptrend.shift(1, fill_value=False)

    s = {}
    small_shadows = (upper <= 0.05 * rng) & (lower <= 0.05 * rng)
    s["marubozu_bull"] = green & small_shadows & sane
    s["marubozu_bear"] = red & small_shadows & sane
    s["doji"] = (body <= 0.1 * rng) & sane
    s["spinning_top"] = (body > 0.1 * rng) & (body <= 0.35 * rng) & (upper >= body) & (lower >= body) & sane

    hammer_shape = (lower >= 2 * body) & (upper <= 0.1 * rng) & (body > 0) & sane
    s["hammer"] = hammer_shape & down_before
    s["hanging_man"] = hammer_shape & up_before
    s["shooting_star"] = (upper >= 2 * body) & (lower <= 0.1 * rng) & (body > 0) & sane & up_before

    po, pc = o.shift(1), c.shift(1)
    p_red, p_green = pc < po, pc > po
    s["engulfing_bull"] = down_before & p_red & green & (o <= pc) & (c >= po) & (body > (pc - po).abs())
    s["engulfing_bear"] = up_before & p_green & red & (o >= pc) & (c <= po) & (body > (pc - po).abs())
    # Intraday bars usually open at the previous close (no gap), so the daily-chart "gap" conditions
    # of harami/piercing/dark cloud are relaxed to "at or beyond" the previous close.
    p_body = (pc - po).abs()
    s["harami_bull"] = down_before & p_red & green & (o >= pc) & (c < po) & (body < p_body)
    s["harami_bear"] = up_before & p_green & red & (o <= pc) & (c > po) & (body < p_body)
    p_mid = (po + pc) / 2
    s["piercing"] = down_before & p_red & green & (o <= pc) & (c > p_mid) & (c < po)
    s["dark_cloud"] = up_before & p_green & red & (o >= pc) & (c < p_mid) & (c > po)

    # Morning/evening star: P1 strong candle, P2 small (doji/spinning top), P3 strong reversal.
    small_body = body <= 0.35 * rng
    o2, c2 = o.shift(2), c.shift(2)
    p1_red, p1_green = c2 < o2, c2 > o2
    p1_strong = (c2 - o2).abs() >= 0.6 * a.shift(2)
    s["morning_star"] = (downtrend.shift(2, fill_value=False) & p1_red & p1_strong & small_body.shift(1, fill_value=False)
                         & green & (c > (o2 + c2) / 2))
    s["evening_star"] = (uptrend.shift(2, fill_value=False) & p1_green & p1_strong & small_body.shift(1, fill_value=False)
                         & red & (c < (o2 + c2) / 2))

    # Support/resistance: previous-day high/low and the opening range (Varsity ch 11).
    tol = SR_TOL_ATR * a
    supports = [df["pdl"], df["orl"]]
    resists = [df["pdh"], df["orh"]]
    s["near_support"] = np.logical_or.reduce([((l - lvl).abs() <= tol) & (c > lvl) for lvl in supports])
    s["near_resistance"] = np.logical_or.reduce([((h - lvl).abs() <= tol) & (c < lvl) for lvl in resists])
    hi_n = h.rolling(RANGE_N).max().shift(1)
    lo_n = l.rolling(RANGE_N).min().shift(1)
    s["breakout_up"] = (c > hi_n) & (c.shift(1) <= hi_n.shift(1))
    s["breakout_down"] = (c < lo_n) & (c.shift(1) >= lo_n.shift(1))

    vol_avg = v.rolling(RANGE_N, min_periods=5).mean().shift(1)
    s["volume_spike"] = (v > VOL_SPIKE * vol_avg) & (vol_avg > 0)

    ema_f, ema_s = c.ewm(span=9, adjust=False).mean(), c.ewm(span=21, adjust=False).mean()
    s["ma_cross_up"] = _cross_up(ema_f, ema_s)
    s["ma_cross_down"] = _cross_up(ema_s, ema_f)
    rsi = _rsi(c)
    s["rsi_oversold"] = (rsi < 30) & (rsi.shift(1) >= 30)
    s["rsi_overbought"] = (rsi > 70) & (rsi.shift(1) <= 70)
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    sig = macd.ewm(span=9, adjust=False).mean()
    s["macd_cross_up"] = _cross_up(macd, sig)
    s["macd_cross_down"] = _cross_up(sig, macd)
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std()
    s["bb_below_lower"] = c < mid - 2 * sd
    s["bb_above_upper"] = c > mid + 2 * sd

    bull_pattern = (s["marubozu_bull"] | s["hammer"] | s["engulfing_bull"] | s["harami_bull"]
                    | s["piercing"] | s["morning_star"])
    bear_pattern = (s["marubozu_bear"] | s["hanging_man"] | s["shooting_star"] | s["engulfing_bear"]
                    | s["harami_bear"] | s["dark_cloud"] | s["evening_star"])
    s["confluence_long"] = bull_pattern & s["volume_spike"] & s["near_support"]
    s["confluence_short"] = bear_pattern & s["volume_spike"] & s["near_resistance"]

    out = pd.DataFrame({k: pd.Series(np.asarray(vv), index=df.index).fillna(False).astype("int8")
                        for k, vv in s.items()})
    # Warm-up: indicators need history; no setups in the first bars of a symbol's history.
    out.iloc[:30] = 0
    return out[list(SETUPS)]
