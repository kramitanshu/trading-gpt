# retest_study.py - read-only (proposal 40, user 8 Dec): would "enter only after a retest" have been better?
#   python retest_study.py results_v6_slD_cap50 val26_slD_cap50 final_slD_cap50
#   python retest_study.py sx_S1_25 sx_S1_26a sx_S1_26b --underlying BSE:SENSEX-INDEX
# Retest (user): in the next --wait candles after the breakout candle, a WICK comes back to within --band above
# the breakout level (zone high, frozen at the breakout) - the close does not matter - without hitting the stop.
# For every trade of a finished run it shows: retested or not, and how each group did as traded.
# Estimate of "retest only": the retested trades alone, bought at the retest level (zone high x (1 + band),
# or the candle open if it opened below) instead of the breakout close, with the same exits.
import argparse
from pathlib import Path

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.options.download import load_expiry

COLS = ["ts", "open", "high", "low", "close", "volume"]


def local(x):
    x = pd.to_datetime(x)
    if isinstance(x, pd.Series):
        return x.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None) if x.dt.tz is not None else x
    return x.tz_convert("Asia/Kolkata").tz_localize(None) if x.tzinfo is not None else x


def study(run, und, band, wait, tf=5):
    f = Path(run) / f"tf_{tf}"
    tr, days = pd.read_csv(f / "trades.csv"), pd.read_csv(f / "days.csv")
    sg = pd.read_csv(f / "signals.csv")
    sg = sg[sg["decision"] == "taken"][["day", "typ", "strike", "reclaim_at", "base_high"]]
    sg["strike"] = sg["strike"].astype(float)
    tr["strike"] = tr["strike"].astype(float)
    tr = tr.merge(sg.rename(columns={"reclaim_at": "entry_at"}).drop_duplicates(["day", "typ", "strike", "entry_at"]),
                  on=["day", "typ", "strike", "entry_at"], how="left")
    nz = tr["pnl_points"] != 0
    lot = float((tr.loc[nz, "pnl_rs"] / tr.loc[nz, "pnl_points"]).median()) if nz.any() else 65.0
    cache, rows = {}, []
    for _, t in tr.iterrows():
        zh = t["base_high"]
        exp = days.loc[days["day"] == t["day"], "expiry"].iloc[0]
        if exp not in cache:
            cache = {exp: load_expiry(Path("data"), und, exp)}
        ch = cache[exp]
        c = ch[(ch["typ"] == t["typ"]) & (ch["strike"] == t["strike"])]
        c = c[local(c["ts"]).dt.date == pd.Timestamp(t["day"]).date()]
        bars = resample(c.drop_duplicates("ts").sort_values("ts")[COLS], tf).reset_index(drop=True)
        nxt = bars[local(bars["ts"]) > local(pd.Series([t["entry_at"]]))[0]].head(wait)
        fill, how = None, "no retest"
        if pd.notna(zh):
            level = zh * (1 + band)
            for _, b in nxt.iterrows():
                if b["low"] <= t["stop"]:
                    how = "stopped before retest"
                    break
                if b["low"] <= level:
                    fill = min(level, float(b["open"]))
                    how = "retest (close above)" if b["close"] > zh else "retest (closed inside)"
                    break
        else:
            how = "no zone found"
        gain = (t["entry"] - fill) * t["lots"] * lot if fill is not None else 0.0
        rows.append({"day": t["day"], "typ": t["typ"], "entry": t["entry"], "zone_high": zh, "retest": how,
                     "fill": fill, "net_rs": t["net_rs"], "retest_only_net": t["net_rs"] + gain if fill else None})
    x = pd.DataFrame(rows)
    x.to_csv(f / "retest_study.csv", index=False)
    return x, lot


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--underlying", default="NSE:NIFTY50-INDEX")
    ap.add_argument("--band", type=float, default=0.03)
    ap.add_argument("--wait", type=int, default=2)
    a = ap.parse_args()
    pd.set_option("display.width", 200)
    for run in a.runs:
        x, lot = study(run, a.underlying, a.band, a.wait)
        print(f"\n================ {run}  ({len(x)} trades, lot {lot:.0f}, NET as run Rs {x['net_rs'].sum():,.0f})")
        g = x.groupby("retest").agg(trades=("net_rs", "size"), win=("net_rs", lambda v: round(100 * (v > 0).mean())),
                                    net=("net_rs", lambda v: round(v.sum())), avg=("net_rs", lambda v: round(v.mean())))
        print(g.to_string())
        top = x.nlargest(10, "net_rs")
        print(f"top 10 winners (Rs {top['net_rs'].sum():,.0f}): retested {top['retest'].str.startswith('retest').sum()}")
        r = x[x["retest_only_net"].notna()]
        print(f"RETEST ONLY estimate: {len(r)} trades, NET Rs {r['retest_only_net'].sum():,.0f} "
              f"(win {100 * (r['retest_only_net'] > 0).mean():.0f}%)  vs as run Rs {x['net_rs'].sum():,.0f}")
        print(f"saved {Path(run) / 'tf_5' / 'retest_study.csv'}")