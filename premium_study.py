# premium_study.py - run with:  python premium_study.py --out tune_combo --tf 5
import argparse
from datetime import time
from pathlib import Path

import pandas as pd

from tgpt.options.download import load_expiry
from tgpt.strategy.premium_zones import contract_day

UNDERLYING = "NSE:NIFTY50-INDEX"
BANDS = [0, 20, 30, 40, 50, 75, 100, 150, 200]
LABELS = ["0-20", "20-30", "30-40", "40-50", "50-75", "75-100", "100-150", "150-200"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", type=int, default=5)
    ap.add_argument("--out", default="results")
    args = ap.parse_args()
    folder = Path(args.out) / f"tf_{args.tf}"

    days = pd.read_csv(folder / "days.csv")
    days = days[days["ce"].notna()].copy()
    # days to expiry in TRADING days: expiry day = 0, the day before = 1, ...
    if "dte" not in days.columns:
        days["dte"] = days.groupby("expiry")["day"].rank(ascending=False, method="first").astype(int) - 1

    rows, chain, chain_exp = [], None, None
    for r in days.itertuples():
        if r.expiry != chain_exp:
            chain, chain_exp = load_expiry(Path("data"), UNDERLYING, r.expiry), r.expiry
        d = pd.Timestamp(r.day).date()
        for typ, strike in (("CE", r.ce), ("PE", r.pe)):
            c = contract_day(chain, typ, float(strike), d)
            if c.empty:
                continue
            before = c[pd.to_datetime(c["ts"]).dt.time < time(9, 45)]
            if before.empty:
                continue
            p = float(before["close"].iloc[-1])                     # premium at 09:45
            rows.append({"day": r.day, "expiry": r.expiry, "dte": r.dte, "typ": typ, "strike": strike,
                         "p945": p, "high": float(c["high"].max()), "low": float(c["low"].min()),
                         "close": float(c["close"].iloc[-1])})

    m = pd.DataFrame(rows)
    m["max_up%"] = 100 * (m["high"] / m["p945"] - 1)
    m["max_down%"] = 100 * (1 - m["low"] / m["p945"])
    m["close_vs_945%"] = 100 * (m["close"] / m["p945"] - 1)
    m.to_csv(folder / "premium_study.csv", index=False)

    g = m.groupby(["dte", "typ"])
    print("=== 09:45 VIX-strike premiums by days to expiry (0 = expiry day) ===")
    print(pd.DataFrame({
        "days": g.size(),
        "median_at_945": g["p945"].median().round(1),
        "% at or under 75": g["p945"].apply(lambda x: 100 * (x <= 75).mean()).round(0),
        "median close vs 945 %": g["close_vs_945%"].median().round(0),
        "median best rise %": g["max_up%"].median().round(0),
        "median worst fall %": g["max_down%"].median().round(0),
    }).to_string())

    sg = pd.read_csv(folder / "signals.csv").merge(days[["day", "dte"]], on="day")
    sg["band"] = pd.cut(sg["entry"], BANDS, labels=LABELS)
    print("\n=== Where FBD signals form: % of each day-to-expiry's signals per premium band ===")
    print(pd.crosstab(sg["dte"], sg["band"], normalize="index").mul(100).round(0).to_string())

    tr = pd.read_csv(folder / "trades.csv").merge(days[["day", "dte"]], on="day")
    col = "net_rs" if "net_rs" in tr.columns else "pnl_rs"
    tr["band"] = pd.cut(tr["entry"], BANDS, labels=LABELS)
    print(f"\n=== Trades: number per band and day to expiry ===")
    print(tr.pivot_table(index="band", columns="dte", values=col, aggfunc="count", observed=False)
          .fillna(0).astype(int).to_string())
    print(f"\n=== Trades: average {col} (Rs) per band and day to expiry ===")
    print(tr.pivot_table(index="band", columns="dte", values=col, aggfunc="mean", observed=False)
          .round(0).to_string())
    print(f"\n=== Trades: TOTAL {col} (Rs) per band and day to expiry ===")
    t = tr.pivot_table(index="band", columns="dte", values=col, aggfunc="sum", observed=False).fillna(0)
    t["ALL"] = t.sum(axis=1)
    t.loc["ALL"] = t.sum()
    print(t.round(0).astype(int).to_string())


if __name__ == "__main__":
    main()