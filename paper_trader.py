# paper_trader.py - proposal 42 (8 Dec): PAPER trading, no orders are ever sent.
#
# Every 5 minutes, just after a candle closes, it pulls today's 1-minute bars from the Fyers history API,
# keeps only the candles that have finished, and runs the SAME code as run_backtest.py
# (day_signals + trade_day: zones, breakout, retest, stops, ladder). New entries, bookings and exits are
# printed and written to paper/<date>/.
#
# Same flags as run_backtest.py, plus a few paper-only ones. Example (retest-only, Nifty):
#   python -m tgpt fyers-login            (once each morning)
#   python paper_trader.py --tf 5 --setup basin6 ... --retest-only 0.03 --retest-wait 2
#
# Test without Fyers on a saved day:   python paper_trader.py <same flags> --replay paper/2026-12-08
from __future__ import annotations

import csv
import io
import json
import math
import time as systime
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import run_backtest as rb
from tgpt.options.symbols import parse
from tgpt.strategy import trade_manager
from tgpt.strategy.day_setup import day_setup
from tgpt.strategy.strike_trail import trail_strikes

IST = ZoneInfo("Asia/Kolkata")
VIX = "NSE:INDIAVIX-INDEX"
FIRST_CHECK = time(9, 45)        # strikes are fixed at 09:45 (day_setup)
LAST_CHECK = time(15, 30)
FAR = pd.Timedelta(hours=12)     # an open trade "ends" after today -> no second trade while it is open
NAMES = {"NSE:NIFTY50-INDEX": ("NSE_FO", "NIFTY"), "BSE:SENSEX-INDEX": ("BSE_FO", "SENSEX")}


# ---------------------------------------------------------------- trading calendar
def trading_days(frm: date, to: date, holidays: set[date]) -> list[date]:
    out, d = [], frm
    while d <= to:
        if d.weekday() < 5 and d not in holidays:
            out.append(d)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------- option symbols (Fyers public symbol master)
def option_symbols(underlying: str) -> dict:
    """{(expiry date, 'CE'/'PE', strike): fyers symbol} for the index's options."""
    import requests

    seg, name = NAMES[underlying]
    text = requests.get(f"https://public.fyers.in/sym_details/{seg}.csv", timeout=60).text
    out = {}
    for row in csv.reader(io.StringIO(text)):
        sym = next((c for c in row if c.startswith(("NSE:", "BSE:"))), None)
        o = parse(sym) if sym else None
        if not o or o.name != name:
            continue
        try:
            exp = datetime.fromtimestamp(int(float(row[8])), IST).date()   # column 9 = expiry (epoch)
        except (ValueError, IndexError):
            continue
        out[(exp, o.typ, float(o.strike))] = sym
    if not out:
        raise SystemExit(f"No {name} options found in {seg}.csv (Fyers file format changed?)")
    return out


# ---------------------------------------------------------------- data sources
class LiveSource:
    """Fyers history API. Earlier days of a contract are fetched once; today is fetched every cycle."""

    def __init__(self, folder: Path):
        from tgpt.config import PLAN_LIMITS, FyersConfig
        from tgpt.fyers import auth
        from tgpt.fyers.history import HistoryClient
        from tgpt.fyers.ratelimit import RateLimiter

        cfg = FyersConfig.from_env()
        self.client = HistoryClient(auth.get_client(cfg), RateLimiter(*PLAN_LIMITS[cfg.plan]))
        self.folder = folder
        self.old = {}

    def _get(self, sym, frm, to):
        from tgpt.fyers.history import candles_to_frame
        return candles_to_frame(self.client.fetch_chunk(sym, "1", frm, to))

    def bars(self, sym, day, since=None):
        """1-min bars of `sym` from `since` (or `day`) to `day`; saved to the day folder for --replay."""
        today = self._get(sym, day, day)
        if since and since < day:
            if sym not in self.old:
                self.old[sym] = self._get(sym, since, day - timedelta(days=1))
            today = pd.concat([self.old[sym], today], ignore_index=True)
        today.to_parquet(self.folder / "data" / f"{sym.replace(':', '_')}.parquet", index=False)
        return today


class ReplaySource:
    """Bars saved by an earlier live run (paper/<date>/data). No Fyers needed."""

    def __init__(self, folder: Path):
        self.data = folder / "data"

    def bars(self, sym, day, since=None):
        p = self.data / f"{sym.replace(':', '_')}.parquet"
        if not p.exists():
            return pd.DataFrame(columns=rb.COLS)
        return pd.read_parquet(p)


def done(df: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Only 1-min candles that have finished before `cutoff` (no peeking at the candle still forming)."""
    if df.empty:
        return df
    return df[pd.to_datetime(df["ts"]) < cutoff].reset_index(drop=True)


# ---------------------------------------------------------------- trade manager: open trades
_manage = trade_manager.manage_trade


def manage_open_aware(trade, bars, flip_at=None):
    """Same as manage_trade, but a trade still running at the last candle stays OPEN (marked to that close)."""
    after = bars[pd.to_datetime(bars["ts"]) > trade.entry_at]
    if after.empty:                                   # entry on the latest candle: nothing to walk yet
        trade.close_all(trade.entry_at + FAR, trade.entry, "end of data")
        return trade
    t = _manage(trade, bars, flip_at)
    if t.exit_reason == "end of data":
        t.exit_at = t.entry_at + FAR                  # still open: blocks new trades like the backtest would
    return t


trade_manager.manage_trade = manage_open_aware


# ---------------------------------------------------------------- one cycle
def key(t):
    return f"{t.typ} {int(t.strike)} @ {pd.Timestamp(t.entry_at):%H:%M}"


def cycle(args, src, day, dte, exp, symbols, since, cutoff, folder, seen, say):
    spot = done(src.bars(args.underlying, day), cutoff)
    vix = done(src.bars(VIX, day), cutoff)
    try:
        setup = day_setup(spot, vix, day, step=args.strike_step)
    except ValueError:
        return None
    if args.trail and (args.trail_dte is None or dte in args.trail_dte):
        windows = trail_strikes(spot, day, setup.ce_strike, setup.pe_strike, step=args.trail)
    else:
        windows = [("CE", setup.ce_strike, None, None), ("PE", setup.pe_strike, None, None)]

    frames = []
    for typ, strike, _, _ in windows:
        sym = symbols.get((exp, typ, float(strike)))
        if not sym:
            if ("nosym", typ, strike) not in seen["skips"]:
                seen["skips"].add(("nosym", typ, strike))
                say(f"  !! no Fyers symbol for {typ} {strike} expiry {exp} - this strike is not watched")
            continue
        c = done(src.bars(sym, day, since), cutoff)
        if c.empty:
            continue
        o = parse(sym)
        c = c.assign(symbol=sym, strike=float(o.strike), typ=o.typ)
        frames.append(c)
    chain = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(
        columns=rb.COLS + ["symbol", "strike", "typ"])

    setup, windows, bars_by_typ, signals, missing, rt_dropped, _ = rb.day_signals(
        args, chain, spot, vix, day, dte, None)
    trades, decisions = rb.trade_day(args, signals, bars_by_typ, args.capital)

    # ---- report what is new since the last cycle
    now_keys = {key(t) for t in trades}
    for k in sorted(seen["entries"] - now_keys):
        say(f"  !! {k}: entry shown earlier is GONE now (later candles changed the setup) - logged")
        seen["withdrawn"].add(k)
    for t in trades:
        k = key(t)
        if k not in seen["entries"]:
            seen["entries"].add(k)
            say(f"  BUY  {k}  {t.lots} lots at {t.entry:.2f}  stop {t.initial_stop:.2f}  "
                f"(Rs {t.entry * t.lots * trade_manager.LOT_SIZE:,.0f})")
        for e in t.events:
            if e[1] == "end of data":
                continue
            ek = (k, str(e[0]), e[1])
            if ek not in seen["events"]:
                seen["events"].add(ek)
                if not e[2]:
                    say(f"  STOP {k}  moved: {e[1]} -> {e[3]:.2f}  (candle {pd.Timestamp(e[0]):%H:%M})")
                else:
                    say(f"  {'EXIT' if t.exit_reason == e[1] else 'BOOK'} {k}  {e[1]}: {abs(e[2])} lots at "
                        f"{e[3]:.2f}  (candle {pd.Timestamp(e[0]):%H:%M})")
    wait_end = pd.Timedelta(minutes=args.tf * (args.retest_wait + 1))
    for s, typ, strike, why in rt_dropped + [d for d in decisions if d[3] != "taken"]:
        at = pd.Timestamp(s.reclaim_at)
        if "no retest" in str(why) and at + wait_end > cutoff:      # retest candles not finished yet
            wk = ("wait", typ, float(strike), str(at))
            if wk not in seen["skips"]:
                seen["skips"].add(wk)
                say(f"  watch {typ} {int(strike)} breakout {at:%H:%M} at {s.entry:.2f}: waiting for a retest")
            continue
        dk = (typ, float(strike), str(at), str(why))
        if dk not in seen["skips"]:
            seen["skips"].add(dk)
            say(f"  skip {typ} {int(strike)} setup {at:%H:%M}: {why}")

    open_t = [t for t in trades if t.exit_reason == "end of data"]
    closed = sum(t.net_rs for t in trades if t.exit_reason != "end of data")
    running = sum(t.net_rs for t in open_t)
    say(f"  CE {setup.ce_strike} / PE {setup.pe_strike} | strikes {len(windows)} | trades {len(trades)} "
        f"| open {len(open_t)} | closed net Rs {closed:,.0f} | open now Rs {running:,.0f}")

    rows = [{"entry_at": t.entry_at, "typ": t.typ, "strike": t.strike, "entry": t.entry, "lots": t.lots,
             "stop": t.initial_stop, "status": "OPEN" if t.exit_reason == "end of data" else t.exit_reason,
             "exit_at": None if t.exit_reason == "end of data" else t.exit_at,
             "net_rs": t.net_rs} for t in trades]
    pd.DataFrame(rows).to_csv(folder / "trades.csv", index=False)
    return trades


# ---------------------------------------------------------------- main
def main():
    ap = rb.build_parser()
    ap.add_argument("--expiry", type=lambda s: date.fromisoformat(s), help="option expiry (default: nearest)")
    ap.add_argument("--today-dte", type=int, dest="paper_dte", help="days to expiry today (default: weekdays minus --holidays)")
    ap.add_argument("--holidays", default="", help="exchange holidays to skip in dte, e.g. 2026-12-25")
    ap.add_argument("--days-before", type=int, default=5, help="contract history days, same as the download")
    ap.add_argument("--delay", type=int, default=30, help="seconds after a candle closes before checking")
    ap.add_argument("--replay", default=None, help="paper/<date> folder: rerun a saved day without Fyers")
    ap.set_defaults(out="paper")
    args = ap.parse_args()
    if args.level_dir:
        ap.error("--level-dir is not supported in paper trading")
    trade_manager.LOT_SIZE = args.lot_size
    trade_manager.SLIPPAGE = args.slippage
    holidays = {date.fromisoformat(x) for x in args.holidays.split(",") if x}

    if args.replay:
        folder = Path(args.replay)
        meta = json.loads((folder / "meta.json").read_text())
        day, exp, dte = (date.fromisoformat(meta["day"]), date.fromisoformat(meta["expiry"]), meta["dte"])
        symbols = {(exp, k.split()[0], float(k.split()[1])): v for k, v in meta["symbols"].items()}
        src = ReplaySource(folder)
    else:
        day = datetime.now(IST).date()
        symbols = option_symbols(args.underlying)
        exps = sorted({e for e, _, _ in symbols if e >= day})
        exp = args.expiry or exps[0]
        dte = args.paper_dte if args.paper_dte is not None else len(trading_days(day + timedelta(days=1), exp, holidays))
        folder = Path(args.out) / day.isoformat()
        (folder / "data").mkdir(parents=True, exist_ok=True)
        src = LiveSource(folder)
        mine = {f"{t} {int(s)}": v for (e, t, s), v in symbols.items() if e == exp}
        (folder / "meta.json").write_text(json.dumps({"day": day.isoformat(), "expiry": exp.isoformat(),
                                                       "dte": dte, "symbols": mine}))
    # contract history: the same last N trading days up to expiry that the backtest download keeps
    window = trading_days(exp - timedelta(days=3 * args.days_before + 10), exp, holidays)[-args.days_before:]
    since = window[0] if window else day
    if args.dte is not None and dte not in args.dte:
        raise SystemExit(f"dte {dte} is not in --dte {args.dte}: no trading today")

    log = (folder / ("replay.log" if args.replay else "events.log")).open("a", encoding="utf-8")

    def say(msg):
        print(msg, flush=True)
        log.write(msg + "\n")
        log.flush()

    say(f"\n=== PAPER {args.underlying} {day} | expiry {exp} | dte {dte} | contract history from {since} "
        f"| lot {args.lot_size} | NO ORDERS ARE SENT ===")
    seen = {"entries": set(), "events": set(), "skips": set(), "withdrawn": set()}
    step = pd.Timedelta(minutes=args.tf)
    first = pd.Timestamp(datetime.combine(day, FIRST_CHECK), tz=IST)
    last = pd.Timestamp(datetime.combine(day, LAST_CHECK), tz=IST)

    if args.replay:
        cut = first
        while cut <= last:
            say(f"[{cut:%H:%M}]")
            cycle(args, src, day, dte, exp, symbols, since, cut, folder, seen, say)
            cut += step
    else:
        while True:
            now = pd.Timestamp.now(tz=IST)
            cut = now.floor(f"{args.tf}min")
            if cut < first:
                cut = first
            if cut > last:
                break
            wait = (cut + pd.Timedelta(seconds=args.delay) - now).total_seconds()
            if wait > 0:
                systime.sleep(wait)
            say(f"[{cut:%H:%M}] checked {pd.Timestamp.now(tz=IST):%H:%M:%S}")
            try:
                cycle(args, src, day, dte, exp, symbols, since, cut, folder, seen, say)
            except Exception as exc:                     # keep running; one bad cycle must not stop the day
                say(f"  ERROR this cycle: {type(exc).__name__}: {exc}")
            nxt = cut + step
            if nxt > last:
                break
            systime.sleep(max(0.0, (nxt - pd.Timestamp.now(tz=IST)).total_seconds()))

    say(f"=== end of day. Trades in {folder / 'trades.csv'}. Entries withdrawn later: "
        f"{len(seen['withdrawn'])} {sorted(seen['withdrawn'])} ===")


if __name__ == "__main__":
    main()