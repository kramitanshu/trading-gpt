from datetime import date, time

import pandas as pd

from tgpt.strategy.premium_zones import contract_day, find_premium_accumulation

from tgpt.candles.bars import resample
from tgpt.fyers.store import CandleStore
from tgpt.strategy.day_setup import day_setup
from tgpt.strategy.premium_zones import contract_day
from tgpt.strategy.spot_levels import (
    day_channel,
    detect_channels,
    fib_pullback,
    opening_range,
    yesterday_levels,
)


store = CandleStore("data")
spot = store.load_clean("NSE:NIFTY50-INDEX", "1")
vix = store.load_clean("NSE:INDIAVIX-INDEX", "1")

d = date(2026, 11, 20)

# Step 1: VIX range and strikes
print(day_setup(spot, vix, d))

# Step 2a: opening range and yesterday's levels
print(opening_range(spot, d))
for z in yesterday_levels(spot, d):
    print(z)

# Step 2b: 5-min channels
day_1min = spot[pd.to_datetime(spot["ts"]).dt.date == d]
bars5 = resample(day_1min, 5)
for c in detect_channels(bars5, 5):
    print(c.kind, c.start.time(), c.end.time(), c.width,
          c.lower_start, c.upper_start, c.valid, c.broken_at, c.break_dir, c.break_type)

# Day channel (15-min, context only)
for t in [time(10, 15), time(12, 0), time(14, 0), time(15, 30)]:
    print(t, day_channel(spot, d, t))

# Step 2c: Fibonacci pullback zone
for t in [time(10, 20), time(12, 0), time(13, 20), time(15, 30)]:
    print(t, fib_pullback(spot, d, t))

from pathlib import Path
from tgpt.options.download import load_expiry
from tgpt.strategy.premium_zones import contract_day, find_premium_accumulation, find_supply_zones, remembered_zones

chain = load_expiry(Path("data"), "NSE:NIFTY50-INDEX", "2026-11-23")
setup = day_setup(spot, vix, d)

for typ, strike in [("CE", setup.ce_strike), ("PE", setup.pe_strike)]:
    c = contract_day(chain, typ, strike, d)
    bars = resample(c[["ts", "open", "high", "low", "close", "volume"]], 5)
    print(typ, strike, len(c), "one-min candles")

    for pct in (0.10, 0.15):
        print(f"  zones at {pct:.0%}:")
        for z in find_premium_accumulation(bars, max_pct=pct):
            print("   ", z.low, z.high, z.start.time(), z.end.time(), z.candles)

    for s in find_supply_zones(bars):
        print("    supply", s.low, s.high, s.top_at.time(), s.confirmed.time(), s.candles_to_confirm)


until = pd.Timestamp("2026-11-23 10:00", tz="Asia/Kolkata")
acc, sup = remembered_zones(chain, "CE", 25600, until, 5)
for z in acc:
    print("  acc   ", z.start.date(), z.low, z.high, z.start.time(), z.end.time())
for s in sup:
    print("  supply", s.top_at.date(), s.low, s.high, s.top_at.time())

from tgpt.strategy.triggers import find_fbds, tradeable

for typ, strike in [("CE", setup.ce_strike), ("PE", setup.pe_strike)]:
    print("FBDs", typ, strike)
    for f in [f for f in find_fbds(chain, typ, strike, d, 5) if tradeable(f, 5)]:
        print("   ", f.break_at.time(), "->", f.reclaim_at.time(), "base", f.zone_low, f.zone_high,
              "low", f.setup_low, "entry", f.entry, "stop", f.stop)

from tgpt.strategy.trade_manager import run_day
from tgpt.strategy.logger import log_day

bars_by_typ, signals = {}, []
for typ, strike in [("CE", setup.ce_strike), ("PE", setup.pe_strike)]:
    c = contract_day(chain, typ, strike, d)
    bars_by_typ[typ] = resample(c[["ts", "open", "high", "low", "close", "volume"]], 5)
    signals += [(f, typ, strike) for f in find_fbds(chain, typ, strike, d, 5) if tradeable(f, 5)]

trades, decisions = run_day(signals, bars_by_typ)     # run the day once
log_day(trades, decisions, d, 5)                      # write the CSVs once

for t in trades:                                      # then print each trade
    print(t.typ, t.strike, t.entry_at.time(), t.entry, "->", t.exit_at.time(), t.exit_reason,
          round(t.pnl_points, 2), "pts", t.pnl_rs, "Rs")
    for e in t.events:
        print("      ", e[0].time(), e[1], e[2], e[3])