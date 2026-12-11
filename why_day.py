# why_day.py - read-only: why did (or didn't) v6 trade a day?
# python why_day.py 2025-08-07 --merge-gap 0.10 --base-pct 0.3 --base-map 50:0.4,100:0.3,150:1.0 --trail 50 --trail-dte 0,1
# Same strike choice, strike trail and filters as run_backtest.py; prints the v6 zone events of each
# traded strike in its time window, every v6 entry signal, and which filter dropped it.
import argparse
from pathlib import Path

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.fyers.store import CandleStore
from tgpt.options.download import list_expiries, load_expiry
from tgpt.strategy.basin import to_fbd
from tgpt.strategy.basin_v6 import basin_track, parse_base_map
from tgpt.strategy.day_setup import day_setup
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START
from tgpt.strategy.strike_trail import in_window, trail_strikes
from tgpt.strategy.triggers import tradeable

UNDERLYING = "NSE:NIFTY50-INDEX"


def local(x):
    """Time-zone-free IST times, so windows and candles compare."""
    x = pd.to_datetime(x)
    if isinstance(x, pd.Series):
        return x.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None) if x.dt.tz is not None else x
    return x.tz_convert("Asia/Kolkata").tz_localize(None) if x.tzinfo is not None else x
COLS = ["ts", "open", "high", "low", "close", "volume"]

ap = argparse.ArgumentParser()
ap.add_argument("day", type=lambda s: pd.Timestamp(s).date())
ap.add_argument("--tf", type=int, default=5)
ap.add_argument("--merge-gap", type=float, default=0.15)
ap.add_argument("--base-pct", type=float, default=0.90)
ap.add_argument("--base-map", default="")
ap.add_argument("--cap-map", default="")
ap.add_argument("--lockout", default="low")
ap.add_argument("--start-rule", default="off")
ap.add_argument("--trail", type=int, default=0)
ap.add_argument("--trail-dte", type=lambda s: [int(x) for x in s.split(",")])
ap.add_argument("--room-dte", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2])
ap.add_argument("--min-room", type=float, default=1.0)
ap.add_argument("--min-premium", type=float, default=0)
ap.add_argument("--all-events", action="store_true", help="also print candles with no event")
a = ap.parse_args()
d = a.day

root = Path("data")
store = CandleStore(root)
spot = store.load_clean(UNDERLYING, "1")
vix = store.load_clean("NSE:INDIAVIX-INDEX", "1")
expiries = list_expiries(root, UNDERLYING)
exp = next(e for e in expiries if e >= d.isoformat())
chain = load_expiry(root, UNDERLYING, exp)
all_days = sorted(pd.to_datetime(spot["ts"]).dt.date.unique())
dte = sum(1 for x in all_days if d < x <= pd.Timestamp(exp).date())
setup = day_setup(spot, vix, d)
if a.trail and (a.trail_dte is None or dte in a.trail_dte):
    windows = trail_strikes(spot, d, setup.ce_strike, setup.pe_strike, step=a.trail)
else:
    windows = [("CE", setup.ce_strike, None, None), ("PE", setup.pe_strike, None, None)]
rules = dict(merge_gap=a.merge_gap, base_pct=a.base_pct, base_map=parse_base_map(a.base_map),
             cap_map=parse_base_map(a.cap_map),
             lockout=a.lockout, start_rule=a.start_rule)
print(f"{d}  expiry {exp}  dte {dte}  CE {setup.ce_strike}  PE {setup.pe_strike}  windows {len(windows)}")

for typ, strike, start, end in windows:
    c = chain[(chain["typ"] == typ) & (chain["strike"] == strike)]
    t = pd.to_datetime(c["ts"])
    c = c[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END) & (t.dt.date <= d)]
    c = c.drop_duplicates("ts").sort_values("ts")
    print(f"\n=== {typ} {strike}  window {start or 'all day'} -> {end or ''}")
    if c.empty:
        print("  no data")
        continue
    bars = resample(c[COLS], a.tf).reset_index(drop=True)
    track, sigs, _ = basin_track(bars, a.tf, **rules)
    tt = local(track["ts"])
    keep = tt.dt.date == d
    if start is not None:
        keep &= tt >= local(start)
    if end is not None:
        keep &= tt <= local(end)
    rows = track[keep]
    if not a.all_events:
        rows = rows[rows["event"].astype(str) != ""]
    for _, r in rows.iterrows():
        print(f"  {pd.Timestamp(r['ts']):%H:%M}  zone {r['zone_low']:.2f}-{r['zone_high']:.2f}"
              f"  entry line {r['target']:.2f}  {r['event']}")
    for s in [s for s in sigs if s.at.date() == d]:
        f = to_fbd(s)
        why = []
        if dte in a.room_dte and s.room is not None and s.room < a.min_room:
            why.append(f"room {s.room:.0%} < {a.min_room:.0%} (zone above too close)")
        if not tradeable(f, a.tf):
            why.append("not tradeable (time / candle check)")
        if not in_window(f, start, end, a.tf):
            why.append("outside this strike's window")
        if a.min_premium and s.entry < a.min_premium:
            why.append(f"entry under {a.min_premium}")
        print(f"  SIGNAL {s.at:%H:%M} entry {s.entry} stop {s.stop} room "
              f"{'none above' if s.room is None else f'{s.room:.0%}'} -> "
              + ("passes filters (sent to trade manager)" if not why else "DROPPED: " + "; ".join(why)))