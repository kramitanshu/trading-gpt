# trade_rank_study.py - read-only: does the 4th, 5th... trade of a day lose? (user, 7 Dec: max ~3 trades a day)
#   python trade_rank_study.py results_v6_slD_cap50 val26_slD_cap50 final_slD_cap50
# Numbers each day's trades by entry time (1st, 2nd, 3rd, 4th+) and shows NET for each, plus what a cap of
# 1 / 2 / 3 trades a day would have given (exact: only later entries are removed). Changes nothing.
import sys
from pathlib import Path

import pandas as pd

pd.set_option("display.width", 200)
for run in sys.argv[1:]:
    tr = pd.read_csv(Path(run) / "tf_5" / "trades.csv")
    tr["t"] = pd.to_datetime(tr["entry_at"])
    tr = tr.sort_values("t")
    tr["n"] = tr.groupby("day").cumcount() + 1
    tr["nth"] = tr["n"].map(lambda n: f"{n}" if n <= 3 else "4+")
    g = tr.groupby("nth").agg(trades=("net_rs", "size"), win=("net_rs", lambda v: round(100 * (v > 0).mean())),
                              net=("net_rs", lambda v: round(v.sum())))
    print(f"\n================ {run}  ({len(tr)} trades, NET Rs {tr['net_rs'].sum():,.0f})")
    print("-- by trade number within the day")
    print(g.to_string())
    print("-- if the day were capped at N trades")
    for cap in (1, 2, 3):
        k = tr[tr["n"] <= cap]
        print(f"   max {cap}/day: {len(k)} trades, NET Rs {k['net_rs'].sum():,.0f}")