# zone_width_study.py - read-only: how wide was the zone behind each trade, for winners and losers?
#   python zone_width_study.py results_v6_slD_cap50 val26_slD_cap50 final_slD_cap50
# Zone = the box the trade broke out of (signals.csv, decision "taken": base_low / base_high).
# width % = zone high / zone low - 1. Also: how far the entry was above the zone high (entry above zone %).
# Changes nothing; saves zone_width.csv in each run folder.
import argparse
from pathlib import Path

import pandas as pd

BANDS = ["under 20", "20-50", "50-100", "100-150", "150+"]
W_B = [0, 5, 10, 20, 35, 50, 9999]
W_L = ["<5%", "5-10%", "10-20%", "20-35%", "35-50%", "50%+"]


def load(run, tf):
    f = Path(run) / f"tf_{tf}"
    tr = pd.read_csv(f / "trades.csv")
    sg = pd.read_csv(f / "signals.csv")
    lo = "base_low" if "base_low" in sg.columns else "zone_low"
    hi = "base_high" if "base_high" in sg.columns else "zone_high"
    sg = sg[sg["decision"] == "taken"].rename(columns={lo: "z_low", hi: "z_high", "reclaim_at": "entry_at"})
    keys = ["day", "typ", "entry_at"] + (["strike"] if "strike" in sg.columns and "strike" in tr.columns else [])
    if "strike" in keys:
        sg["strike"], tr["strike"] = sg["strike"].astype(float), tr["strike"].astype(float)
    sg = sg.drop_duplicates(keys)[keys + ["z_low", "z_high"]]
    x = tr.merge(sg, on=keys, how="left")
    x["run"] = run
    x["result"] = x["net_rs"].map(lambda v: "winner" if v > 0 else "loser")
    x["width_pct"] = (100 * (x["z_high"] / x["z_low"] - 1)).round(1)
    x["width_pts"] = (x["z_high"] - x["z_low"]).round(2)
    x["above_zone_pct"] = (100 * (x["entry"] / x["z_high"] - 1)).round(1)
    x["band"] = pd.cut(x["entry"], [0, 20, 50, 100, 150, float("inf")], labels=BANDS, right=False).astype(str)
    x["width"] = pd.cut(x["width_pct"], W_B, labels=W_L, right=False)
    x.to_csv(f / "zone_width.csv", index=False)
    missing = int(x["z_low"].isna().sum())
    return x, missing


def table(x, by):
    g = x.groupby(by, observed=True).agg(trades=("net_rs", "size"),
                                         win=("net_rs", lambda v: round(100 * (v > 0).mean())),
                                         net=("net_rs", lambda v: round(v.sum())))
    return g


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--tf", type=int, default=5)
    a = ap.parse_args()
    pd.set_option("display.width", 200)
    for run in a.runs:
        x, missing = load(run, a.tf)
        print(f"\n################ {run}  ({len(x)} trades"
              + (f", {missing} without a matching zone" if missing else "") + ")")
        print("\n-- typical zone, winners vs losers (medians)")
        print(x.groupby("result")[["width_pct", "width_pts", "above_zone_pct", "entry"]].median()
              .round(1).to_string())
        print("\n-- by zone width")
        print(table(x, ["width"]).to_string())
        print("\n-- zone width x premium band (trades / win % / NET)")
        t = table(x, ["band", "width"]).reset_index()
        t["cell"] = t["trades"].astype(str) + " / " + t["win"].astype(str) + "% / " + (t["net"] / 1000).round(1).astype(str) + "k"
        print(t.pivot(index="band", columns="width", values="cell").reindex(BANDS).fillna("-").to_string())
        print(f"saved {Path(run) / f'tf_{a.tf}' / 'zone_width.csv'}")