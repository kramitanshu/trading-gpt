"""Basin zones - the user's rules of 4 Dec 2026, built candle by candle like
'trapping rain water'. Kept separate from premium_zones.py so the old 'box' setup
(our mix) stays runnable for comparison. Wicks are used throughout.

1. Real fall: a red candle CLOSES below the zone low -> the old zone ends, and the new zone
   STARTS WITH THE NEXT CANDLE (its high and low, wicks included). The drop candle itself is
   never part of the base (user, 4 Dec).
2. Sweep: a candle's wick goes below the zone low but it closes back inside -> only the
   zone low moves down to that wick.
3. Entry: a green candle CLOSES above the zone high -> signal (entry = close,
   stop = lowest low of the last STOP_CANDLES candles incl. the entry candle; user, 4 Dec).
   No new entry until a candle closes back inside the zone (re-armed) or a new fall.
4. Wicks: any candle that does NOT close above the zone high but whose wick goes above it
   -> the zone high extends to that wick (user, 4 Dec: wicks of the base candles belong to it).
5. Pullbacks inside the zone change nothing.
6. Reset: once the highest price since the zone was built is >= RESET_PCT above the close,
   rebuild the zone over the last LOOKBACK_MIN minutes, starting from the tallest candle.
   The rebuilt zone starts with the candle AFTER the tallest one (the highest point), so the
   small candles after it form the base.
7. Saved zones: when a zone moves (real fall or reset) and it held for >= MIN_HOLD_MIN,
   it is saved. Saved zones above the price are obstacles / supply.
8. Room: at each entry, room = (low of the nearest saved zone above / entry) - 1.
   None = no saved zone above. (User: on dte 0/1/2 the nearest zone above must be >= +100%.)
RESET_PCT, LOOKBACK_MIN and MIN_HOLD_MIN are starting values to test.
"""
from dataclasses import dataclass

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START
from tgpt.strategy.triggers import FbdSignal

COLS = ["ts", "open", "high", "low", "close", "volume"]
RESET_PCT = 1.00          # user, 4 Dec: rebuild only after a 100% gap (was 0.50)
LOOKBACK_MIN = 60
MIN_HOLD_MIN = 30
STOP_CANDLES = 3          # user, 4 Dec: stop = lowest point of the last 3 candles


@dataclass
class BasinSignal:
    at: pd.Timestamp      # the green candle that closed above the zone high (entry at its close)
    entry: float
    stop: float           # lowest low of the last STOP_CANDLES candles
    zone_low: float
    zone_high: float
    room: float | None    # distance to the nearest saved zone above (1.0 = +100%); None = none above
    zone_start: pd.Timestamp  # when the current zone began (last fall or reset)


@dataclass
class BasinZone:
    low: float
    high: float
    start: pd.Timestamp
    end: pd.Timestamp
    candles: int


def _pending():
    """No zone yet: the next candle will start one."""
    return {"hi": float("nan"), "lo": float("nan"), "armed": False, "pending": True}


def _step(i, o, h, l, c, z):
    """Apply rules 1-5 to candle i. z = dict(hi, lo, armed, pending).
    Returns 'start', 'fall', 'entry' or None."""
    green, red = c[i] > o[i], c[i] < o[i]
    if z["pending"]:                                             # first candle after a fall
        z.update(hi=h[i], lo=l[i], armed=True, pending=False)
        return "start"
    if red and c[i] < z["lo"]:                                   # 1. real fall
        z.update(_pending())
        return "fall"
    if l[i] < z["lo"]:                                           # 2. sweep, closed back inside
        z["lo"] = l[i]
    if green and c[i] > z["hi"]:                                 # 3. entry: close ABOVE the line
        hit = z["armed"]                                         #    (at or below never triggers)
        z["armed"] = False
        return "entry" if hit else None
    if h[i] > z["hi"] and c[i] <= z["hi"]:                       # 4. wick of a candle that closed inside
        z["hi"] = h[i]                                           #    [PROPOSAL 1, needs your OK]
    if z["lo"] <= c[i] <= z["hi"]:                               # back inside -> re-armed
        z["armed"] = True
    return None

def _build(o, h, l, c, start, end):
    """Rebuild a zone from the tallest candle in start..end-1 (no signals)."""
    w = max(range(start, end), key=lambda j: h[j])
    z = _pending()                                               # zone starts after the tallest candle
    for j in range(w + 1, end):
        _step(j, o, h, l, c, z)
    return z


def basin_track(bars, tf, reset_pct=RESET_PCT, lookback_min=LOOKBACK_MIN, min_hold_min=MIN_HOLD_MIN,
                stop_candles=STOP_CANDLES):
    """Run over bars in time order. Returns (track, signals, saved zones)."""
    o, h, l, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    ts = list(pd.to_datetime(bars["ts"]))
    lb, hold = max(1, lookback_min // tf), max(1, min_hold_min // tf)
    z = _pending()                                               # the first candle acts as the wall
    top, start = h[0], 1
    rows, signals, zones = [(float("nan"), float("nan"), ts[0], "first candle (wall)")], [], []

    def save(hi, lo, first, last):                               # 7. keep zones that held
        if hi == hi and last - first + 1 >= hold:                # (hi == hi is False for "no zone")
            zones.append(BasinZone(round(lo, 2), round(hi, 2), ts[first], ts[last], last - first + 1))

    for i in range(1, len(c)):
        hi0, lo0 = z["hi"], z["lo"]
        event = _step(i, o, h, l, c, z)
        note = {"start": "zone starts", "fall": "fall: zone ended", "entry": "ENTRY"}.get(event, "")
        if not event and z["hi"] > hi0:
            note = "wick: zone high moved up"
        elif not event and z["lo"] < lo0:
            note = "sweep: zone low moved down"
        if event == "start":
            start = i
        elif event == "fall":
            save(hi0, lo0, start, i - 1)
        elif event == "entry":                                   # 8. room to the next zone up
            above = [q.low for q in zones if q.low > c[i]]
            room = round(min(above) / c[i] - 1, 2) if above else None
            stop = float(l[max(0, i - stop_candles + 1):i + 1].min())
            signals.append(BasinSignal(ts[i], round(c[i], 2), round(stop, 2),
                                       round(z["lo"], 2), round(z["hi"], 2), room, ts[start]))
        top = max(top, h[i])
        if top >= (1 + reset_pct) * c[i]:                        # 6. reset
            if not z["pending"]:
                save(z["hi"], z["lo"], start, i)
            z = _build(o, h, l, c, max(0, i - lb + 1), i + 1)
            top = h[i] if z["pending"] else z["hi"]
            start = i
            note = "reset (100%): zone rebuilt"
        rows.append((z["hi"], z["lo"], ts[start], note))
    track = pd.DataFrame(rows, columns=["zone_high", "zone_low", "zone_start", "event"])
    track.insert(0, "ts", bars["ts"].to_numpy())
    return track, signals, zones


def find_basin_signals(chain, typ, strike, day, tf):
    """Basin entries for one contract on one day, using all its earlier days as history."""
    c = chain[(chain["typ"] == typ) & (chain["strike"] == strike)]
    t = pd.to_datetime(c["ts"])
    c = c[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END) & (t.dt.date <= day)]
    c = c.drop_duplicates("ts").sort_values("ts")
    if c.empty:
        return []
    bars = resample(c[COLS], tf).reset_index(drop=True)
    _, signals, _ = basin_track(bars, tf)
    return [s for s in signals if s.at.date() == day]


def to_fbd(b):
    """Wrap a basin entry as an FbdSignal so run_day, the logger and the viewer work unchanged.
    break_at carries the zone's start time, so the viewer can draw the zone from where it began."""
    return FbdSignal(b.zone_low, b.zone_high, b.zone_start, b.at, 0, b.zone_low, b.entry, b.stop)