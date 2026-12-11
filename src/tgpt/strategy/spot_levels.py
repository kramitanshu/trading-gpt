from dataclasses import dataclass
from datetime import date, time

import numpy as np
import pandas as pd

from tgpt.candles.bars import resample

OR_END = time(9, 45)   # opening range = 09:15 to 09:45


@dataclass
class Zone:
    name: str
    low: float
    high: float


def _bars_of_day(df_1min: pd.DataFrame, day: date) -> pd.DataFrame:
    ts = pd.to_datetime(df_1min["ts"])
    return df_1min[ts.dt.date == day]


def previous_trading_day(df_1min: pd.DataFrame, day: date) -> date:
    days = pd.to_datetime(df_1min["ts"]).dt.date
    earlier = days[days < day]
    if earlier.empty:
        raise ValueError(f"No trading day before {day} in the data")
    return earlier.max()


def opening_range(spot_1min: pd.DataFrame, day: date) -> Zone:
    d = _bars_of_day(spot_1min, day)
    first_30 = d[pd.to_datetime(d["ts"]).dt.time < OR_END]
    return Zone("opening_range", low=float(first_30["low"].min()), high=float(first_30["high"].max()))


def yesterday_levels(spot_1min: pd.DataFrame, day: date) -> list[Zone]:
    """Rule 1: the level is the CLOSE of the 5-min candle that made yesterday's high/low.
    The wick beyond that close is the zone we monitor."""
    prev = _bars_of_day(spot_1min, previous_trading_day(spot_1min, day))
    bars5 = resample(prev, 5)
    hi = bars5.loc[bars5["high"].idxmax()]   # the 5-min candle with the highest wick
    lo = bars5.loc[bars5["low"].idxmin()]    # the 5-min candle with the lowest wick
    return [
        Zone("yesterday_high", low=float(hi["close"]), high=float(hi["high"])),
        Zone("yesterday_low", low=float(lo["low"]), high=float(lo["close"])),
    ]
ACC_MAX_WIDTH = 50.0   # "about 50 points"
ACC_MIN_CANDLES = 4    # held for at least 4 candles


@dataclass
class AccumZone:
    low: float
    high: float
    start: pd.Timestamp        # first candle of the zone
    confirmed: pd.Timestamp    # 4th candle closes -> zone is known from here
    end: pd.Timestamp          # last candle that stayed inside
    candles: int
    broken_at: pd.Timestamp | None = None
    break_dir: str | None = None   # "up" / "down" / None


def find_accumulation(bars, max_width=ACC_MAX_WIDTH, min_candles=ACC_MIN_CANDLES):
    bars = bars.reset_index(drop=True)
    ts = pd.to_datetime(bars["ts"])
    highs = bars["high"].to_numpy()
    lows = bars["low"].to_numpy()
    closes = bars["close"].to_numpy()

    zones = []
    i, n = 0, len(bars)
    while i < n:
        # 1. grow a box from candle i while the total range stays <= max_width
        lo, hi = lows[i], highs[i]
        j = i + 1
        while j < n:
            new_lo, new_hi = min(lo, lows[j]), max(hi, highs[j])
            if new_hi - new_lo > max_width:
                break
            lo, hi = new_lo, new_hi
            j += 1

        count = j - i
        if count < min_candles:      # too short, so not a zone: try the next candle
            i += 1
            continue

        zone = AccumZone(low=float(lo), high=float(hi), start=ts[i],
                         confirmed=ts[i + min_candles - 1], end=ts[j - 1],
                         candles=count)

        # 2. breakout = first later candle that CLOSES outside (wicks ignored)
        for k in range(j, n):
            if closes[k] > hi:
                zone.broken_at, zone.break_dir = ts[k], "up"
                break
            if closes[k] < lo:
                zone.broken_at, zone.break_dir = ts[k], "down"
                break

        zones.append(zone)
        i = j                        # continue searching after this zone
    return zones

TOUCH_PCT = 0.10      # a body within 10% of the channel width counts as a touch


@dataclass
class Channel:
    kind: str              # "up" / "down" / "flat"
    start: pd.Timestamp
    end: pd.Timestamp
    slope_per_hour: float
    width: float           # distance between the two lines
    lower_start: float
    lower_end: float
    upper_start: float
    upper_end: float
    lower_touches: int
    upper_touches: int
    valid: bool
    broken_at: pd.Timestamp | None = None
    break_dir: str | None = None     # "up" / "down" / None
    break_type: str | None = None    # "with_trend" / "against_trend" / "from_flat"


def _lines(lows, highs, x, slope):
    """Two parallel lines with this slope: one under the lowest wick, one over the highest."""
    lower = (lows - slope * x).min() + slope * x
    upper = (highs - slope * x).max() + slope * x
    return lower, upper


def fit_channel(bars, tf_minutes, tol=TOUCH_PCT):
    bars = bars.reset_index(drop=True)
    ts = pd.to_datetime(bars["ts"])
    body_lo = bars[["open", "close"]].min(axis=1).to_numpy(dtype=float)
    body_hi = bars[["open", "close"]].max(axis=1).to_numpy(dtype=float)
    lows, highs = body_lo, body_hi      # draw the channel on bodies only
    x = np.arange(len(bars))

    fit_slope = np.polyfit(np.concatenate([x, x]),
                           np.concatenate([lows, highs]), 1)[0]

    # try the sloped channel AND a flat box; the narrower one wins
    best = None
    for slope in (fit_slope, 0.0):
        lower, upper = _lines(lows, highs, x, slope)
        width = float(upper[0] - lower[0])
        if best is None or width < best[0]:
            best = (width, slope, lower, upper)
    width, slope, lower, upper = best
    tol = TOUCH_PCT * width

    lower_touches = int((lows - lower <= tol).sum())
    upper_touches = int((upper - highs <= tol).sum())

    if slope == 0.0:
        kind = "flat"
    else:
        kind = "up" if slope > 0 else "down"

    valid = (lower_touches >= 2 and upper_touches >= 1) or \
            (upper_touches >= 2 and lower_touches >= 1)

    n = len(bars) - 1
    return Channel(kind, ts[0], ts[n], round(float(slope * 60 / tf_minutes), 1),
                   round(width, 2),
                   round(float(lower[0]), 2), round(float(lower[n]), 2),
                   round(float(upper[0]), 2), round(float(upper[n]), 2),
                   lower_touches, upper_touches, valid)

BREAK_BUFFER = 5.0    # close must be 5 pts beyond the line
MIN_CANDLES = 4
MIN_WIDTH = 50.0      # channel can only break once it is this wide


def _next_value(start, end, candles):
    """Extend a line one candle beyond its last point."""
    if candles < 2:
        return end
    return end + (end - start) / (candles - 1)


def detect_channels(bars, tf_minutes, min_candles=MIN_CANDLES,
                    buffer=BREAK_BUFFER, min_width=MIN_WIDTH):
    bars = bars.reset_index(drop=True)
    ts = pd.to_datetime(bars["ts"])
    closes = bars["close"].to_numpy(dtype=float)

    channels = []
    s, j, n = 0, min_candles, len(bars)   # s = channel start, j = candle being tested
    while j < n:
        ch = fit_channel(bars.iloc[s:j], tf_minutes)      # channel from earlier candles only
        if ch.valid and ch.width >= min_width:            # only an established channel can break
            candles = j - s
            upper_next = _next_value(ch.upper_start, ch.upper_end, candles)
            lower_next = _next_value(ch.lower_start, ch.lower_end, candles)
            if closes[j] > upper_next + buffer:
                ch.broken_at, ch.break_dir = ts[j], "up"
            elif closes[j] < lower_next - buffer:
                ch.broken_at, ch.break_dir = ts[j], "down"

        if ch.broken_at is not None:
            if ch.kind == "flat":
                ch.break_type = "from_flat"        # breakout from accumulation
            elif ch.kind == ch.break_dir:
                ch.break_type = "with_trend"       # up channel broke up / down broke down
            else:
                ch.break_type = "against_trend"    # pause or reversal: logger will measure
            channels.append(ch)
            s = j                     # breakout candle starts the next channel
            j = s + min_candles
        else:
            j += 1                    # candle stays inside: add it and keep going

    if n - s >= min_candles:          # last channel of the day (not broken yet)
        channels.append(fit_channel(bars.iloc[s:n], tf_minutes))
    return channels

DAY_TF = 15


def day_channel(spot_1min, day, until):
    """Day channel from 09:15 using only 15-min candles completed by `until`."""
    bars15 = resample(_bars_of_day(spot_1min, day), DAY_TF)
    ts = pd.to_datetime(bars15["ts"])
    finished = (ts + pd.Timedelta(minutes=DAY_TF)).dt.time <= until
    done = bars15[finished]
    if len(done) < MIN_CANDLES:
        return None                   # not enough candles yet (before 10:15)
    return fit_channel(done, DAY_TF)

FIB_LOW = 0.5
FIB_HIGH = 0.618


def fib_pullback(spot_1min, day, until):
    """0.5–0.618 pullback zone of today's move, using 1-min candles completed by `until`."""
    ts = pd.to_datetime(spot_1min["ts"])
    done = (ts.dt.date == day) & ((ts + pd.Timedelta(minutes=1)).dt.time <= until)
    d = spot_1min[done].reset_index(drop=True)
    if d.empty:
        return None

    i_lo = int(d["low"].idxmin())       # candle number of the day's lowest wick
    i_hi = int(d["high"].idxmax())      # candle number of the day's highest wick
    lo, hi = float(d.loc[i_lo, "low"]), float(d.loc[i_hi, "high"])
    move = hi - lo
    if move <= 0:
        return None

    if i_lo <= i_hi:                     # low came first -> up move, pullback is DOWN from the high
        return Zone("fib_up", round(hi - FIB_HIGH * move, 2), round(hi - FIB_LOW * move, 2))
    else:                                # high came first -> down move, pullback is UP from the low
        return Zone("fib_down", round(lo + FIB_LOW * move, 2), round(lo + FIB_HIGH * move, 2))