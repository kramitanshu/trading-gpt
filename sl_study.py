# sl_study.py - read-only stop study (proposal 25). Uses a finished run's trades; changes nothing.
# python sl_study.py results_v6_g10_bmap --pcts 5,10,15,20,25,30,40,50
# For every trade and every stop % (below entry): what happened first - +50% (the first booking, after which
# the stop moves to entry) or the stop? If the stop was hit: did price later run to +50% anyway (shake-out),
# only come back above entry, or keep falling (the stop saved money)? Same for the run's own candle stop.
import argparse
from pathlib import Path

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.options.download import load_expiry
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]
BANDS = ["under 20", "20-50", "50-100", "100-150", "150+"]


def local(x):
    x = pd.to_datetime(x)
    if isinstance(x, pd.Series):
        return x.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None) if x.dt.tz is not None else x
    return x.tz_convert("Asia/Kolkata").tz_localize(None) if x.tzinfo is not None else x


def outcome(bars, entry, stop):
    """First of: +50% or stop. If stop first: what came after, until 15:15."""
    target = entry * 1.5
    for k in range(len(bars)):
        lo, hi = bars["low"].iloc[k], bars["high"].iloc[k]
        if lo <= stop:                                   # stop first (same candle: count the stop, worst case)
            after = bars.iloc[k + 1:]
            if after.empty:
                return "stopped, then kept falling", 0.0
            best = after["high"].max()
            if best >= target:
                return "stopped, then ran to +50% (shake-out)", best / entry - 1
            if best > entry:
                return "stopped, then back above entry only", best / entry - 1
            return "stopped, then kept falling", best / entry - 1
        if hi >= target:
            return "+50% first (safe)", 0.0
    return "neither by 15:15", 0.0


ap = argparse.ArgumentParser()
ap.add_argument("run")
ap.add_argument("--tf", type=int, default=5)
ap.add_argument("--pcts", default="5,10,15,20,25,30,40,50")
ap.add_argument("--underlying", default=UNDERLYING, help="BSE:SENSEX-INDEX for Sensex runs")
ap.add_argument("--scale", type=float, default=1.0, help="premium band edges x this (Sensex 3.3)")
a = ap.parse_args()
pcts = [float(x) for x in a.pcts.split(",")]

folder = Path(a.run) / f"tf_{a.tf}"
trades, days = pd.read_csv(folder / "trades.csv"), pd.read_csv(folder / "days.csv")
_e = [round(x * a.scale) for x in (20, 50, 100, 150)]
BANDS = [f"under {_e[0]}", f"{_e[0]}-{_e[1]}", f"{_e[1]}-{_e[2]}", f"{_e[2]}-{_e[3]}", f"{_e[3]}+"]
trades["band"] = pd.cut(trades["entry"], [0] + _e + [float("inf")], labels=BANDS, right=False).astype(str)
cache, rows = {}, []
for _, t in trades.iterrows():
    exp = days.loc[days["day"] == t["day"], "expiry"].iloc[0]
    if exp not in cache:
        cache = {exp: load_expiry(Path("data"), a.underlying, exp)}
    chain = cache[exp]
    c = chain[(chain["typ"] == t["typ"]) & (chain["strike"] == float(t["strike"]))]
    tt = local(c["ts"])
    c = c[(tt.dt.date == pd.Timestamp(t["day"]).date()) & (tt.dt.time >= SESSION_START) & (tt.dt.time < SESSION_END)]
    bars = resample(c.drop_duplicates("ts").sort_values("ts")[COLS], a.tf).reset_index(drop=True)
    bt = local(bars["ts"])
    bars = bars[(bt > local(t["entry_at"])) & (bt.dt.strftime("%H:%M") <= "15:15")].reset_index(drop=True)
    stops = [("candle stop (run)", t["stop"])] + [(f"{p:g}%", t["entry"] * (1 - p / 100)) for p in pcts]
    for name, stop in stops:
        what, best = outcome(bars, t["entry"], stop)
        rows.append({"day": t["day"], "typ": t["typ"], "strike": t["strike"], "entry_at": t["entry_at"],
                     "entry": t["entry"], "band": t["band"], "stop_rule": name, "stop": round(stop, 2),
                     "outcome": what, "best_after_stop_pct": round(100 * best, 1), "run_net_rs": t["net_rs"]})

out = pd.DataFrame(rows)
out.to_csv(folder / "sl_study.csv", index=False)
order = ["candle stop (run)"] + [f"{p:g}%" for p in pcts]
cols = ["+50% first (safe)", "stopped, then ran to +50% (shake-out)", "stopped, then back above entry only",
        "stopped, then kept falling", "neither by 15:15"]
pd.set_option("display.width", 200)
for band in BANDS:
    b = out[out["band"] == band]
    if b.empty:
        continue
    tab = pd.crosstab(b["stop_rule"], b["outcome"]).reindex(index=order, columns=cols, fill_value=0)
    tab.columns = ["+50% first", "SHAKE-OUT", "back>entry", "kept falling", "neither"]
    print(f"\n=== entry {band}  ({b['day'].nunique()} days, {len(b) // len(order)} trades)")
    print(tab.to_string())
print(f"\nsaved {folder / 'sl_study.csv'}")