# sensex_price_study.py - read-only (proposal 38): what do our Nifty rupee levels look like in Sensex rupees?
#   python sensex_price_study.py
# For every day both indices have option data: our 09:45 CE / PE strikes (same day_setup rule, Nifty step 50,
# Sensex step 100) and their premium at 09:45. Then, by days to expiry:
#   - typical (median) premium on each index and the Sensex / Nifty ratio
#   - each Nifty rupee level (5, 20, 50, 100, 150) mapped to the Sensex rupee level at the same percentile
# Use the output to choose the Sensex rupee numbers (min premium, stop-map, base-map, cap-map bands).
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from tgpt.fyers.store import CandleStore
from tgpt.options.download import list_expiries
from tgpt.strategy.day_setup import SETUP_TIME, day_setup

LEVELS = [5, 20, 50, 100, 150]


def premiums(und, step, spot, vix, root):
    """Fast: reads only the 2 contract files we need per day (CE and PE at our 09:45 strikes)."""
    from tgpt.options.symbols import parse

    rows = []
    days = sorted(pd.to_datetime(spot["ts"]).dt.date.unique())
    folder = root / "options" / und.replace(":", "_")
    for exp in list_expiries(root, und):
        exp_d = pd.Timestamp(exp).date()
        files = {}
        for f in (folder / exp).glob("*.parquet"):
            o = parse(f.stem.replace("_", ":", 1))           # file name = symbol with ':' -> '_'
            if o:
                files[(o.typ, o.strike)] = f
        if not files:
            continue
        window = [d for d in days if d <= exp_d][-5:]
        cache = {}
        for d in window:
            try:
                st = day_setup(spot, vix, d, step=step)
            except ValueError:
                continue
            dte = sum(1 for x in days if d < x <= exp_d)
            for typ, k in (("CE", st.ce_strike), ("PE", st.pe_strike)):
                f = files.get((typ, float(k)))
                if f is None:
                    continue
                if f not in cache:
                    df = pd.read_parquet(f)
                    cache[f] = df if len(df) and "ts" in df.columns else None
                c = cache[f]
                if c is None:
                    continue
                t = pd.to_datetime(c["ts"])
                c = c[(t.dt.date == d) & (t.dt.time < SETUP_TIME)]
                if not c.empty:
                    rows.append({"index": und, "day": d, "dte": dte, "typ": typ, "strike": k, "spot": st.spot,
                                 "premium": float(c.sort_values("ts")["close"].iloc[-1])})
    return pd.DataFrame(rows)


def fast_1min(df):
    """Keep only 09:15-09:45 rows: day_setup reads the value just before 09:45, so this is enough and fast."""
    t = pd.to_datetime(df["ts"])
    return df[(t.dt.time < SETUP_TIME)].reset_index(drop=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--nifty", default="NSE:NIFTY50-INDEX")
    ap.add_argument("--sensex", default="BSE:SENSEX-INDEX")
    a = ap.parse_args()
    pd.set_option("display.width", 200)
    root = Path("data")
    store = CandleStore(root)
    vix = fast_1min(store.load_clean("NSE:INDIAVIX-INDEX", "1"))
    print("reading Nifty ...", flush=True)
    n = premiums(a.nifty, 50, fast_1min(store.load_clean(a.nifty, "1")), vix, root)
    print(f"  {len(n)} rows; reading Sensex ...", flush=True)
    s = premiums(a.sensex, 100, fast_1min(store.load_clean(a.sensex, "1")), vix, root)
    if n.empty or s.empty:
        raise SystemExit(f"Missing data: Nifty rows {len(n)}, Sensex rows {len(s)}. Download Sensex options first.")
    common = set(n["day"]) & set(s["day"])
    n, s = n[n["day"].isin(common)], s[s["day"].isin(common)]
    print(f"days with both: {len(common)}  ({min(common)} .. {max(common)})")
    print(f"typical spot: Nifty {n['spot'].median():,.0f}, Sensex {s['spot'].median():,.0f}, "
          f"ratio {s['spot'].median() / n['spot'].median():.2f}")

    n["dte_b"], s["dte_b"] = n["dte"].clip(upper=4), s["dte"].clip(upper=4)
    tab = pd.DataFrame({"Nifty median Rs": n.groupby("dte_b")["premium"].median(),
                        "Sensex median Rs": s.groupby("dte_b")["premium"].median(),
                        "Nifty days": n.groupby("dte_b")["day"].nunique(),
                        "Sensex days": s.groupby("dte_b")["day"].nunique()})
    tab["Sensex / Nifty"] = (tab["Sensex median Rs"] / tab["Nifty median Rs"]).round(2)
    tab.index = [f"dte {i}" if i < 4 else "dte 4+" for i in tab.index]
    print("\n-- our 09:45 strikes: premium at 09:45 by days to expiry (CE and PE together)")
    print(tab.round(1).to_string())

    print("\n-- Nifty rupee level -> Sensex rupee level at the same percentile (all days)")
    out = []
    for lv in LEVELS:
        q = (n["premium"] < lv).mean()
        out.append({"Nifty Rs": lv, "share of Nifty premiums below": f"{100 * q:.0f}%",
                    "Sensex Rs at same share": round(float(np.quantile(s["premium"], q)), 1) if 0 < q < 1 else None})
    print(pd.DataFrame(out).to_string(index=False))
    n.to_csv("price_study_nifty.csv", index=False)
    s.to_csv("price_study_sensex.csv", index=False)
    print("\nsaved price_study_nifty.csv and price_study_sensex.csv")