# level_dir.py - proposal 31 (user rules, 6 Dec): direction from yesterday's close-based high/low.
#
# Rules exactly as the user fixed them:
#   1. Levels = yesterday's CLOSE-based high and low (highest / lowest 1-min close in the session).
#      Earlier days are used only when spot is outside yesterday's range: walk back day by day until a level
#      is found on that side. Today's own running high / low are NOT levels.
#   2. Direction = the nearest level spot is heading to (option C). Set from spot at the first 5-min close.
#      Nearest level above -> CE side; nearest level below -> PE side.
#   3. Only basin trades on the current side are taken. An opposite-side basin breakout counts as a reversal
#      and switches sides ONLY after spot has touched / crossed the target level (1-min high >= level above,
#      or 1-min low <= level below). Before that, opposite-side signals are skipped.
#   4. After a switch, that breakout is taken and the new target is the nearest level in the new direction.
# Choices I had to make (not stated by the user; listed in STRATEGY_SPEC): spot reference = 1-min candles,
# walk-back limit 20 days, signal time = signal candle close.
import pandas as pd

from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

WALK_BACK = 20


def local(x):
    x = pd.to_datetime(x)
    if isinstance(x, pd.Series):
        return x.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None) if x.dt.tz is not None else x
    return x.tz_convert("Asia/Kolkata").tz_localize(None) if x.tzinfo is not None else x


def prepare(spot_1m):
    """Session 1-min spot with local time + per-day close-based high/low."""
    s = spot_1m.copy()
    s["t"] = local(s["ts"])
    s = s[(s["t"].dt.time >= SESSION_START) & (s["t"].dt.time < SESSION_END)].sort_values("t")
    s["date"] = s["t"].dt.date
    days = s.groupby("date").agg(chigh=("close", "max"), clow=("close", "min"))
    return s, days


def level_above(px, day, days):
    past = days[days.index < day]
    for i in range(1, min(WALK_BACK, len(past)) + 1):
        row = past.iloc[-i]
        found = [v for v in (row.chigh, row.clow) if v > px]
        if found:
            return min(found), past.index[-i]
    return None, None


def level_below(px, day, days):
    past = days[days.index < day]
    for i in range(1, min(WALK_BACK, len(past)) + 1):
        row = past.iloc[-i]
        found = [v for v in (row.chigh, row.clow) if v < px]
        if found:
            return max(found), past.index[-i]
    return None, None


def filter_signals(signals, s, days, day, tf):
    """signals = [(fbd, typ, strike)]. Returns (kept signals, log rows)."""
    bars = s[s["date"] == day]
    if bars.empty or not signals:
        return signals, []
    first = bars[bars["t"] < bars["t"].iloc[0] + pd.Timedelta(minutes=5)]
    px0 = float(first["close"].iloc[-1])
    up, up_day = level_above(px0, day, days)
    dn, dn_day = level_below(px0, day, days)
    if up is None and dn is None:
        return signals, [{"day": day, "event": "no levels, all signals kept"}]
    if dn is None or (up is not None and up - px0 <= px0 - dn):
        side, target, tday = "CE", up, up_day
    else:
        side, target, tday = "PE", dn, dn_day
    log = [{"day": day, "time": first["t"].iloc[-1], "event": "start", "spot": px0, "side": side,
            "target": target, "level_day": tday, "above": up, "below": dn}]
    reached, seen_to = False, bars["t"].iloc[0] - pd.Timedelta(minutes=1)
    kept = []
    order = sorted(signals, key=lambda x: local(x[0].reclaim_at))
    for f, typ, strike in order:
        when = local(f.reclaim_at) + pd.Timedelta(minutes=tf)          # signal candle close
        if not reached:
            seg = bars[(bars["t"] > seen_to) & (bars["t"] < when)]
            hit = seg[seg["high"] >= target] if side == "CE" else seg[seg["low"] <= target]
            if not hit.empty:
                reached = True
                log.append({"day": day, "time": hit["t"].iloc[0], "event": "target reached", "side": side,
                            "target": target})
            seen_to = max(seen_to, when - pd.Timedelta(minutes=1))
        if typ == side:
            kept.append((f, typ, strike))
            log.append({"day": day, "time": when, "event": "kept", "typ": typ, "strike": strike,
                        "entry": f.entry, "side": side})
        elif reached:
            px = float(bars[bars["t"] < when]["close"].iloc[-1])
            side, old = typ, target
            # the new target lies beyond the level we just reversed at (else that same level re-triggers at once)
            ref = px if old is None else (max(px, old) if side == "CE" else min(px, old))
            target, tday = (level_above if side == "CE" else level_below)(ref, day, days)
            reached = target is None                            # no level that way: stay free to switch back
            seen_to = when - pd.Timedelta(minutes=1)            # new target is watched from the switch on
            kept.append((f, typ, strike))
            log.append({"day": day, "time": when, "event": "SWITCH + kept", "typ": typ, "strike": strike,
                        "entry": f.entry, "side": side, "spot": px, "target": target, "level_day": tday})
        else:
            log.append({"day": day, "time": when, "event": "skipped (target not reached)", "typ": typ,
                        "strike": strike, "entry": f.entry, "side": side, "target": target})
    return kept, log