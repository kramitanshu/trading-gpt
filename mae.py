# mae.py - run with:  python mae.py --tf 5
import argparse
from datetime import time
from pathlib import Path

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.options.download import load_expiry
from tgpt.strategy.premium_zones import contract_day

UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", type=int, required=True)
    ap.add_argument("--out", default="results")
    ap.add_argument("--target", type=float, default=0.5, help="0.5 = +50%")
    args = ap.parse_args()

    folder = Path(args.out) / f"tf_{args.tf}"
    tr = pd.read_csv(folder / "trades.csv")
    days = pd.read_csv(folder / "days.csv")
    expiry_of = dict(zip(days["day"], days["expiry"]))

    rows, chain, chain_exp = [], None, None
    for t in tr.sort_values("day").itertuples():
        exp = expiry_of[t.day]
        if exp != chain_exp:
            chain, chain_exp = load_expiry(Path("data"), UNDERLYING, exp), exp
        c = contract_day(chain, t.typ, float(t.strike), pd.Timestamp(t.day).date())
        bars = resample(c[COLS], args.tf)
        ts = pd.to_datetime(bars["ts"])
        after = bars[(ts > pd.Timestamp(t.entry_at)) & (ts.dt.time < time(15, 15))]

        target = t.entry * (1 + args.target)
        hit = after[after["high"] >= target]
        if hit.empty:
            upto = after                                            # never reached: whole rest of day
        else:
            first = pd.to_datetime(hit["ts"]).iloc[0]
            upto = after[pd.to_datetime(after["ts"]) <= first]      # only until the target was reached
        low = upto["low"].min() if not upto.empty else t.entry
        rows.append({"day": t.day, "typ": t.typ, "strike": t.strike, "entry_at": t.entry_at,
                     "entry": t.entry, "stop_pct": t.stop_pct, "exit_reason": t.exit_reason,
                     "reached_target": not hit.empty,
                     "dip_pct": round(max(0.0, 100 * (t.entry - low) / t.entry), 1)})

    m = pd.DataFrame(rows)
    m.to_csv(folder / "mae.csv", index=False)
    won = m[m["reached_target"]]
    print(f"{len(m)} trades | {len(won)} ({100 * len(won) / len(m):.1f}%) reached +{args.target:.0%} "
          f"later the same day")
    print("\nHow far those winners dipped BELOW entry before going up (% of entry):")
    print(won["dip_pct"].describe(percentiles=[0.5, 0.75, 0.9, 0.95]).round(1).to_string())
    print("\nOur stops were (% below entry):")
    print(m["stop_pct"].describe(percentiles=[0.5, 0.75, 0.9]).round(1).to_string())

    stopped = m[m["exit_reason"] == "stop"]
    saved = stopped[stopped["reached_target"]]
    print(f"\nStopped out, but price reached +{args.target:.0%} later that day: {len(saved)} of {len(stopped)}")
    print("\nIf the stop had been X% below entry, the share of eventual winners that would have survived:")
    for w in [5, 10, 15, 20, 25, 30]:
        print(f"  {w:2d}% stop -> {100 * (won['dip_pct'] <= w).mean():5.1f}% survive")


if __name__ == "__main__":
    main()