
# band_compare.py - read-only: why did the Rs 100-150 entries win in 2025 and lose in Jan-Jun 2026?
#   python band_compare.py results_v6_slD_cap50 val26_slD_cap50
#   (optional) --lo 100 --hi 150 to pick another entry band
# For every trade in the band it adds: VIX at the day start, days to expiry, CE/PE, entry time, how far the
# strike was from spot, NIFTY move so far that day and over the last 5 days, zone height, stop %, minutes held.
# Then the same groups for both runs side by side: trades, win %, NET. Changes nothing.
import argparse
from pathlib import Path

import pandas as pd

from tgpt.fyers.store import CandleStore
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

UNDERLYING = "NSE:NIFTY50-INDEX"


def local(x):
    x = pd.to_datetime(x)
    if isinstance(x, pd.Series):
        return x.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None) if x.dt.tz is not None else x
    return x.tz_convert("Asia/Kolkata").tz_localize(None) if x.tzinfo is not None else x


def spot_table():
    s = CandleStore("data").load_clean(UNDERLYING, "1").copy()
    s["t"] = local(s["ts"])
    s = s[(s["t"].dt.time >= SESSION_START) & (s["t"].dt.time < SESSION_END)].sort_values("t")
    s["date"] = s["t"].dt.date
    daily = s.groupby("date").agg(open=("open", "first"), close=("close", "last"))
    return s, daily


def features(run, lo, hi, tf, s, daily):
    f = Path(run) / f"tf_{tf}"
    tr = pd.read_csv(f / "trades.csv")
    days = pd.read_csv(f / "days.csv")
    tr = tr[(tr["entry"] >= lo) & (tr["entry"] < hi)].copy()
    tr["period"] = run
    d = days.drop_duplicates("day").set_index("day")
    tr["vix"] = tr["day"].map(d["vix"]) if "vix" in d else float("nan")
    tr["dte"] = tr["day"].map(d["dte"]) if "dte" in d else float("nan")
    fill = local(tr["entry_at"]) + pd.Timedelta(minutes=tf)
    tr["hour"] = fill.dt.strftime("%H:00")
    held = (local(tr["exit_at"]) - fill).dt.total_seconds() / 60
    tr["held_min"] = held.round(0)
    rows = []
    for (_, r), when in zip(tr.iterrows(), fill):
        day = when.date()
        sd = s[(s["date"] == day) & (s["t"] < when)]
        px = float(sd["close"].iloc[-1]) if not sd.empty else float("nan")
        op = float(sd["open"].iloc[0]) if not sd.empty else float("nan")
        past = daily[daily.index < day]
        c5 = float(past["close"].iloc[-5]) if len(past) >= 5 else float("nan")
        sign = 1 if r["typ"] == "CE" else -1
        rows.append({
            "spot": px,
            "otm_pts": sign * (float(r["strike"]) - px),                 # + = out of the money
            "day_move_pct": 100 * (px / op - 1),
            "with_day": "with day move" if sign * (px - op) > 0 else "against day move",
            "move5_pct": 100 * (px / c5 - 1),
            "with_5d": "with 5-day trend" if sign * (px - c5) > 0 else "against 5-day trend",
        })
    tr = pd.concat([tr.reset_index(drop=True), pd.DataFrame(rows)], axis=1)
    if {"base_high", "base_low"} <= set(tr.columns):
        tr["zone_pct"] = 100 * (tr["base_high"] / tr["base_low"] - 1)
    tr["stop_pct"] = 100 * (tr["entry"] - tr["stop"]) / tr["entry"]
    return tr


def bucket(x, edges, labels):
    return pd.cut(x, edges, labels=labels, right=False)


def side_by_side(df, col, title):
    g = df.groupby(["period", col], observed=True).agg(
        trades=("net_rs", "size"), win=("net_rs", lambda v: round(100 * (v > 0).mean())),
        net=("net_rs", lambda v: round(v.sum())))
    t = g.unstack("period")
    periods = list(dict.fromkeys(df["period"]))
    t = t[[(m, p) for p in periods for m in ("trades", "win", "net") if (m, p) in t.columns]]
    t.columns = [f"{p[:14]} {m}" for m, p in t.columns]
    print(f"\n-- {title}")
    print(t.fillna("").to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--lo", type=float, default=100)
    ap.add_argument("--hi", type=float, default=150)
    ap.add_argument("--tf", type=int, default=5)
    a = ap.parse_args()
    pd.set_option("display.width", 220)
    s, daily = spot_table()
    df = pd.concat([features(r, a.lo, a.hi, a.tf, s, daily) for r in a.runs], ignore_index=True)

    print(f"Entries Rs {a.lo:.0f}-{a.hi:.0f}")
    print(df.groupby("period").agg(trades=("net_rs", "size"),
                                   win_pct=("net_rs", lambda v: round(100 * (v > 0).mean())),
                                   net=("net_rs", lambda v: round(v.sum()))).to_string())
    print("\n-- medians (typical trade)")
    cols = [c for c in ["vix", "dte", "otm_pts", "day_move_pct", "move5_pct", "zone_pct", "stop_pct", "held_min"]
            if c in df]
    print(df.groupby("period")[cols].median().round(2).T.to_string())

    df["vix_b"] = bucket(df["vix"], [0, 13, 16, 20, 99], ["<13", "13-16", "16-20", "20+"])
    df["dte_b"] = df["dte"].clip(upper=4).astype("Int64").astype(str).replace("4", "4+")
    df["otm_b"] = bucket(df["otm_pts"], [-9999, -100, 0, 100, 200, 9999],
                         ["ITM >100", "ITM 0-100", "OTM 0-100", "OTM 100-200", "OTM 200+"])
    df["held_b"] = bucket(df["held_min"], [0, 15, 30, 60, 120, 9999], ["<15m", "15-30m", "30-60m", "1-2h", "2h+"])
    side_by_side(df, "typ", "CE / PE")
    side_by_side(df, "vix_b", "VIX at day start")
    side_by_side(df, "dte_b", "days to expiry")
    side_by_side(df, "hour", "entry hour")
    side_by_side(df, "otm_b", "strike vs spot at entry (points)")
    side_by_side(df, "with_day", "trade side vs NIFTY move so far today")
    side_by_side(df, "with_5d", "trade side vs NIFTY 5-day trend")
    if "zone_pct" in df:
        df["zone_b"] = bucket(df["zone_pct"], [0, 10, 20, 35, 999], ["<10%", "10-20%", "20-35%", "35%+"])
        side_by_side(df, "zone_b", "zone height")
    side_by_side(df, "exit_reason", "how the trade ended")
    side_by_side(df, "held_b", "time in trade")
    out = Path("band_compare.csv")
    df.to_csv(out, index=False)
    print(f"\nsaved {out} (one row per trade, all columns)")