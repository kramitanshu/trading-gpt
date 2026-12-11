import math
from dataclasses import dataclass, field
from datetime import date, time

import pandas as pd

LOTS = 4                  # fixed lots, used when no amount is given (old runs)
LOT_SIZE = 65             # current Nifty lot (since Jan 2026); used for all years so results compare
EXIT_TIME = time(15, 15)
STEP = 0.5                # every +50% is one ladder step
BROKERAGE_PER_ORDER = 20.0    # your Fyers rate, per order (not per lot)
EXCHANGE_RATE = 0.00035       # NSE charge on premium turnover, about 0.035% (check a contract note)
STAMP_RATE = 0.00003          # stamp duty on the buy value
SLIPPAGE = 0.5             # rupees per unit lost on each side (buy and sell)

MAX_TRADES_PER_SIDE = 6
DAILY_LOSS_LIMIT = 31_200       # rupees NET; no new trades that day once closed losses reach this

# fixed amount per trade (user, 4 Dec 2026) - only used when run_day gets amount > 0
MIN_LOTS = 2                  # the amount must buy at least 2 lots, else the trade is skipped
BOOK_1 = 0.50                 # at +50%: book 50% of the lots, rounded UP
BOOK_2 = 0.40                 # at +100%: book 40% of the lots, rounded DOWN
KEEP_ONE_TRAILING = True      # user agreed 4 Dec: at least 1 lot always stays to trail
ZONE_L1 = 1.5                 # proposal 33 (user, 7 Dec): first level = zone low x 1.5


def zone_high_of(s):
    """Breakout level of the signal (the zone high it closed above; merged setups: the merged high)."""
    for name in ("zone_high", "base_high"):
        v = getattr(s, name, None)
        if v is not None and v == v and v > 0:
            return float(v)
    return None


def zone_low_of(s):
    """Zone low the signal broke out of (basin signals carry it; None if not)."""
    for name in ("base_low", "zone_low"):
        v = getattr(s, name, None)
        if v is not None and v == v and v > 0:
            return float(v)
    return None


def stt_rate(day):
    """STT on option sell value: 0.10% before 1 Apr 2026, 0.15% from then."""
    return 0.0015 if day >= date(2026, 4, 1) else 0.001


def lots_for(entry, amount):
    """Lots to buy: fixed LOTS when amount is 0, else as many as the amount buys."""
    return LOTS if not amount else int(amount // (entry * LOT_SIZE))


@dataclass
class Trade:
    typ: str
    strike: float
    entry_at: pd.Timestamp
    entry: float
    stop: float
    lots: int = LOTS
    pct_ladder: bool = False      # True = book by % of lots (amount mode), False = old 4-lot ladder
    lots_open: int = 0
    steps_hit: int = 0
    events: list = field(default_factory=list)
    exit_at: pd.Timestamp | None = None
    exit_reason: str | None = None
    pnl_points: float = 0.0
    zone_low: float | None = None  # proposal 33: zone-low stop moves when zone_step is set
    zone_high: float | None = None # proposal 39: breakout level, frozen at the breakout
    split_add: int = 0             # proposal 39: lots to add on a retest (0 = no split entry)
    split_band: float = 0.03       # retest = candle low within this share above zone_high, close above it
    split_wait: int = 2            # candles after the breakout candle to wait for the retest
    zone_step: float | None = None # e.g. 0.10 -> second move at L1 x 1.10
    zone_stage: int = 0
    hit100_at: pd.Timestamp | None = None  # proposal 34: first candle that reached +100%
    early_pct: float | None = None  # proposal 35 A: book part at +early_pct (e.g. 0.15)
    early_share: float = 0.5        # share of the lots booked there (rounded up, 1 lot always stays)
    early_done: bool = False
    ladder_base: int = 0            # lots the % ladder is computed on (lots left after the early booking)

    def __post_init__(self):
        self.avg_cost = self.entry                   # average buy price (changes if retest lots are added)
        self.buys = [(self.lots, self.entry)]
        self.initial_stop = self.stop       # remember the first stop (for R and stop %)
        self.lots_open = self.lots
        self.ladder_base = self.lots

    def sell(self, ts, lots, price, why):
        self.events.append((ts, why, lots, round(price, 2)))
        self.pnl_points += lots * (price - self.avg_cost)
        self.lots_open -= lots

    def close_all(self, ts, price, why):
        self.sell(ts, self.lots_open, price, why)
        self.exit_at, self.exit_reason = ts, why

    @property
    def pnl_rs(self):
        return round(self.pnl_points * LOT_SIZE, 2)

    @property
    def costs_rs(self):
        buy_value = sum(n * p for n, p in self.buys) * LOT_SIZE
        sells = [e for e in self.events if e[2] > 0]            # real sell orders only
        sell_value = sum(e[3] * e[2] * LOT_SIZE for e in sells)
        brokerage = BROKERAGE_PER_ORDER * (len(self.buys) + len(sells))   # each buy + each sell
        exchange = (buy_value + sell_value) * EXCHANGE_RATE
        gst = 0.18 * (brokerage + exchange)
        stt = sell_value * stt_rate(self.entry_at.date())
        stamp = buy_value * STAMP_RATE
        slippage = SLIPPAGE * self.lots * LOT_SIZE * 2
        return round(brokerage + exchange + gst + stt + stamp + slippage, 2)

    @property
    def net_rs(self):
        return round(self.pnl_rs - self.costs_rs, 2)


def _book(trade, ts, n, price, why):
    """Sell n lots, but never the last one if KEEP_ONE_TRAILING."""
    if KEEP_ONE_TRAILING:
        n = min(n, trade.lots_open - 1)
    n = min(n, trade.lots_open)
    if n > 0:
        trade.sell(ts, n, price, why)


def _ladder(trade, ts):
    """Apply the exit table for the step just reached."""
    k, e = trade.steps_hit, trade.entry
    target = e * (1 + STEP * k)
    if k == 1:                                         # +50%
        if trade.pct_ladder:
            _book(trade, ts, math.ceil(trade.ladder_base * BOOK_1), target, "+50% book 50%")
        elif e > 75:
            n = min(2, trade.lots_open - 1)
            if n > 0:
                trade.sell(ts, n, target, f"+50% book {n}")
        if e > trade.stop:
            trade.stop = e
            trade.events.append((ts, "stop -> entry", 0, round(e, 2)))
    elif k == 2:                                       # +100%
        if trade.pct_ladder:
            _book(trade, ts, math.floor(trade.ladder_base * BOOK_2), target, "+100% book 40%")
        else:
            n = min(1 if e > 75 else 3, trade.lots_open - 1)
            if n > 0:
                trade.sell(ts, n, target, "+100% book")
        if e * 1.5 > trade.stop:
            trade.stop = e * 1.5
            trade.events.append((ts, "stop -> +50%", 0, round(trade.stop, 2)))
    else:                                              # +150%, +200%, ... step trail
        if e * (1 + STEP * (k - 1)) > trade.stop:
            trade.stop = e * (1 + STEP * (k - 1))
            trade.events.append((ts, f"trail stop -> +{50 * (k - 1)}%", 0, round(trade.stop, 2)))


def _zone_stops(trade, ts, high):
    """Proposal 33: price at zone low x1.5 -> stop to entry; at that level + zone_step -> stop to that level."""
    if trade.zone_step is None or trade.zone_low is None:
        return
    l1 = trade.zone_low * ZONE_L1
    if trade.zone_stage == 0 and high >= l1:
        trade.zone_stage = 1
        if trade.entry > trade.stop:
            trade.stop = trade.entry
            trade.events.append((ts, "zone L1 hit: stop -> entry", 0, round(trade.entry, 2)))
    if trade.zone_stage == 1 and high >= l1 * (1 + trade.zone_step):
        trade.zone_stage = 2
        if l1 > trade.stop:
            trade.stop = l1
            trade.events.append((ts, f"zone L1+{trade.zone_step:.0%} hit: stop -> L1", 0, round(l1, 2)))


def manage_trade(trade, bars, flip_at=None):
    """Walk the candles AFTER entry: stop, ladder, 15:15 exit, opposite-side flip."""
    bars = bars[pd.to_datetime(bars["ts"]) > trade.entry_at]
    for n_after, (_, b) in enumerate(bars.iterrows(), 1):
        ts = pd.Timestamp(b["ts"])
        if ts.time() >= EXIT_TIME:
            trade.close_all(ts, float(b["open"]), "15:15 exit")
            return trade
        if b["low"] <= trade.stop:                     # stop checked FIRST (conservative)
            price = min(trade.stop, float(b["open"]))  # gap below the stop -> filled at the open
            why = "stop" if trade.stop < trade.entry else ("breakeven" if trade.stop == trade.entry else "trail stop")
            trade.close_all(ts, price, why)
            return trade
        if (trade.split_add and trade.zone_high and n_after <= trade.split_wait and trade.steps_hit == 0
                and trade.lots_open == trade.lots and float(b["close"]) > trade.zone_high
                and float(b["low"]) <= trade.zone_high * (1 + trade.split_band)):
            add, px = trade.split_add, float(b["close"])   # proposal 39: retest -> add the second half
            trade.avg_cost = (trade.avg_cost * trade.lots + px * add) / (trade.lots + add)
            trade.buys.append((add, px))
            trade.lots += add
            trade.lots_open += add
            trade.split_add = 0
            trade.events.append((ts, f"retest: add {add}", -add, round(px, 2)))
        _zone_stops(trade, ts, float(b["high"]))
        if trade.early_pct and not trade.early_done and b["high"] >= trade.entry * (1 + trade.early_pct):
            trade.early_done = True                        # proposal 35 A: partial booking, stop unchanged
            px = trade.entry * (1 + trade.early_pct)
            _book(trade, ts, math.ceil(trade.lots * trade.early_share), px,
                  f"+{trade.early_pct:.0%} early book {trade.early_share:.0%}")
            trade.ladder_base = trade.lots_open            # later % bookings use the lots still open
        while b["high"] >= trade.entry * (1 + STEP * (trade.steps_hit + 1)):
            trade.steps_hit += 1
            if trade.steps_hit == 2 and trade.hit100_at is None:
                trade.hit100_at = ts
            _ladder(trade, ts)
        if trade.lots_open == 0:                       # everything booked (only if KEEP_ONE_TRAILING is off)
            trade.exit_at, trade.exit_reason = ts, "all booked"
            return trade
        if flip_at is not None and ts >= flip_at:
            trade.close_all(ts, float(b["close"]), "opposite setup")
            return trade
    last = bars.iloc[-1]
    trade.close_all(pd.Timestamp(last["ts"]), float(last["close"]), "end of data")
    return trade


def run_day(signals, bars_by_typ, max_per_side=MAX_TRADES_PER_SIDE, loss_limit=DAILY_LOSS_LIMIT,
            balance=float("inf"), max_per_day=99, flip="always", amount=0, zone_step=None, day_stop=False,
            early_pct=None, early_share=0.5, merged_keys=None, split_band=None, split_wait=2):
    """signals = [(FbdSignal, typ, strike)], tradeable only. Returns (trades, decisions).
    amount > 0: lots = amount // (entry x lot size) and the % ladder; amount = 0: fixed LOTS."""
    sides = {}
    for s, typ, _ in signals:
        sides.setdefault(s.reclaim_at, set()).add(typ)

    trades, used, decisions = [], [], []

    def make(s_, typ_, strike_, lots_):
        first = lots_ // 2 if split_band is not None and lots_ >= 2 else lots_
        return Trade(typ_, strike_, s_.reclaim_at, s_.entry, s_.stop, first, bool(amount),
                     zone_low=zone_low_of(s_), zone_step=zone_step, early_pct=early_pct, early_share=early_share,
                     zone_high=zone_high_of(s_), split_add=lots_ - first,
                     split_band=split_band if split_band is not None else 0.03, split_wait=split_wait)
    for s, typ, strike in sorted(signals, key=lambda x: x[0].reclaim_at):
        if len(sides[s.reclaim_at]) > 1:
            decisions.append((s, typ, strike, "skipped: CE and PE on same candle"))
            continue
        if merged_keys is not None and any(                     # proposal 37: merged setup failed -> side off
                t.typ == typ and t.exit_reason == "stop" and t.exit_at <= s.reclaim_at
                and (t.typ, float(t.strike), pd.Timestamp(t.entry_at)) in merged_keys for t in trades):
            decisions.append((s, typ, strike, f"skipped: {typ} side off (merged setup failed)"))
            continue
        if day_stop and any(t.hit100_at is not None and t.hit100_at < s.reclaim_at for t in trades):
            decisions.append((s, typ, strike, "skipped: day stop (a trade reached +100%)"))
            continue
        if zone_step is not None:                                    # proposal 33
            zl = zone_low_of(s)
            if zl is not None and s.entry >= zl * ZONE_L1:
                decisions.append((s, typ, strike, "skipped: entry >= zone low x1.5"))
                continue
        lots = lots_for(s.entry, amount)
        if amount and lots < MIN_LOTS:
            decisions.append((s, typ, strike, f"skipped: amount buys < {MIN_LOTS} lots"))
            continue
        closed = sum(t.net_rs for t in trades if t.exit_at <= s.reclaim_at)
        risk = (s.entry - s.stop) * lots * LOT_SIZE              # what this trade loses if stopped
        if loss_limit and -closed + risk > loss_limit:
            decisions.append((s, typ, strike, "skipped: would break daily loss limit"))
            continue
        if s.entry * lots * LOT_SIZE > balance + closed:
            decisions.append((s, typ, strike, "skipped: not enough money"))
            continue
        if len(trades) >= max_per_day:
            decisions.append((s, typ, strike, "skipped: max trades per day"))
            continue
        if sum(1 for t in trades if t.typ == typ) >= max_per_side:
            decisions.append((s, typ, strike, "skipped: max trades per side"))
            continue
        if trades and trades[-1].exit_at > s.reclaim_at:              # a position is open now
            cur, (cs, ctyp, cstrike, clots) = trades[-1], used[-1]
            if cur.typ == typ:
                decisions.append((s, typ, strike, "skipped: position open"))
                continue
            if flip == "never":
                decisions.append((s, typ, strike, "skipped: no flip"))
                continue
            if flip == "losing":
                b = bars_by_typ[(ctyp, cstrike)]
                now = b[pd.to_datetime(b["ts"]) <= s.reclaim_at]["close"].iloc[-1]   # open trade's price now
                if now >= cur.entry:
                    decisions.append((s, typ, strike, "skipped: open trade in profit"))
                    continue
            trades[-1] = manage_trade(make(cs, ctyp, cstrike, clots),
                                      bars_by_typ[(ctyp, cstrike)], flip_at=s.reclaim_at)
        trades.append(manage_trade(make(s, typ, strike, lots),
                                   bars_by_typ[(typ, strike)]))
        used.append((s, typ, strike, lots))
        decisions.append((s, typ, strike, "taken"))
    return trades, decisions