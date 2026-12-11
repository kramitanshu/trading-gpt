"""Cost-aware backtest on the label outcomes.

Each signal at bar t trades at bar t+1's open and exits by the same triple-barrier rule as the
labels (target, stop, or time-out within the day). One position per symbol at a time: new
signals are ignored while a trade is open. Only tradable symbols (not indices).

Charges are an APPROXIMATION of Indian intraday equity costs. Check them against one of your
Fyers contract notes and edit Costs() to match exactly.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Costs:
    notional: float = 100_000.0     # rupees per trade
    brokerage_per_order: float = 20.0
    brokerage_pct_cap: float = 0.0003  # brokerage = min(Rs 20, 0.03%)
    stt_sell: float = 0.00025        # intraday equity STT, sell side
    exchange_txn: float = 0.0000297  # NSE transaction charge, both sides
    sebi_per_crore: float = 10.0
    stamp_buy: float = 0.00003
    gst: float = 0.18
    slippage_bps: float = 1.0        # per side

    def round_trip_fraction(self) -> float:
        n = self.notional
        brokerage = 2 * min(self.brokerage_per_order, self.brokerage_pct_cap * n)
        txn = 2 * self.exchange_txn * n
        sebi = 2 * self.sebi_per_crore * n / 1e7
        total = brokerage + txn + sebi + self.stt_sell * n + self.stamp_buy * n
        total += self.gst * (brokerage + txn + sebi)
        total += 2 * self.slippage_bps / 1e4 * n
        return total / n


def run(signal: np.ndarray, long_ret: np.ndarray, short_ret: np.ndarray, sym: np.ndarray, ts: np.ndarray,
        tradable: np.ndarray, horizon: int, costs: Costs = Costs()) -> pd.DataFrame:
    """signal: +1 long, -1 short, 0 none, per bar. Returns one row per trade."""
    cost = costs.round_trip_fraction()
    rows = []
    order = np.lexsort((ts, sym))
    busy_until = {}
    for i in order:
        s = signal[i]
        if s == 0 or not tradable[i]:
            continue
        r = long_ret[i] if s > 0 else short_ret[i]
        if not np.isfinite(r):
            continue
        k = int(sym[i])
        pos_in_sym = i  # arrays are grouped by symbol, so index order == time order within a symbol
        if busy_until.get(k, -1) >= pos_in_sym:
            continue
        busy_until[k] = pos_in_sym + horizon  # conservative: assume the trade can last the full horizon
        rows.append((int(ts[i]), k, int(s), float(r), float(r - cost)))
    trades = pd.DataFrame(rows, columns=["ts", "sym", "side", "gross", "net"])
    if not trades.empty:
        trades["ts"] = pd.to_datetime(trades["ts"]).dt.tz_localize("UTC").dt.tz_convert("Asia/Kolkata")
    return trades


def summarize(trades: pd.DataFrame, costs: Costs = Costs()) -> dict:
    if trades.empty:
        return {"trades": 0}
    net = trades["net"]
    pnl = net * costs.notional
    daily = pnl.groupby(trades["ts"].dt.date).sum()
    equity = daily.cumsum()
    dd = (equity - equity.cummax()).min()
    sharpe = float(daily.mean() / daily.std() * np.sqrt(250)) if len(daily) > 1 and daily.std() > 0 else 0.0
    return {
        "trades": int(len(trades)),
        "long_share": round(float((trades["side"] > 0).mean()), 3),
        "win_rate": round(float((net > 0).mean()), 3),
        "avg_gross_bps": round(float(trades["gross"].mean() * 1e4), 2),
        "avg_net_bps": round(float(net.mean() * 1e4), 2),
        "cost_bps": round(costs.round_trip_fraction() * 1e4, 2),
        "total_net_rupees": round(float(pnl.sum()), 0),
        "max_drawdown_rupees": round(float(dd), 0),
        "sharpe_daily": round(sharpe, 2),
        "days_traded": int(len(daily)),
    }
