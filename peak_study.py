# peak_study.py - read-only: how high did the premium go after each entry, measured from entry and from our stop?
#   python peak_study.py results_v6_slD_cap50 val26_slD_cap50
# For every trade (the run's own stop, same day until 15:15):
#   peak_before_stop  = highest premium from entry until the stop was hit (or 15:15 if never hit)
#   peak_day          = highest premium from entry until 15:15 (even after the stop)
# Shown as % above entry and as R = (peak - entry) / (entry - stop), i.e. multiples of what the stop risked.
# Changes nothing; saves peak_study.csv in each run folder.
import argparse
from pathlib import Path

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.options.download import load_expiry
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]
BANDS = ["under 20", "20-50", "50-100", "100-150", "150+"]
PCT_B = [-999, 0, 10, 25, 50, 100, 9999]
PCT_L = ["never above entry", "0-10%", "10-25%", "25-50%", "50-100%", "100%+"]


def local(x):
    x = pd.to_datetime(x)
    if isinstance(x, pd.Series):
        return x.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None) if x.dt.tz is not None else x
    return x.tz_convert("Asia/Kolkata").tz_localize(None) if x.tzinfo is not None else x


def peaks(bars, entry, stop):
    hit = bars.index[bars["low"] <= stop]
    k = hit[0] if len(hit) else None
    before = bars if k is None else bars.loc[:k]                # the stop candle's own high counts
    pb = float(before["high"].max()) if not before.empty else entry
    pd_ = float(bars["high"].max()) if not bars.empty else entry
    return pb, pd_, k is not None


def study(run, tf, underlying=UNDERLYING, scale=1.0):
    folder = Path(run) / f"tf_{tf}"
    trades, days = pd.read_csv(folder / "trades.csv"), pd.read_csv(folder / "days.csv")
    cache, rows = {}, []
    for _, t in trades.iterrows():
        exp = days.loc[days["day"] == t["day"], "expiry"].iloc[0]
        if exp not in cache:
            cache = {exp: load_expiry(Path("data"), underlying, exp)}
        chain = cache[exp]
        c = chain[(chain["typ"] == t["typ"]) & (chain["strike"] == float(t["strike"]))]
        tt = local(c["ts"])
        c = c[(tt.dt.date == pd.Timestamp(t["day"]).date()) & (tt.dt.time >= SESSION_START)
              & (tt.dt.time < SESSION_END)]
        bars = resample(c.drop_duplicates("ts").sort_values("ts")[COLS], tf).reset_index(drop=True)
        bt = local(bars["ts"])
        bars = bars[(bt > local(t["entry_at"])) & (bt.dt.strftime("%H:%M") <= "15:15")].reset_index(drop=True)
        e, s = float(t["entry"]), float(t["stop"])
        pb, pday, stopped = peaks(bars, e, s)
        risk = max(e - s, 0.01)
        rows.append({"run": run, "day": t["day"], "typ": t["typ"], "strike": t["strike"], "entry": e, "stop": s,
                     "stop_pct": round(100 * (e - s) / e, 1), "stopped": "stopped" if stopped else "not stopped",
                     "peak_before_stop": pb, "peak_day": pday,
                     "pb_pct": round(100 * (pb / e - 1), 1), "pday_pct": round(100 * (pday / e - 1), 1),
                     "pb_R": round((pb - e) / risk, 2), "pday_R": round((pday - e) / risk, 2),
                     "exit_reason": t["exit_reason"], "net_rs": t["net_rs"]})
    out = pd.DataFrame(rows)
    global BANDS
    e = [round(x * scale) for x in (20, 50, 100, 150)]
    BANDS = [f"under {e[0]}", f"{e[0]}-{e[1]}", f"{e[1]}-{e[2]}", f"{e[2]}-{e[3]}", f"{e[3]}+"]
    out["band"] = pd.cut(out["entry"], [0] + e + [float("inf")], labels=BANDS, right=False).astype(str)
    out.to_csv(folder / "peak_study.csv", index=False)
    return out


def show(df, title):
    df = df.copy()
    df["peak (before stop)"] = pd.cut(df["pb_pct"], PCT_B, labels=PCT_L, right=False)
    print(f"\n=== {title}  ({len(df)} trades, {int((df['exit_reason'] == 'stop').sum())} lost at the stop; "
          f"'stopped' below = price later fell back to the first stop, even after bookings)")
    print("medians:  stop %", df["stop_pct"].median(), "| peak before stop", f"{df['pb_pct'].median():+.0f}%",
          f"({df['pb_R'].median():.2f} R)", "| peak of the day", f"{df['pday_pct'].median():+.0f}%",
          f"({df['pday_R'].median():.2f} R)")
    tab = pd.crosstab(df["peak (before stop)"], df["stopped"]).reindex(PCT_L, fill_value=0)
    tab["all"] = tab.sum(axis=1)
    tab["all %"] = (100 * tab["all"] / max(len(df), 1)).round(0)
    print(tab.to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--tf", type=int, default=5)
    ap.add_argument("--underlying", default=UNDERLYING, help="BSE:SENSEX-INDEX for Sensex runs")
    ap.add_argument("--scale", type=float, default=1.0, help="premium band edges x this (Sensex 3.3)")
    a = ap.parse_args()
    pd.set_option("display.width", 200)
    for run in a.runs:
        out = study(run, a.tf, a.underlying, a.scale)
        print(f"\n################ {run}")
        show(out, "all entries")
        for b in BANDS:
            if (out["band"] == b).any():
                show(out[out["band"] == b], f"entry {b}")
        st = out[out["exit_reason"] == "stop"]
        if len(st):
            print(f"\nTrades that LOST at the stop ({len(st)}): share that first rose at least X% above entry")
            print("   " + "  ".join(f"+{x}%: {100 * (st['pb_pct'] >= x).mean():.0f}%" for x in (5, 10, 15, 20, 25, 30)))
        print(f"saved {Path(run) / f'tf_{a.tf}' / 'peak_study.csv'}")