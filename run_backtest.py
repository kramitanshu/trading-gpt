# run_backtest.py - run with:  python run_backtest.py --tf 5 --capital 60000
import argparse
import shutil
from pathlib import Path

import pandas as pd
from dataclasses import replace
from tgpt.candles.bars import resample
from tgpt.fyers.store import CandleStore
from tgpt.options.download import list_expiries, load_expiry
from tgpt.strategy.day_setup import day_setup
from tgpt.strategy.logger import append_csv, log_day
from tgpt.strategy.premium_zones import contract_day
from tgpt.strategy.trade_manager import LOT_SIZE, LOTS, run_day, zone_low_of
from tgpt.strategy.triggers import find_fbds, tradeable
from tgpt.strategy.strike_trail import trail_strikes, in_window
from tgpt.strategy.zone_roles import RULES
from tgpt.strategy.basin import find_basin_signals, to_fbd
from tgpt.strategy import basin_v6
from tgpt.strategy.basin_v6 import _base_for, find_basin6_signals, parse_base_map
import level_dir
import retest_only
UNDERLYING = "NSE:NIFTY50-INDEX"   # default; --underlying BSE:SENSEX-INDEX for Sensex (proposal 38)
from tgpt.strategy import trade_manager
COLS = ["ts", "open", "high", "low", "close", "volume"]


def day_signals(args, chain, spot, vix, d, dte, lv=None):
    """Everything up to the entries of one day: strikes, bars, signals (shared by run_backtest and paper_trader).
    Raises ValueError when there is no 09:45 setup."""
    setup = day_setup(spot, vix, d, step=args.strike_step)
    bars_by_typ, signals, missing = {}, [], []
    if args.trail and (args.trail_dte is None or dte in args.trail_dte):
        windows = trail_strikes(spot, d, setup.ce_strike, setup.pe_strike, step=args.trail)
    else:
        windows = [("CE", setup.ce_strike, None, None), ("PE", setup.pe_strike, None, None)]

    for typ, strike, start, end in windows:
        c = contract_day(chain, typ, strike, d)
        if c.empty:
            missing.append(f"{typ}{strike}")
            continue
        bars_by_typ[(typ, strike)] = resample(c[COLS], args.tf)
        if args.setup in ("basin", "basin6"):
            if args.setup == "basin":
                raw = find_basin_signals(chain, typ, strike, d, args.tf)
            else:                                                  # v6 rules (user, 4 Dec)
                raw = find_basin6_signals(chain, typ, strike, d, args.tf, merge_gap=args.merge_gap,
                                          base_pct=args.base_pct, lockout=args.lockout,
                                          start_rule=args.start_rule, start_max=args.start_max,
                                          base_map=parse_base_map(args.base_map),
                                          cap_map=parse_base_map(args.cap_map),
                                          merge_max_w=args.merge_max_w)
            if dte in args.room_dte:
                raw = [b for b in raw if b.room is None or b.room >= args.min_room]
            found = [to_fbd(b) for b in raw]
        else:
            found = find_fbds(chain, typ, strike, d, args.tf, zones=args.zones)
        new = [f for f in found if tradeable(f, args.tf) and in_window(f, start, end, args.tf)]
        if args.stop_pct:
            new = [replace(f, stop=round(f.entry * (1 - args.stop_pct / 100), 2)) for f in new]
        if args.stop_map:                                          # proposal 25: % stop by premium
            smap = parse_base_map(args.stop_map)
            new = [replace(f, stop=round(f.entry * (1 - _base_for(f.entry, 0, smap) / 100), 2)) for f in new]
        if args.min_premium:
            new = [f for f in new if f.entry >= args.min_premium]
        signals += [(f, typ, strike) for f in new]

    lv_log = []
    if args.level_dir:
        signals, lv_log = level_dir.filter_signals(signals, lv[0], lv[1], d, args.tf)
    rt_dropped = []
    if args.retest_only is not None:
        signals, rt_dropped = retest_only.apply(signals, bars_by_typ, args.retest_only, args.retest_wait,
                                                args.retest_close)
    return setup, windows, bars_by_typ, signals, missing, rt_dropped, lv_log


def trade_day(args, signals, bars_by_typ, balance):
    """Run the trade manager on one day's signals (shared by run_backtest and paper_trader)."""
    return run_day(signals, bars_by_typ, args.max_per_side, args.loss_limit,
                   balance, args.max_per_day, flip=args.flip, amount=args.amount,
                   zone_step=args.zone_stop, day_stop=args.day_stop,
                   early_pct=args.early_book, early_share=args.early_share,
                   merged_keys=basin_v6.MERGED_ENTRIES if args.side_off else None,
                   split_band=args.split_retest, split_wait=args.split_wait)


def build_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", type=int, required=True, help="timeframe in minutes: 1, 2, 4 or 5")
    ap.add_argument("--start", type=lambda s: pd.Timestamp(s).date(), help="first day, e.g. 2025-01-01")
    ap.add_argument("--end", type=lambda s: pd.Timestamp(s).date(), help="last day, e.g. 2025-12-31")
    ap.add_argument("--out", default="results")
    ap.add_argument("--capital", type=float, default=1_000_000, help="starting dummy money")
    ap.add_argument("--max-per-side", type=int, default=99)
    ap.add_argument("--max-per-day", type=int, default=3)
    ap.add_argument("--loss-limit", type=float, default=31_200)
    ap.add_argument("--skip-expiry", action="store_true", help="don't trade on expiry days")
    ap.add_argument("--flip", choices=["always", "never", "losing"], default="never")
    ap.add_argument("--stop-pct", type=float, default=10, help="fixed stop X%% below entry (0 = under the FBD wick)")
    ap.add_argument("--min-premium", type=float, default=0)
    ap.add_argument("--trail", type=int, default=0, help="move opposite strike every N spot points (0 = off)")
    ap.add_argument("--dte", type=lambda s: [int(x) for x in s.split(",")],
                help="only trade these days-to-expiry, e.g. 0,1 (0 = expiry day)")
    ap.add_argument("--trail-dte", type=lambda s: [int(x) for x in s.split(",")],
                help="use the trail only on these days-to-expiry, e.g. 0,1")
    ap.add_argument("--zones", choices=sorted(RULES), default="box")
    ap.add_argument("--setup", choices=["fbd", "basin", "basin6"], default="fbd")
    ap.add_argument("--room-dte", type=lambda s: [int(x) for x in s.split(",")], default=[0, 1, 2],
                help="basin: days-to-expiry where the room check applies")
    ap.add_argument("--min-room", type=float, default=1.0, help="basin: nearest zone above >= this (1.0 = +100%%)")
    ap.add_argument("--amount", type=float, default=0, help="rupees per trade (0 = fixed 4 lots)")
    ap.add_argument("--merge-gap", type=float, default=0.15)
    ap.add_argument("--base-pct", type=float, default=0.90)
    ap.add_argument("--lockout", choices=["low", "close", "off", "pair", "track"], default="low")
    ap.add_argument("--start-rule", choices=["off", "wait", "tall"], default="off",
                    help="basin6, proposal 2: which candle may start a zone (testing)")
    ap.add_argument("--base-map", default="", help="basin6 proposal 23: premium:pct list, e.g. 50:0.4,100:0.3,150:1.0")
    ap.add_argument("--cap-map", default="", help="basin6 proposal 27: zone-height cap by zone low, e.g. 0:1.0,20:0.6,50:0.4")
    ap.add_argument("--stop-map", default="", help="proposal 25: stop %% below entry by entry premium, e.g. 0:30,20:25,50:15,100:10")
    ap.add_argument("--start-max", type=float, default=0.30, help="basin6 --start-rule tall: max candle range / high")
    ap.add_argument("--level-dir", action="store_true",
                    help="proposal 31: trade only the side heading to yesterday's close-based high/low; switch after the level is reached")
    ap.add_argument("--zone-stop", type=float, default=None,
                    help="proposal 33: skip if entry >= zone low x1.5; at zone low x1.5 stop -> entry; "
                         "at that level + this share (e.g. 0.10) stop -> zone low x1.5")
    ap.add_argument("--day-stop", action="store_true",
                    help="proposal 34: no new trades after any trade of the day reaches +100%%")
    ap.add_argument("--early-book", type=float, default=None,
                    help="proposal 35 A: at +this share above entry (e.g. 0.15) book part of the lots, stop unchanged")
    ap.add_argument("--early-share", type=float, default=0.5, help="share of lots booked there (rounded up)")
    ap.add_argument("--merge-max-w", type=float, default=None,
                    help="proposal 37: a merged setup needs the lower zone at most this tall (0.10 = 10%%)")
    ap.add_argument("--side-off", action="store_true",
                    help="proposal 37: after a merged-setup trade hits its stop, no more trades on that side that day")
    ap.add_argument("--underlying", default=UNDERLYING, help="NSE:NIFTY50-INDEX or BSE:SENSEX-INDEX")
    ap.add_argument("--strike-step", type=int, default=50, help="strike gap: Nifty 50, Sensex 100")
    ap.add_argument("--lot-size", type=int, default=65, help="units per lot: Nifty 65, Sensex 20")
    ap.add_argument("--slippage", type=float, default=0.5, help="rupees per unit lost on each side")
    ap.add_argument("--split-retest", type=float, default=None,
                    help="proposal 39: half the lots at the breakout, half on a retest: a candle whose low comes "
                         "within this share above the zone high (0.03 = 3%%) and closes above it")
    ap.add_argument("--split-wait", type=int, default=2, help="candles after the breakout to wait for the retest")
    ap.add_argument("--retest-only", type=float, default=None,
                    help="proposal 40: enter only after a retest: a WICK back to within this share above the "
                         "breakout level (0.03 = 3%%) in the next --retest-wait candles; stop hit first = no trade")
    ap.add_argument("--retest-wait", type=int, default=2, help="candles after the breakout to wait for the retest")
    ap.add_argument("--retest-close", action="store_true", help="proposal 41: buy at retest candle close (must close above zone high), stop = its low")
    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    trade_manager.LOT_SIZE = args.lot_size           # used by P&L, costs and sizing
    trade_manager.SLIPPAGE = args.slippage
    if args.split_retest is not None and args.amount:
        ap.error("--split-retest works with fixed lots (no --amount)")
    if args.early_book and not args.amount:
        ap.error("--early-book needs --amount (the % ladder)")

    out = Path(args.out) / f"tf_{args.tf}"
    if out.exists():
        shutil.rmtree(out)

    root = Path("data")
    store = CandleStore(root)
    spot = store.load_clean(args.underlying, "1")
    vix = store.load_clean("NSE:INDIAVIX-INDEX", "1")
    expiries = list_expiries(root, args.underlying)
    if args.level_dir:
        lv_spot, lv_days = level_dir.prepare(spot)

    days = sorted(pd.to_datetime(spot["ts"]).dt.date.unique())
    all_days = list(days);
    days = [d for d in days if d.isoformat() <= expiries[-1]]
    first_day = pd.to_datetime(load_expiry(root, args.underlying, expiries[0])["ts"]).dt.date.min()
    days = [d for d in days if d >= first_day]
    if args.start:
        days = [d for d in days if d >= args.start]
    if args.end:
        days = [d for d in days if d <= args.end]

    balance = lowest = args.capital
    chain, chain_exp = None, None
    for d in days:
        exp = next(e for e in expiries if e >= d.isoformat())
        if exp != chain_exp:
            chain, chain_exp = load_expiry(root, args.underlying, exp), exp
        exp_day = pd.Timestamp(exp).date()
        dte = sum(1 for x in all_days if d < x <= exp_day)
        summary = {"day": d, "tf": args.tf, "expiry": exp, "dte": dte}
        if args.skip_expiry and d == exp_day:
            append_csv(pd.DataFrame([summary | {"status": "expiry day skipped", "balance": balance}]),
                       out / "days.csv")
            continue
        if args.dte is not None and dte not in args.dte:
            continue
        try:
            setup, windows, bars_by_typ, signals, missing, rt_dropped, lv_log = day_signals(
                args, chain, spot, vix, d, dte, (lv_spot, lv_days) if args.level_dir else None)
        except ValueError as exc:
            if "No data before" not in str(exc):
                raise
            append_csv(pd.DataFrame([summary | {"status": "no 09:45 setup", "balance": balance}]), out / "days.csv")
            continue
        if lv_log:
            append_csv(pd.DataFrame(lv_log), out / "level_log.csv")
        if args.zone_stop is not None and signals and all(zone_low_of(f) is None for f, _, _ in signals):
            print(f"WARNING {d}: signals carry no zone low, --zone-stop has no effect")
        trades, decisions = trade_day(args, signals, bars_by_typ, balance)
        log_day(trades, decisions + rt_dropped, d, args.tf, root=args.out)
        net = sum(t.net_rs for t in trades)
        balance += net
        lowest = min(lowest, balance)
        max_cap = max((t.entry * t.lots for t in trades), default=0) * args.lot_size
        append_csv(pd.DataFrame([summary | {
            "status": "ok" if not missing else f"missing {missing}",
            "strikes": len(windows),
            "vix": round(setup.vix, 2), "ce": setup.ce_strike, "pe": setup.pe_strike,
            "signals": len(signals), "trades": len(trades), "net_rs": round(net, 2),
            "max_capital_rs": round(max_cap, 2), "balance": round(balance, 2)}]), out / "days.csv")
        print(f"{d}  trades {len(trades):2d}  net Rs {net:9,.0f}  balance Rs {balance:10,.0f}")

        if balance <= 0:
            print(f"\nACCOUNT BLOWN on {d}: balance Rs {balance:,.0f}")
            break

    print(f"\nstart Rs {args.capital:,.0f} -> end Rs {balance:,.0f} | lowest Rs {lowest:,.0f}")
    tr_path = out / "trades.csv"
    if tr_path.exists():
        tr = pd.read_csv(tr_path)
        print(f"TF {args.tf}: {len(tr)} trades | gross Rs {tr['pnl_rs'].sum():,.0f} "
              f"| costs Rs {tr['costs_rs'].sum():,.0f} | NET Rs {tr['net_rs'].sum():,.0f} "
              f"| net win {100 * (tr['net_rs'] > 0).mean():.1f}%")


if __name__ == "__main__":
    main()