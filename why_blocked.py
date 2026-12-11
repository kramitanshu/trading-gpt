# why_blocked.py - run with:
#   python why_blocked.py results_v51_check results_v6_g10_mix --merge-gap 0.10
"""For every trade that run A took and run B did not, replay the v6 rules on that contract
and print what v6 saw at that candle: its zone, its entry line (target) and the reason it
did not enter. Read-only: changes nothing, only explains."""
import argparse
from pathlib import Path

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.options.download import load_expiry
from tgpt.strategy.basin_v6 import basin_track
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]


def local(x):
    """Wall-clock time without the timezone, so tz-aware and naive timestamps compare."""
    x = pd.to_datetime(x)
    if isinstance(x, pd.Series):
        return x.dt.tz_localize(None) if x.dt.tz is not None else x
    return x.tz_localize(None) if x.tzinfo is not None else x


def key(t):
    return t["day"] + t["typ"] + t["strike"].astype(str) + t["entry_at"]


def reason(note, close, target):
    if target != target:
        return "no v6 zone at that candle (waiting for the next candle after a fall)"
    if "not a valid base" in note:
        return "90% valid-base check"
    if "2-zone" in note:
        return "needs 2-zone confirmation (after a failed merge)"
    if "lockout" in note:
        return "lockout (after a failed merge)"
    if target == target and close <= target:
        return "close below v6 entry line (merged box / taller zone)"
    if "ENTRY" in note:
        return "v6 signal existed -> blocked later (room / trail window / max per day)"
    return "not armed (no close back inside the box since the last breakout)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_a")
    ap.add_argument("run_b")
    ap.add_argument("--tf", type=int, default=5)
    ap.add_argument("--merge-gap", type=float, default=0.10)
    ap.add_argument("--base-pct", type=float, default=0.90)
    ap.add_argument("--lockout", default="low")
    ap.add_argument("--start-rule", default="off")
    ap.add_argument("--start-max", type=float, default=0.30)
    ap.add_argument("--top", type=int, default=0, help="only the N biggest A-only winners (0 = all)")
    args = ap.parse_args()

    a = pd.read_csv(Path(args.run_a) / f"tf_{args.tf}" / "trades.csv")
    b = pd.read_csv(Path(args.run_b) / f"tf_{args.tf}" / "trades.csv")
    expiry = pd.read_csv(Path(args.run_a) / f"tf_{args.tf}" / "days.csv").set_index("day")["expiry"]
    only = a[~key(a).isin(set(key(b)))].sort_values("net_rs", ascending=False)
    if args.top:
        only = only.head(args.top)

    rows, chains = [], {}
    for _, t in only.iterrows():
        exp = expiry[t["day"]]
        if exp not in chains:
            chains = {exp: load_expiry(Path("data"), UNDERLYING, exp)}   # keep one expiry in memory
        ch = chains[exp]
        c = ch[(ch["typ"] == t["typ"]) & (ch["strike"] == t["strike"])]
        ts = pd.to_datetime(c["ts"])
        c = c[(ts.dt.time >= SESSION_START) & (ts.dt.time < SESSION_END) &
              (ts.dt.date <= pd.Timestamp(t["day"]).date())].drop_duplicates("ts").sort_values("ts")
        bars = resample(c[COLS], args.tf).reset_index(drop=True)
        track, _, _ = basin_track(bars, args.tf, base_pct=args.base_pct,
                                  merge_gap=args.merge_gap, lockout=args.lockout,
                                  start_rule=args.start_rule, start_max=args.start_max)
        at = local(t["entry_at"])
        tt = local(track["ts"])
        hit = track[tt == at]
        if hit.empty:
            rows.append((t["day"], t["typ"], t["strike"], at.strftime("%H:%M"), t["entry"], t["net_rs"],
                         None, None, None, "candle not found", ""))
            continue
        r = hit.iloc[0]
        day_log = track[(tt.dt.date == at.date()) & (tt <= at) & (track["event"] != "")]
        last = " / ".join(f"{pd.Timestamp(x.ts):%H:%M} {x.event}" for x in day_log.tail(3).itertuples())
        rows.append((t["day"], t["typ"], t["strike"], at.strftime("%H:%M"), t["entry"], round(t["net_rs"]),
                     r["zone_low"], r["zone_high"], r["target"], reason(r["event"], t["entry"], r["target"]), last))

    out = pd.DataFrame(rows, columns=["day", "typ", "strike", "time", "entry", "net_rs", "v6_low", "v6_high",
                                      "v6_entry_line", "why_v6_skipped", "v6_events_that_day (last 3)"])
    path = Path(args.run_b) / f"tf_{args.tf}" / "why_blocked.csv"
    out.to_csv(path, index=False)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 90)
    print(out.drop(columns=["v6_events_that_day (last 3)"]).to_string(index=False))
    print("\nby reason:\n", out.groupby("why_v6_skipped")["net_rs"].agg(["size", "sum"]).to_string())
    print(f"\nsaved with the event log: {path}")


if __name__ == "__main__":
    main()