"""Price action on the OPTION PREMIUM chart, traded the way you described.

Setups (on 5-minute premium candles, detected at the candle's close, using only past candles):
  false_breakdown  The premium breaks below its base (lowest low of the previous `lookback`
                   candles, same day) and within `max_reclaim` candles closes back above it.
                   Setup low = lowest low between the break and the reclaim.
  elimination      At the base, a run of >= `min_red` bearish candles is fully "eliminated" by one
                   bullish candle that closes above the opening price of every candle in the run.
                   Setup low = lowest low of the run and the bullish candle.
Trade:
  entry   = open of the next 5-minute candle (+ slippage via charges)
  stop    = setup low - 1 tick
  trail   = after every completed 5-minute candle, stop = max(stop, that candle's low)
            (the lower wick), so the stop only moves up
  exit    = stop touched (checked minute by minute; a gap below the stop fills at the open),
            otherwise at `exit_time`
Strikes: the call nearest yesterday's high and the put nearest yesterday's low (the levels you
watch); optional neighbouring strikes via `strike_offsets`.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from tgpt.candles.bars import resample
from tgpt.options.strangle import OptionCosts

TICK = 0.05


@dataclass(frozen=True)
class PremiumRules:
    lookback: int = 6            # base = lowest low of the last 6 candles (30 min)
    max_reclaim: int = 3         # false breakdown must be reclaimed within 3 candles
    min_red: int = 2             # elimination needs at least 2 bearish candles in a row
    base_tol: float = 0.03       # the bearish run must reach within 3% of the base
    first_entry: str = "09:30"   # no entries before this (opening noise)
    last_entry: str = "14:45"    # no new entries after this
    exit_time: str = "15:15"     # flat by this time (before expiry settlement)
    min_premium: float = 3.0     # ignore contracts cheaper than this at the signal
    max_risk_pct: float = 0.6    # skip if the stop is more than 60% below the entry


def five_min(df_1min: pd.DataFrame) -> pd.DataFrame:
    b = resample(df_1min[["ts", "open", "high", "low", "close", "volume"]], 5)
    return b[b["n_minutes"] > 0].reset_index(drop=True)


def detect(b: pd.DataFrame, rules: PremiumRules = PremiumRules()) -> pd.DataFrame:
    """Signals at 5-min candle closes. Returns rows: bar index, setup name, setup low."""
    out = []
    o, h, l, c = (b[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    day = b["date"].to_numpy()
    n = len(b)
    day_start = np.r_[0, np.flatnonzero(day[1:] != day[:-1]) + 1]
    starts = np.zeros(n, dtype=int)
    for s, e in zip(day_start, list(day_start[1:]) + [n]):
        starts[s:e] = s

    pending = None  # (base, break_index) for false breakdowns
    for i in range(n):
        s = starts[i]
        if i == s:
            pending = None
        if i - s < rules.lookback:
            continue
        base = l[i - rules.lookback:i].min()
        # --- false breakdown
        if pending is not None and i - pending[1] > rules.max_reclaim:
            pending = None
        if pending is None and l[i] < base:
            pending = (base, i)
        if pending is not None and i > pending[1] and c[i] > pending[0]:
            out.append((i, "false_breakdown", l[pending[1]:i + 1].min()))
            pending = None
        elif pending is not None and i == pending[1] and c[i] > pending[0]:
            # broke and reclaimed inside the same candle: a long lower wick through the base
            out.append((i, "false_breakdown", l[i]))
            pending = None
        # --- elimination of bearish candles
        if c[i] > o[i]:
            k = i - 1
            while k >= s and c[k] < o[k]:
                k -= 1
            run = range(k + 1, i)
            if len(run) >= rules.min_red:
                run_low = l[k + 1:i + 1].min()
                ref = l[max(s, k + 1 - rules.lookback):k + 1]
                at_base = len(ref) == 0 or run_low <= ref.min() * (1 + rules.base_tol)
                if at_base and c[i] > o[k + 1:i].max():
                    out.append((i, "elimination", run_low))
    df = pd.DataFrame(out, columns=["bar", "setup", "setup_low"])
    if df.empty:
        return df
    # both setups on the same candle -> one signal named "false_breakdown+elimination"
    return (df.groupby("bar", as_index=False)
              .agg(setup=("setup", lambda x: "+".join(sorted(set(x)))), setup_low=("setup_low", "min")))


def simulate_contract(m1: pd.DataFrame, rules: PremiumRules = PremiumRules(),
                      costs: OptionCosts = OptionCosts(), setups=("false_breakdown", "elimination")) -> pd.DataFrame:
    """All trades on one contract (one position at a time)."""
    if m1.empty:
        return pd.DataFrame()
    m1 = m1.sort_values("ts").reset_index(drop=True)
    m1["ts"] = pd.to_datetime(m1["ts"])
    b = five_min(m1)
    sig = detect(b, rules)
    sig = sig[sig["setup"].apply(lambda x: any(part in setups for part in x.split("+")))]
    if sig.empty:
        return pd.DataFrame()
    tsm = m1["ts"]
    mts = tsm.dt.as_unit("ns").astype("int64").to_numpy()   # epoch ns: safe to compare
    mo, mh, ml, mc = (m1[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    bar_end = (pd.to_datetime(b["ts"]) + pd.Timedelta(minutes=5)).dt.as_unit("ns").astype("int64").to_numpy()
    bar_low = b["low"].to_numpy(float)
    trades = []
    busy_until = None
    for _, s in sig.iterrows():
        i = int(s["bar"])
        if i + 1 >= len(b) or b["date"].iloc[i + 1] != b["date"].iloc[i]:
            continue
        entry_ts = pd.Timestamp(b["ts"].iloc[i + 1])
        if busy_until is not None and entry_ts < busy_until:
            continue
        hhmm = entry_ts.strftime("%H:%M")
        if hhmm < rules.first_entry or hhmm > rules.last_entry:
            continue
        j = int(np.searchsorted(mts, entry_ts.as_unit("ns").value))
        if j >= len(m1) or tsm.iloc[j].date() != entry_ts.date():
            continue
        entry = mo[j]
        stop = float(s["setup_low"]) - TICK
        if entry < rules.min_premium or entry <= stop or (entry - stop) > rules.max_risk_pct * entry:
            continue
        risk = entry - stop
        exit_cut = pd.Timestamp(f"{entry_ts.date()} {rules.exit_time}").tz_localize(entry_ts.tz)
        next_bar = i + 1  # the candle we are in; its low becomes the stop once it completes
        exit_px, exit_ts, reason = None, None, "time"
        for k in range(j, len(m1)):
            t = tsm.iloc[k]
            if t.date() != entry_ts.date():          # data for the day ended: out at the last close
                exit_px, exit_ts = mc[k - 1], tsm.iloc[k - 1]
                break
            if t >= exit_cut:                         # time exit at the open of the exit minute
                exit_px, exit_ts = mo[k], t
                break
            # trail: every 5-min candle that has completed before this minute lifts the stop
            while next_bar < len(b) and bar_end[next_bar] <= mts[k]:
                if b["date"].iloc[next_bar] == entry_ts.date():
                    stop = max(stop, bar_low[next_bar] - TICK)
                next_bar += 1
            if ml[k] <= stop:
                exit_px = mo[k] if mo[k] < stop else stop
                exit_ts, reason = t, "stop" if exit_px < entry else "trailing stop"
                break
        if exit_px is None:
            exit_px, exit_ts = mc[-1], tsm.iloc[-1]
        charges = costs.round_trip_points(entry, exit_px)
        net = exit_px - entry - charges
        trades.append({
            "signal_ts": pd.Timestamp(b["ts"].iloc[i]) + pd.Timedelta(minutes=5), "entry_ts": entry_ts,
            "exit_ts": exit_ts, "setup": s["setup"], "entry": entry, "initial_stop": float(s["setup_low"]) - TICK,
            "exit": float(exit_px), "exit_reason": reason, "risk_pts": risk, "gross_pts": exit_px - entry,
            "charges_pts": charges, "net_pts": net, "r_multiple": net / risk,
            "net_rupees_per_lot": net * costs.lot_size,
        })
        busy_until = exit_ts
    return pd.DataFrame(trades)


def level_strikes(spot_1min: pd.DataFrame, strikes_available: dict[str, list[float]],
                  offsets=(0,)) -> pd.DataFrame:
    """Per day: CE strike nearest yesterday's high, PE strike nearest yesterday's low (+ offsets in steps)."""
    s = spot_1min[["ts", "high", "low"]].copy()
    s["date"] = pd.to_datetime(s["ts"]).dt.date
    daily = s.groupby("date").agg(dh=("high", "max"), dl=("low", "min"))
    prev = daily.shift(1).dropna()
    rows = []
    for d, r in prev.iterrows():
        for typ, lvl in (("CE", r["dh"]), ("PE", r["dl"])):
            avail = sorted(strikes_available.get(typ, []))
            if not avail:
                continue
            step = np.median(np.diff(avail)) if len(avail) > 1 else 50.0
            base = min(avail, key=lambda k: abs(k - lvl))
            for off in offsets:
                k = base + off * step * (1 if typ == "CE" else -1)
                if k in avail:
                    rows.append({"date": d, "typ": typ, "strike": float(k), "level": float(lvl), "offset": off})
    return pd.DataFrame(rows)


def run_expiry(chain: pd.DataFrame, spot_1min: pd.DataFrame, rules: PremiumRules, costs: OptionCosts,
               offsets=(0,), setups=("false_breakdown", "elimination")) -> pd.DataFrame:
    if chain.empty:
        return pd.DataFrame()
    ch = chain.copy()
    ch["ts"] = pd.to_datetime(ch["ts"])
    ch["date"] = ch["ts"].dt.date
    avail = {t: sorted(ch.loc[ch["typ"] == t, "strike"].unique()) for t in ("CE", "PE")}
    picks = level_strikes(spot_1min, avail, offsets)
    days = set(ch["date"].unique())
    picks = picks[picks["date"].isin(days)]
    out = []
    for _, p in picks.iterrows():
        m1 = ch[(ch["date"] == p["date"]) & (ch["typ"] == p["typ"]) & (ch["strike"] == p["strike"])]
        tr = simulate_contract(m1, rules, costs, setups)
        if tr.empty:
            continue
        tr.insert(0, "date", p["date"])
        tr.insert(1, "typ", p["typ"])
        tr.insert(2, "strike", p["strike"])
        tr.insert(3, "level", p["level"])
        tr.insert(4, "symbol", m1["symbol"].iloc[0])
        out.append(tr)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def summarize(tr: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    if tr.empty:
        return pd.DataFrame()
    g = tr.groupby(by, observed=True)

    def max_dd(x):
        eq = x.cumsum()
        return float((eq - eq.cummax()).min())

    return pd.DataFrame({
        "trades": g.size(),
        "win_pct": g["net_pts"].apply(lambda x: (x > 0).mean() * 100).round(1),
        "avg_R": g["r_multiple"].mean().round(2),
        "avg_net_pts": g["net_pts"].mean().round(2),
        "avg_risk_pts": g["risk_pts"].mean().round(2),
        "total_rs_per_lot": g["net_rupees_per_lot"].sum().round(0),
        "max_dd_rs_per_lot": g["net_rupees_per_lot"].apply(max_dd).round(0),
    })
