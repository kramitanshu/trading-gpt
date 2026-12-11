# report.py - run with:  python report.py --tf 5
import argparse
from pathlib import Path

import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", type=int, required=True)
    ap.add_argument("--out", default="results")
    args = ap.parse_args()

    tr = pd.read_csv(Path(args.out) / f"tf_{args.tf}" / "trades.csv", parse_dates=["entry_at", "exit_at"])
    tr = tr.sort_values("exit_at").reset_index(drop=True)
    col = "net_rs" if "net_rs" in tr.columns else "pnl_rs"      # judge by NET when costs exist

    equity = tr[col].cumsum()
    drawdown = equity - equity.cummax()
    streak = longest = 0
    for p in tr[col]:
        streak = streak + 1 if p <= 0 else 0
        longest = max(longest, streak)
    cap = tr["capital_rs"].max()

    print(f"TF {args.tf} ({col}): {len(tr)} trades | total Rs {equity.iloc[-1]:,.0f} | max capital Rs {cap:,.0f}")
    if col == "net_rs":
        print(f"gross Rs {tr['pnl_rs'].sum():,.0f} | costs Rs {tr['costs_rs'].sum():,.0f}")
    print(f"max drawdown Rs {drawdown.min():,.0f} ({100 * drawdown.min() / cap:.0f}% of max capital) "
          f"| longest losing streak {longest} trades")

    tr["month"] = tr["entry_at"].dt.strftime("%Y-%m")
    tr["premium"] = pd.cut(tr["entry"], [0, 75, 200], labels=["<=75", ">75"])
    tr["hour"] = tr["entry_at"].dt.hour
    tr["mins"] = (tr["exit_at"] - tr["entry_at"]).dt.total_seconds() / 60

    def table(by):
        g = tr.groupby(by, observed=True)[col]
        return pd.DataFrame({
            "trades": g.size(),
            "win%": g.apply(lambda x: 100 * (x > 0).mean()).round(1),
            "total_rs": g.sum().round(0),
            "avg_rs": g.mean().round(0),
        })

    months = table("month")
    print(f"\nprofitable months: {(months['total_rs'] > 0).sum()} of {len(months)}")
    stops = tr[tr["exit_reason"] == "stop"]
    print(f"stops hit on the very next candle: {100 * (stops['mins'] <= args.tf).mean():.1f}% "
          f"| within 3 candles: {100 * (stops['mins'] <= 3 * args.tf).mean():.1f}%")
    for by in ["month", "typ", "premium", "hour", "exit_reason"]:
        print(f"\n--- by {by} ---")
        print(table(by).to_string())


if __name__ == "__main__":
    main()