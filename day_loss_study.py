import argparse
from pathlib import Path

import pandas as pd


def apply_limit(tr, limit):
    keep = []
    for day, g in tr.groupby("day", sort=False):
        kept = []
        for i, r in g.sort_values("entry_t").iterrows():
            closed = sum(tr.at[j, "net_rs"] for j in kept if tr.at[j, "exit_t"] <= r["entry_t"])
            if closed <= -limit:
                continue                                    # day's closed loss reached the limit: no new trade
            kept.append(i)
        keep += kept
    return tr.loc[sorted(keep)]


def row(name, x):
    x = x.sort_values("entry_t")
    eq = x["net_rs"].cumsum()
    dd = (eq.cummax().clip(lower=0) - eq).max() if len(x) else 0
    months = x.assign(m=x["day"].str[:7]).groupby("m")["net_rs"].sum()
    worst = x.groupby("day")["net_rs"].sum().min() if len(x) else 0
    return {"version": name, "trades": len(x), "NET Rs": round(x["net_rs"].sum()), "max DD Rs": round(dd),
            "worst day Rs": round(worst), "win %": round(100 * (x["net_rs"] > 0).mean(), 1),
            "green months": f"{(months > 0).sum()}/{len(months)}"}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--limits", default="10000")
    ap.add_argument("--tf", type=int, default=5)
    a = ap.parse_args()
    pd.set_option("display.width", 200)
    for run in a.runs:
        tr = pd.read_csv(Path(run) / f"tf_{a.tf}" / "trades.csv")
        tr["entry_t"], tr["exit_t"] = pd.to_datetime(tr["entry_at"]), pd.to_datetime(tr["exit_at"])
        rows = [row("as run", tr)]
        dropped = {}
        for lim in [float(v) for v in a.limits.split(",")]:
            k = apply_limit(tr, lim)
            rows.append(row(f"stop after -{lim:,.0f}", k))
            dropped[lim] = tr.drop(k.index)
        print(f"\n================ {run}")
        print(pd.DataFrame(rows).to_string(index=False))
        for lim, g in dropped.items():
            print(f"limit {lim:,.0f}: {len(g)} trades dropped, their NET Rs {g['net_rs'].sum():,.0f} "
                  f"(wins {int((g['net_rs'] > 0).sum())}, losses {int((g['net_rs'] <= 0).sum())})")