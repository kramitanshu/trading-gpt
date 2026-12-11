# retest_only.py - proposal 40 (user, 8 Dec): enter ONLY after a retest of the breakout level.
# Rules (user):
#   - after a breakout signal, watch the next `wait` candles (5-min) of that contract
#   - retest = a candle's WICK (low) comes back to within `band` above the breakout level (zone high, frozen
#     at the breakout; merged setups: the merged high). The close does not matter.
#   - if a candle hits the signal's stop first (low <= stop), the setup is dropped (no trade)
#   - no retest within `wait` candles -> no trade
# Fill (my choice, logged in STRATEGY_SPEC): a buy at the retest level = zone high x (1 + band), or the
# candle's open if it opened below that level. The stop stays the breakout signal's stop price. The ladder
# (+50%, +100% ...) counts from this fill, like every other entry. Retests at or after 15:15 are not taken.
from dataclasses import replace
from datetime import time

import pandas as pd

from tgpt.strategy.trade_manager import zone_high_of

LAST_ENTRY = time(15, 15)


def apply(signals, bars_by_typ, band=0.03, wait=2, at_close=False):
    """signals = [(sig, typ, strike)] -> (retest signals to trade, [(sig, typ, strike, reason)] dropped).
    at_close (proposal 41, user 8 Dec): buy at the retest candle's CLOSE, only if it closes above zone high;
    stop = that candle's LOW (replaces the % stop). Skip if it closes at/below zone high."""
    keep, dropped = [], []
    for s, typ, strike in signals:
        zh = zone_high_of(s)
        bars = bars_by_typ.get((typ, strike))
        if zh is None or bars is None:
            dropped.append((s, typ, strike, "skipped: retest-only, no zone high / bars"))
            continue
        t = pd.to_datetime(bars["ts"])
        nxt = bars[t > s.reclaim_at].head(wait)
        level, why = zh * (1 + band), "skipped: retest-only, no retest"
        for _, b in nxt.iterrows():
            ts = pd.Timestamp(b["ts"])
            if not at_close and b["low"] <= s.stop:
                why = "skipped: retest-only, stop hit before retest"
                break
            if b["low"] <= level:
                if ts.time() >= LAST_ENTRY:
                    why = "skipped: retest-only, retest after 15:15"
                    break
                if at_close:
                    if float(b["close"]) <= zh:
                        why = "skipped: retest-only, retest closed inside zone"
                        break
                    keep.append((replace(s, reclaim_at=ts, entry=round(float(b["close"]), 2),
                                         stop=round(float(b["low"]), 2)), typ, strike))
                    why = None
                    break
                fill = round(min(level, float(b["open"])), 2)
                keep.append((replace(s, reclaim_at=ts, entry=fill), typ, strike))
                why = None
                break
        if why:
            dropped.append((s, typ, strike, why))
    return keep, dropped