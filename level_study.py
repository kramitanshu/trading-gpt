# level_study.py - read-only (proposal 30): would previous-day levels have helped as a DIRECTION filter?
# python level_study.py results_v6_slD_cap50 val26_slD_cap50 --days 5
# For every trade: NIFTY spot at entry vs yesterday's high/low (PDH/PDL), whether the day opened with a gap
# beyond them, and the nearest past-day high/low above and below spot (last --days days, so gap days still
# have levels). Then NET / wins per group, CE and PE separately. Changes nothing.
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


def daily_levels(spot):
    """Session high / low / open per day."""
    s = spot.copy()
    s["t"] = local(s["ts"])
    s = s[(s["t"].dt.time >= SESSION_START) & (s["t"].dt.time < SESSION_END)].sort_values("t")
    s["date"] = s["t"].dt.date
    d = s.groupby("date").agg(open=("open", "first"), high=("high", "max"), low=("low", "min"))
    return s, d


def tag(trade_typ, px, day, days_df, n_days):
    """Where spot is vs past-day levels, and the nearest levels above / below."""
    past = days_df[days_df.index < day].tail(n_days)
    if past.empty:
        return None
    pdh, pdl = past["high"].iloc[-1], past["low"].iloc[-1]
    op = days_df.loc[day, "open"] if day in days_df.index else float("nan")
    state = "above PDH" if px > pdh else "below PDL" if px < pdl else "between"
    gap = "gap up" if op > pdh else "gap down" if op < pdl else "no gap"
    levels = list(past["high"]) + list(past["low"])
    above = [v for v in levels if v > px]
    below = [v for v in levels if v < px]
    up = min(above) - px if above else None
    dn = px - max(below) if below else None
    bull, bear = state == "above PDH", state == "below PDL"
    side = ("with" if (trade_typ == "CE" and bull) or (trade_typ == "PE" and bear)
            else "against" if (trade_typ == "CE" and bear) or (trade_typ == "PE" and bull) else "between")
    room = up if trade_typ == "CE" else dn            # points to the nearest level in the trade's direction
    return {"state": state, "gap": gap, "side": side, "pdh": pdh, "pdl": pdl, "spot": px,
            "room_pts": None if room is None else round(room, 1)}


def room_band(v):
    if v is None or pd.isna(v):
        return "no level"
    return "<25" if v < 25 else "25-50" if v < 50 else "50-100" if v < 100 else "100+"


def table(df, by):
    g = df.groupby(by, observed=True).agg(trades=("net_rs", "size"),
                                          wins=("net_rs", lambda x: int((x > 0).sum())),
                                          net=("net_rs", "sum"))
    g["win%"] = (100 * g["wins"] / g["trades"]).round(0)
    g["net"] = g["net"].round(0)
    return g


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--tf", type=int, default=5)
    ap.add_argument("--days", type=int, default=5, help="past days whose highs/lows count as levels")
    a = ap.parse_args()

    spot_1m, days_df = daily_levels(CandleStore("data").load_clean(UNDERLYING, "1"))
    pd.set_option("display.width", 200)
    for run in a.runs:
        t = pd.read_csv(Path(run) / f"tf_{a.tf}" / "trades.csv")
        rows = []
        for _, r in t.iterrows():
            fill = local(r["entry_at"]) + pd.Timedelta(minutes=a.tf)       # signal candle close
            day = fill.date()
            s = spot_1m[(spot_1m["date"] == day) & (spot_1m["t"] < fill)]
            info = tag(r["typ"], float(s["close"].iloc[-1]), day, days_df, a.days) if not s.empty else None
            rows.append(info or {"state": "no spot", "gap": "?", "side": "?", "room_pts": None})
        x = pd.concat([t.reset_index(drop=True), pd.DataFrame(rows)], axis=1)
        x["room"] = x["room_pts"].map(room_band)
        out = Path(run) / f"tf_{a.tf}" / "level_study.csv"
        x.to_csv(out, index=False)

        print(f"\n================ {run}  ({len(x)} trades, NET Rs {x['net_rs'].sum():,.0f})")
        print("\n-- trade side vs spot direction (with = CE above PDH / PE below PDL)")
        print(table(x, ["side"]).to_string())
        print("\n-- spot state x CE/PE")
        print(table(x, ["state", "typ"]).to_string())
        print("\n-- gap days x side")
        print(table(x, ["gap", "side"]).to_string())
        print(f"\n-- points to the nearest past-{a.days}-day level in the trade's direction")
        print(table(x, ["room"]).to_string())
        print(f"\nsaved {out}")