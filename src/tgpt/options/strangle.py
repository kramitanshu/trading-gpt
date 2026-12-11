"""Cheap-strangle test on REAL expired option premiums.

Scenario (yours): late in the day, close to expiry, buy a cheap call above spot AND a cheap put
below spot (e.g. about Rs 10 each). If spot makes a big move either way, gamma makes the winning
leg explode and it pays for both.

For every expiry, every study day and every entry time:
  entry   = the CE (strike above spot) and PE (strike below spot) whose price is closest to the
            target premium, bought at that minute's close + slippage
  exits   = each leg is sold when it reaches `take_profit` x its entry price, otherwise at the
            `exit_time` close (default 15:15, before expiry settlement)
  P&L     = in premium points per unit, after option charges; x lot size for rupees
Context recorded at entry: days to expiry, distance to yesterday's high/low (points and in
VIX-implied sigmas for the rest of the day), VIX.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class OptionCosts:
    """Approximate Indian index-option charges for BUYING. Check against a Fyers contract note."""
    lot_size: int = 75                 # set to the current lot size of the index you study
    brokerage_per_order: float = 20.0
    stt_sell_pct: float = 0.001        # STT on option premium, sell side (check the current rate)
    exchange_txn_pct: float = 0.0003503
    sebi_per_crore: float = 10.0
    stamp_buy_pct: float = 0.00003
    gst: float = 0.18
    slippage_points: float = 0.25      # per leg per side (half a typical spread on cheap options)

    def round_trip_points(self, buy: float, sell: float) -> float:
        """Charges for one leg (buy + sell), expressed per unit in premium points."""
        q = self.lot_size
        b_val, s_val = buy * q, sell * q
        brokerage = 2 * self.brokerage_per_order
        txn = self.exchange_txn_pct * (b_val + s_val)
        sebi = self.sebi_per_crore * (b_val + s_val) / 1e7
        total = brokerage + txn + sebi + self.stt_sell_pct * s_val + self.stamp_buy_pct * b_val
        total += self.gst * (brokerage + txn + sebi)
        return total / q + 2 * self.slippage_points


def _pick(chain_t: pd.DataFrame, spot: float, typ: str, target: float, min_price: float) -> pd.Series | None:
    """Out-of-the-money leg priced closest to target; none if nothing is within 0.5x-2x of the target."""
    side = chain_t[(chain_t["typ"] == typ) & (chain_t["close"] >= min_price)
                   & (chain_t["close"] >= 0.5 * target) & (chain_t["close"] <= 2 * target)]
    side = side[side["strike"] > spot] if typ == "CE" else side[side["strike"] < spot]
    if side.empty:
        return None
    return side.iloc[(side["close"] - target).abs().argsort().iloc[0]]


def simulate(chain: pd.DataFrame, spot_1min: pd.DataFrame, expiry: str, context: pd.DataFrame | None,
             entry_times=("13:00", "13:30", "14:00"), target: float = 10.0, min_price: float = 2.0,
             take_profit: float = 3.0, exit_time: str = "15:15", costs: OptionCosts = OptionCosts()) -> pd.DataFrame:
    """One row per strangle. `context` (optional): per-minute index context with columns ts, pdh, pdl, vix."""
    if chain.empty:
        return pd.DataFrame()
    ch = chain.copy()
    ch["ts"] = pd.to_datetime(ch["ts"])
    ch["date"] = ch["ts"].dt.date
    ch["hhmm"] = ch["ts"].dt.strftime("%H:%M")
    sp = spot_1min.copy()
    sp["ts"] = pd.to_datetime(sp["ts"])
    sp = sp.set_index("ts")["close"]
    exp_date = pd.Timestamp(expiry).date()
    days = sorted(ch["date"].unique())
    ctx = None
    if context is not None and not context.empty:
        ctx = context.copy()
        ctx["ts"] = pd.to_datetime(ctx["ts"])
        ctx = ctx.set_index("ts")
    rows = []
    for d in days:
        dte = int(np.busday_count(d, exp_date))
        day_chain = ch[ch["date"] == d]
        exit_ts = pd.Timestamp(f"{d} {exit_time}").tz_localize(day_chain["ts"].dt.tz)
        for et in entry_times:
            ets = pd.Timestamp(f"{d} {et}").tz_localize(day_chain["ts"].dt.tz)
            if ets not in sp.index or ets >= exit_ts:
                continue
            s0 = float(sp.loc[ets])
            at = day_chain[day_chain["ts"] == ets]
            ce, pe = _pick(at, s0, "CE", target, min_price), _pick(at, s0, "PE", target, min_price)
            if ce is None or pe is None:
                continue
            legs = {}
            for name, leg in (("ce", ce), ("pe", pe)):
                path = day_chain[(day_chain["symbol"] == leg["symbol"]) & (day_chain["ts"] > ets)
                                 & (day_chain["ts"] <= exit_ts)].sort_values("ts")
                buy = float(leg["close"])
                if path.empty:
                    legs[name] = (buy, buy, buy, False)
                    continue
                tp = take_profit * buy
                hit = path[path["high"] >= tp]
                sell = tp if not hit.empty else float(path["close"].iloc[-1])
                legs[name] = (buy, sell, float(path["high"].max()), not hit.empty)
            cost = sum(costs.round_trip_points(b, s) for b, s, _, _ in legs.values())
            gross = sum(s - b for b, s, _, _ in legs.values())
            total_buy = legs["ce"][0] + legs["pe"][0]
            spot_path = sp[(sp.index > ets) & (sp.index <= exit_ts)]
            row = {
                "expiry": expiry, "date": d, "entry": et, "dte": dte, "spot": s0,
                "ce_strike": float(ce["strike"]), "pe_strike": float(pe["strike"]),
                "ce_buy": legs["ce"][0], "pe_buy": legs["pe"][0], "cost_both": total_buy,
                "ce_max": legs["ce"][2], "pe_max": legs["pe"][2],
                "best_multiple": max(legs["ce"][2] / max(legs["ce"][0], 1e-6), legs["pe"][2] / max(legs["pe"][0], 1e-6)),
                "tp_hit": legs["ce"][3] or legs["pe"][3],
                "gross_pts": gross, "charges_pts": cost, "net_pts": gross - cost,
                "net_rupees_per_lot": (gross - cost) * costs.lot_size,
                "spot_move_max_pts": float((spot_path - s0).abs().max()) if not spot_path.empty else 0.0,
                "ce_iv": float(ce.get("iv", np.nan)), "pe_iv": float(pe.get("iv", np.nan)),
            }
            if ctx is not None and ets in ctx.index:
                c = ctx.loc[ets]
                pdh, pdl, vix = float(c.get("pdh", np.nan)), float(c.get("pdl", np.nan)), float(c.get("vix", np.nan))
                mins_left = (15 * 60 + 30) - (ets.hour * 60 + ets.minute)
                sigma = s0 * vix / 100 / np.sqrt(252) * np.sqrt(max(mins_left, 1) / 375) if np.isfinite(vix) else np.nan
                d_hi, d_lo = pdh - s0, s0 - pdl
                near = min(abs(d_hi), abs(d_lo)) if np.isfinite(pdh) and np.isfinite(pdl) else np.nan
                row.update({"vix": vix, "dist_pdh_pts": d_hi, "dist_pdl_pts": d_lo, "nearest_level_pts": near,
                            "nearest_level_sigmas": near / sigma if sigma and np.isfinite(sigma) else np.nan,
                            "rest_of_day_sigma_pts": sigma})
            rows.append(row)
    return pd.DataFrame(rows)


def index_context(spot_1min: pd.DataFrame, vix_1min: pd.DataFrame | None) -> pd.DataFrame:
    """Per-minute yesterday's high/low and VIX for the index (known at that minute)."""
    df = spot_1min[["ts", "high", "low"]].copy()
    df["ts"] = pd.to_datetime(df["ts"])
    df["date"] = df["ts"].dt.date
    daily = df.groupby("date").agg(dh=("high", "max"), dl=("low", "min")).shift(1)
    df["pdh"] = df["date"].map(daily["dh"])
    df["pdl"] = df["date"].map(daily["dl"])
    if vix_1min is not None and not vix_1min.empty:
        v = vix_1min[["ts", "close"]].rename(columns={"close": "vix"}).copy()
        v["ts"] = pd.to_datetime(v["ts"])
        df = pd.merge_asof(df.sort_values("ts"), v.sort_values("ts"), on="ts", direction="backward")
    else:
        df["vix"] = np.nan
    return df[["ts", "pdh", "pdl", "vix"]]


def summarize(trades: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    if trades.empty:
        return pd.DataFrame()
    g = trades.groupby(by, observed=True)
    out = pd.DataFrame({
        "trades": g.size(),
        "avg_cost_both": g["cost_both"].mean().round(1),
        "hit_2x_pct": g["best_multiple"].apply(lambda x: (x >= 2).mean() * 100).round(1),
        "hit_3x_pct": g["best_multiple"].apply(lambda x: (x >= 3).mean() * 100).round(1),
        "win_pct": g["net_pts"].apply(lambda x: (x > 0).mean() * 100).round(1),
        "avg_net_pts": g["net_pts"].mean().round(2),
        "total_net_rs_per_lot": g["net_rupees_per_lot"].sum().round(0),
    })
    return out
