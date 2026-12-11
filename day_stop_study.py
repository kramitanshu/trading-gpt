# day_stop_study.py - read-only (proposal 34, user 7 Dec): once any trade of the day reaches +100% profit,
# take no more trades that day. Changes nothing; works on finished runs.
#   python day_stop_study.py results_v6_slD_cap50 val26_slD_cap50
# A trade "hits +100%" at the first event that books at +100% or moves the stop to +50% (both happen at +100%).
# Every trade ENTERED after that moment on the same day is dropped. Trades already open are kept.
import sys
from pathlib import Path

import pandas as pd

HIT = r"\+100%|stop -> \+50%"


def study(run, tf=5):
    f = Path(run) / f"tf_{tf}"
    tr = pd.read_csv(f / "trades.csv")
    ev = pd.read_csv(f / "events.csv")
    hits = ev[ev["action"].astype(str).str.contains(HIT, regex=True)]
    first_hit = (hits.assign(time=pd.to_datetime(hits["time"]))
                 .groupby("day")["time"].min())                      # earliest +100% moment per day
    tr["entry_t"] = pd.to_datetime(tr["entry_at"])
    hit_t = tr["day"].map(first_hit)
    dropped = hit_t.notna() & (tr["entry_t"] > hit_t)
    kept = tr[~dropped]

    def row(name, x):
        eq = x["net_rs"].cumsum()
        dd = (eq.cummax().clip(lower=0) - eq).max() if len(x) else 0
        months = x.assign(m=x["day"].str[:7]).groupby("m")["net_rs"].sum()
        return {"version": name, "trades": len(x), "NET Rs": round(x["net_rs"].sum()),
                "max DD Rs": round(dd), "win %": round(100 * (x["net_rs"] > 0).mean(), 1),
                "green months": f"{(months > 0).sum()}/{len(months)}"}

    out = pd.DataFrame([row("as run", tr), row("stop after +100%", kept)])
    gone = tr[dropped]
    print(f"\n================ {run}")
    print(out.to_string(index=False))
    print(f"days with a +100% trade: {len(first_hit)} | trades dropped: {len(gone)} "
          f"| their NET Rs {gone['net_rs'].sum():,.0f} (wins {int((gone['net_rs'] > 0).sum())}, "
          f"losses {int((gone['net_rs'] <= 0).sum())})")
    if len(gone):
        print(gone[["day", "typ", "strike", "entry", "exit_reason", "net_rs"]].to_string(index=False))


if __name__ == "__main__":
    for r in sys.argv[1:]:
        study(r)