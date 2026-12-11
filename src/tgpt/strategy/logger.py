from pathlib import Path

import pandas as pd

from tgpt.strategy import trade_manager   # read LOT_SIZE at call time (run_backtest --lot-size changes it)

def append_csv(df, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, mode="a", header=not path.exists(), index=False)


def log_day(trades, decisions, day, tf, root="results"):
    folder = Path(root) / f"tf_{tf}"
    risk = lambda t: t.entry - t.initial_stop
    capital = lambda t: t.entry * t.lots * trade_manager.LOT_SIZE

    tr = pd.DataFrame([{
        "day": day, 
        "tf": tf, 
        "typ": t.typ, 
        "strike": t.strike,
        "entry_at": t.entry_at, 
        "entry": t.entry, 
        "lots": t.lots,
        "stop": t.initial_stop,
        "stop_pct": round(100 * risk(t) / t.entry, 1),
        "exit_at": t.exit_at, 
        "exit_reason": t.exit_reason,
        "pnl_points": round(t.pnl_points, 2), 
        "pnl_rs": t.pnl_rs,
        "costs_rs": t.costs_rs, "net_rs": t.net_rs,
        "capital_rs": round(capital(t), 2),
        "return_pct": round(100 * t.pnl_rs / capital(t), 1),
        "r_multiple": round(t.pnl_points / t.lots / risk(t), 2) if risk(t) > 0 else None,
    } for t in trades])

    ev = pd.DataFrame([{
        "day": day, 
        "tf": tf, 
        "typ": t.typ, 
        "entry_at": t.entry_at,
        "time": e[0], 
        "action": e[1], 
        "lots": e[2], 
        "price": e[3],
    } for t in trades for e in t.events])

    sg = pd.DataFrame([{
        "day": day, 
        "tf": tf, 
        "typ": typ, 
        "strike": strike, 
        "break_at": s.break_at,
        "reclaim_at": s.reclaim_at, 
        "base_low": s.zone_low, 
        "base_high": s.zone_high,
        "setup_low": s.setup_low, 
        "entry": s.entry, 
        "stop": s.stop, 
        "decision": why,
    } for s, typ, strike, why in decisions])

    for df, name in [(tr, "trades.csv"), (ev, "events.csv"), (sg, "signals.csv")]:
        if not df.empty:
            append_csv(df, folder / name)