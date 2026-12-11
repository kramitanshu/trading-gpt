"""Basin v6 - the user's rule set of 4 Dec 2026 (STRATEGY_SPEC.md, cases 1-10).
basin.py (v5.1) is left untouched so both can be run and compared.

Zone building (same as v5.1):
  1. A red candle CLOSES below the zone low -> the zone ends; a new zone starts with the next candle.
  2. Sweep: a wick below the zone low that closes back inside moves the zone low down.
  3. Only candles that CLOSE INSIDE the zone lift the zone high with their wick.
  4. Reset (100% gap -> rebuild over the last 60 min) and the 30-minute save are unchanged.
New in v6 (user, 4 Dec):
  5. Lock: once a candle closes above the zone high, the zone's range is locked
     (no more wick lifts, no more sweeps). It stays the live zone until a red close below its low.
  6. Kept zones stay until expiry with their fixed range (the whole contract history is used).
  7. Swing high: a bounce only counts if it breaks the previous high -> the highest high so far.
  8. Valid base: swing high >= (1 + BASE_PCT) x zone low. Otherwise the zone is drawn but never traded.
  9. Merge (option B): nearest kept zone above whose low is within MERGE_GAP of the live zone's high
     (overlapping zones count). Then the entry needs a green close above THAT zone's high.
     No such zone -> the zone trades off its own high.
 10. Failed merge: if the live zone falls (red close below its low) while it was merged,
     no trade until a zone low is <= half of the failure price (100% fall).
     Failure price = the zone low ("low") or the close of the breaking candle ("close") - still open.
     A second failure during a lockout does not move the level (the first failure price counts).
 10b. lockout="pair" (user, 5 Dec): no lockout. After a merged setup fails, the next trade must be a
     merged (2-zone) trade; a single-zone breakout is skipped. Cleared by the next merged entry.
 11. Stop = lowest low of the last 3 candles including the entry candle.
 12. Proposal 2, testing only (start_rule, default "off" = v6 as before):
     "wait" (A): a red candle that closes below the previous candle's low can't start a zone
                 (the fall is still going); the first candle that doesn't do that starts it.
     "tall" (B): a candle whose range (high - low) is more than START_MAX of its high can't start a zone.
 13. Proposal 23, testing only (base_map, default None = rule 8 as before): the valid-base % depends on
     the breakout candle's close (= entry premium). base_map = [(from_price, pct), ...]; the highest
     from_price <= close wins; below the lowest one, base_pct is used.
 10c. lockout="track" (proposal 29, user 5 Dec, testing): no lockout. When a merged setup fails (red close
     below the live zone = zone2), track ONE box from zone2's low down to the lowest low since the failure.
     The box is fixed once a candle closes back above zone2's low. Entry only on a green close above zone2's
     high (the 2-zone breakout). If the fixed box fails (red close below its low), shift one level down:
     zone2 := the box, a new box starts. Normal entries are paused while tracking; tracking ends at the entry.
 14. Proposal 27, testing only (cap_map, default None = rule 3 as before): zone-height cap by premium.
     cap_map = [(from_price, pct), ...] looked up with the zone LOW. A wick that would lift the zone high
     above zone low x (1 + pct) locks the zone instead (range fixed, like a close above). The next green
     close above the zone high is the breakout -> earlier entry on slow climbs.
"""
import pandas as pd

from tgpt.candles.bars import resample
from tgpt.strategy.basin import (COLS, LOOKBACK_MIN, MIN_HOLD_MIN, RESET_PCT, STOP_CANDLES,
                                 BasinSignal, BasinZone, to_fbd)
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

BASE_PCT = 0.90           # user, 4 Dec: swing high at least 90% above the zone low
MERGE_GAP = 0.15          # user, 4 Dec: 10-15% (run both)
LOCKOUT = "low"           # "low", "close", "off" or "pair" (see rule 10b)
START_RULE = "off"        # proposal 2 (user, 5 Dec, testing): "off", "wait" (A) or "tall" (B)
START_MAX = 0.30          # B: a candle whose range is more than this share of its high can't start a zone


def parse_base_map(text):
    """'50:0.4,100:0.3,150:1.0' -> [(50.0, 0.4), (100.0, 0.3), (150.0, 1.0)]"""
    if not text:
        return None
    return sorted((float(a), float(b)) for a, b in (p.split(":") for p in text.split(",")))


def _base_for(price, base_pct, base_map):
    """13. Valid-base % for this entry premium."""
    pct = base_pct
    for start, p in base_map or []:
        if price >= start:
            pct = p
    return pct


def _pending():
    return {"hi": float("nan"), "lo": float("nan"), "locked": False, "pending": True}


def _can_start(i, o, h, l, c, start_rule, start_max):
    """12. Proposal 2: may candle i start a new zone?"""
    if start_rule == "wait" and i > 0 and c[i] < o[i] and c[i] < l[i - 1]:
        return False
    if start_rule == "tall" and h[i] > 0 and (h[i] - l[i]) / h[i] > start_max:
        return False
    return True


def _step(i, o, h, l, c, z, start_rule=START_RULE, start_max=START_MAX, cap_map=None):
    """Zone building only (rules 1-3, 5 and 12). Returns 'start', 'wait', 'fall', 'lock' or None."""
    red = c[i] < o[i]
    if z["pending"]:
        if not _can_start(i, o, h, l, c, start_rule, start_max):
            return "wait"
        z.update(hi=h[i], lo=l[i], locked=False, pending=False)
        return "start"
    if red and c[i] < z["lo"]:                                   # 1. real fall
        z.update(_pending())
        return "fall"
    if z["locked"]:                                              # 5. range is fixed
        return None
    if l[i] < z["lo"]:                                           # 2. sweep
        z["lo"] = l[i]
    if c[i] > z["hi"]:                                           # 5. close above -> lock
        z["locked"] = True
        return "lock"
    if h[i] > z["hi"]:                                           # 3. wick of a candle that closed inside
        if cap_map and h[i] > z["lo"] * (1 + _base_for(z["lo"], float("inf"), cap_map)):
            z["locked"] = True                                   # 14. zone would get too tall -> lock
            return "cap"
        z["hi"] = h[i]
    return None


def _build(o, h, l, c, start, end, start_rule=START_RULE, start_max=START_MAX, cap_map=None):
    """Rebuild a zone after the tallest candle in start..end-1 (same as v5.1)."""
    w = max(range(start, end), key=lambda j: h[j])
    z = _pending()
    for j in range(w + 1, end):
        _step(j, o, h, l, c, z, start_rule, start_max, cap_map)
    return z


def _partner(z, zones, gap):
    """9. Nearest kept zone above the live zone, within the merge gap."""
    above = [q for q in zones if q.high > z["hi"] and q.low <= z["hi"] * (1 + gap)]
    return min(above, key=lambda q: q.low) if above else None


def basin_track(bars, tf, reset_pct=RESET_PCT, lookback_min=LOOKBACK_MIN, min_hold_min=MIN_HOLD_MIN,
                stop_candles=STOP_CANDLES, base_pct=BASE_PCT, merge_gap=MERGE_GAP, lockout=LOCKOUT,
                start_rule=START_RULE, start_max=START_MAX, base_map=None, cap_map=None, merge_max_w=None):
    """Same return shape as basin.basin_track: (track, signals, kept zones)."""
    o, h, l, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    ts = list(pd.to_datetime(bars["ts"]))
    lb, hold = max(1, lookback_min // tf), max(1, min_hold_min // tf)
    z = _pending()
    top, start = h[0], 1
    swing = h[0]                                                 # 7. highest high so far
    armed, merged, lock_at = True, None, None                    # lock_at = failure price of a failed merge
    need_merge = False                                           # 10b. after a failed merge (lockout="pair")
    trk = None                                                   # 10c. tracking box (lockout="track")
    rows = [(float("nan"), float("nan"), ts[0], float("nan"), "first candle (wall)")]
    signals, zones = [], []

    def save(hi, lo, first, last):
        if hi == hi and last - first + 1 >= hold:
            zones.append(BasinZone(round(lo, 2), round(hi, 2), ts[first], ts[last], last - first + 1))

    for i in range(1, len(c)):
        hi0, lo0 = z["hi"], z["lo"]
        event = _step(i, o, h, l, c, z, start_rule, start_max, cap_map)
        note = {"start": "zone starts", "fall": "fall: zone ended", "lock": "close above: zone locked",
                "cap": "zone too tall (cap): zone locked",
                "wait": f"zone waits ({'still falling' if start_rule == 'wait' else 'candle too tall'})"
                }.get(event, "")
        if not event and z["hi"] > hi0:
            note = "wick: zone high moved up"
        elif not event and z["lo"] < lo0:
            note = "sweep: zone low moved down"

        if event == "start":
            start, armed = i, True
        elif event == "fall":
            save(hi0, lo0, start, i - 1)
            if merged is not None and lockout == "pair":       # 10b. failed -> next trade needs 2 zones
                need_merge = True
                note += " | merged setup failed: next trade needs 2-zone confirmation"
            elif merged is not None and lockout == "track" and trk is None:              # 10c.
                trk = {"alo": lo0, "ahi": hi0, "blo": l[i], "fixed": False, "armed": True}
                note += f" | merged setup failed: tracking down from {lo0:.2f}, entry above {hi0:.2f}"
            elif merged is not None and lockout in ("low", "close") and lock_at is None:   # 10. merged setup failed
                lock_at = lo0 if lockout == "low" else c[i]
                note += f" | merged setup failed: no trade until a zone low <= {lock_at / 2:.2f}"
            merged = None

        target = float("nan")
        in_track = trk is not None
        if in_track:                                             # 10c. tracking box
            if not trk["fixed"]:
                trk["blo"] = min(trk["blo"], l[i])
                if c[i] > trk["alo"]:
                    trk["fixed"] = True
            elif c[i] < o[i] and c[i] < trk["blo"]:              # the fixed pair failed -> one level down
                trk.update(ahi=trk["alo"], alo=trk["blo"], blo=l[i], fixed=False, armed=True)
                note += f" | track: pair failed, next level {trk['alo']:.2f}-{trk['ahi']:.2f}"
            target = trk["ahi"]
            if c[i] > o[i] and c[i] > trk["ahi"]:
                valid = swing >= (1 + _base_for(c[i], base_pct, base_map)) * trk["blo"]
                if trk["armed"] and valid:
                    above = [q.low for q in zones if q.low > c[i]]
                    room = round(min(above) / c[i] - 1, 2) if above else None
                    stop = float(l[max(0, i - stop_candles + 1):i + 1].min())
                    signals.append(BasinSignal(ts[i], round(c[i], 2), round(stop, 2), round(trk["blo"], 2),
                                               round(trk["ahi"], 2), room, ts[start]))
                    note += " | ENTRY (track 2-zone)"
                    trk, armed = None, False
                elif trk["armed"]:
                    note += " | track breakout skipped: not a valid base"
                    trk["armed"] = False
            elif c[i] <= trk["ahi"]:
                trk["armed"] = True
        if not z["pending"] and not in_track:
            merged = _partner(z, zones, merge_gap)
            if merged is not None and merge_max_w is not None and z["hi"] > z["lo"] * (1 + merge_max_w):
                merged = None                                    # proposal 37: lower zone too wide to merge
            target = merged.high if merged else z["hi"]
            if lock_at is not None and z["lo"] <= lock_at / 2:  # 10. fell 100% -> lockout over
                lock_at = None
                note += " | lockout over"
            if c[i] > o[i] and c[i] > target:                    # breakout of the (merged) box
                valid = swing >= (1 + _base_for(c[i], base_pct, base_map)) * z["lo"]   # 8. / 13.
                single = need_merge and merged is None           # 10b.
                if armed and valid and lock_at is None and not single:
                    if merged:
                        need_merge = False
                    above = [q.low for q in zones if q.low > c[i]]
                    room = round(min(above) / c[i] - 1, 2) if above else None
                    stop = float(l[max(0, i - stop_candles + 1):i + 1].min())
                    signals.append(BasinSignal(ts[i], round(c[i], 2), round(stop, 2), round(z["lo"], 2),
                                               round(target, 2), room, ts[start]))
                    note += " | ENTRY" + (" (merged)" if merged else "")
                elif armed:
                    why = ("not a valid base" if not valid else "lockout" if lock_at is not None
                           else "needs 2-zone confirmation")
                    note += f" | breakout skipped: {why}"
                armed = False
            elif z["lo"] <= c[i] <= target:                      # back inside the box -> re-armed
                armed = True

        swing = max(swing, h[i])
        top = max(top, h[i])
        if top >= (1 + reset_pct) * c[i]:                        # reset (unchanged from v5.1)
            if not z["pending"]:
                save(z["hi"], z["lo"], start, i)
            z = _build(o, h, l, c, max(0, i - lb + 1), i + 1, start_rule, start_max, cap_map)
            top = h[i] if z["pending"] else z["hi"]
            start, merged = i, None
            note += " | reset (100%): zone rebuilt"
        rows.append((z["hi"], z["lo"], ts[start], target, note.strip(" |")))

    track = pd.DataFrame(rows, columns=["zone_high", "zone_low", "zone_start", "target", "event"])
    track.insert(0, "ts", bars["ts"].to_numpy())
    return track, signals, zones


def find_basin6_signals(chain, typ, strike, day, tf, **rules):
    """v6 entries for one contract on one day, using all its earlier days as history."""
    c = chain[(chain["typ"] == typ) & (chain["strike"] == strike)]
    t = pd.to_datetime(c["ts"])
    c = c[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END) & (t.dt.date <= day)]
    c = c.drop_duplicates("ts").sort_values("ts")
    if c.empty:
        return []
    bars = resample(c[COLS], tf).reset_index(drop=True)
    track, signals, _ = basin_track(bars, tf, **rules)
    merged_at = set(pd.to_datetime(track.loc[track["event"].str.contains("ENTRY (merged)", regex=False, na=False),
                                             "ts"]))
    MERGED_ENTRIES.update((typ, float(strike), t) for t in merged_at)   # proposal 37: side-off needs these
    return [s for s in signals if s.at.date() == day]


MERGED_ENTRIES = set()     # (typ, strike, signal time) of every merged-setup entry found so far