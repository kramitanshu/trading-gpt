# summarize_runs.py - one table for many runs (read-only)
# python summarize_runs.py results_v6_bmap_min5 results_v6_cap50 results_v6_capB ...
import sys
from pathlib import Path

import pandas as pd

BANDS = ["under 20", "20-50", "50-100", "100-150", "150+"]
rows, bands = [], []
for run in sys.argv[1:]:
    f = Path(run) / "tf_5"
    if not (f / "trades.csv").exists():
        print(f"{run}: no trades.csv (still running or wrong name?)")
        continue
    t, d = pd.read_csv(f / "trades.csv"), pd.read_csv(f / "days.csv")
    bal = d["balance"].astype(float)
    month = t.groupby(t["day"].astype(str).str[:7])["net_rs"].sum()
    rows.append({"run": run, "trades": len(t), "net": round(t["net_rs"].sum()),
                 "max_dd": round((bal.cummax() - bal).max()),
                 "nov-jun": round(t.loc[t["day"] < "2025-07-01", "net_rs"].sum()),
                 "jul-dec": round(t.loc[t["day"] >= "2025-07-01", "net_rs"].sum()),
                 "green_months": f"{(month > 0).sum()}/{len(month)}",
                 "win%": round(100 * (t["net_rs"] > 0).mean())})
    b = pd.cut(t["entry"], [0, 20, 50, 100, 150, float("inf")], labels=BANDS, right=False)
    bands.append(t.groupby(b, observed=False)["net_rs"].sum().round().rename(run))

pd.set_option("display.width", 220)
print(pd.DataFrame(rows).to_string(index=False))
if bands:
    print("\nNET by entry premium")
    print(pd.concat(bands, axis=1).T.to_string())