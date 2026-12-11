from datetime import date
from math import erf, exp, log, sqrt

import numpy as np
import pandas as pd

from tgpt.candles.synthetic import make_minutes
from tgpt.fyers.history import HistoryClient
from tgpt.fyers.ratelimit import RateLimiter
from tgpt.options.download import candles_frame, choose_strikes, download_options, list_expiries, load_expiry
from tgpt.options.strangle import OptionCosts, index_context, simulate, summarize
from tgpt.options.symbols import parse, strike_step


def test_parse_monthly_and_weekly():
    m = parse("NSE:NIFTY25MAR23000CE")
    assert (m.name, m.strike, m.typ, m.weekly) == ("NIFTY", 23000, "CE", False)
    w = parse("NSE:NIFTY2611325500PE")
    assert (w.name, w.strike, w.typ, w.weekly) == ("NIFTY", 25500, "PE", True)
    b = parse("NSE:BANKNIFTY24O1652000CE")
    assert (b.name, b.strike, b.weekly) == ("BANKNIFTY", 52000, True)
    assert parse("NSE:NIFTY25MARFUT") is None
    assert strike_step([25000, 25050, 25100, 25200]) == 50


def test_choose_strikes_window():
    syms = [f"NSE:NIFTY25MAR{k}{t}" for k in range(22000, 24001, 50) for t in ("CE", "PE")]
    chosen = {parse(s).strike for s in choose_strikes(syms, 23000, 23100, 2)}
    assert min(chosen) == 22900 and max(chosen) == 23200


def test_candles_frame_columns():
    resp = {"s": "ok", "columns": ["timestamp", "open", "high", "low", "close", "volume", "open_interest", "iv",
                                   "delta", "gamma", "theta", "vega"],
            "candles": [[1735700100, 10, 12, 9, 11, 100, 5000, 14.2, 0.3, 0.01, -2, 1.1]]}
    df = candles_frame(resp)
    assert list(df.columns)[:6] == ["open", "high", "low", "close", "volume", "oi"] and df["iv"].iloc[0] > 14
    assert str(df["ts"].dt.tz) == "Asia/Kolkata"


def _ncdf(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


def _bs(s, k, t, vol, typ):
    if t <= 0:
        return max(0.0, s - k) if typ == "CE" else max(0.0, k - s)
    d1 = (log(s / k) + 0.5 * vol * vol * t) / (vol * sqrt(t))
    d2 = d1 - vol * sqrt(t)
    return s * _ncdf(d1) - k * _ncdf(d2) if typ == "CE" else k * _ncdf(-d2) - s * _ncdf(-d1)


class FakeFyers:
    """Expired-options API on top of synthetic Black-Scholes premiums."""

    def __init__(self, spot: pd.DataFrame, expiry: date, strikes, vol: float = 0.14):
        self.spot, self.expiry, self.strikes, self.vol = spot, expiry, strikes, vol
        self.calls = []

    def expiry_dates(self, data):
        self.calls.append("expiry_dates")
        return {"s": "ok", "code": 200, "data": {"expiry_dates": {"options": [self.expiry.isoformat()]}}}

    def history_underlying_symbols(self, data):
        self.calls.append("contracts")
        opts = [f"NSE:NIFTY{self.expiry:%y}{self.expiry:%b}".upper() + f"{k}{t}" for k in self.strikes for t in ("CE", "PE")]
        return {"s": "ok", "code": 200, "data": {"contracts": {"options": opts, "futures": []}}}

    def fno_historical_data(self, data):
        self.calls.append("fno")
        o = parse(data["symbol"])
        sp = self.spot[(pd.to_datetime(self.spot["ts"]).dt.date >= date.fromisoformat(data["range_from"]))
                       & (pd.to_datetime(self.spot["ts"]).dt.date <= date.fromisoformat(data["range_to"]))]
        exp_ts = pd.Timestamp(f"{self.expiry} 15:30", tz="Asia/Kolkata")
        rows = []
        for ts, h, l, c in zip(sp["ts"], sp["high"], sp["low"], sp["close"]):
            t = max((exp_ts - ts).total_seconds() / (365 * 24 * 3600), 0)
            prices = [_bs(x, o.strike, t, self.vol, o.typ) for x in (h, l, c)]
            rows.append([int(ts.timestamp()), prices[2], max(prices), min(prices), prices[2], 100, 1000, 14.0,
                         0.1, 0.01, -1.0, 0.5])
        return {"s": "ok", "columns": ["timestamp", "open", "high", "low", "close", "volume", "open_interest", "iv",
                                       "delta", "gamma", "theta", "vega"], "candles": rows}


def test_download_and_strangle_end_to_end(tmp_path):
    spot = make_minutes(8, start="2025-03-17", price=23000, seed=5, index=True)  # Mon 17 .. Wed 26 Mar 2025
    expiry = date(2025, 3, 26)
    fake = FakeFyers(spot, expiry, range(22000, 24001, 50))
    clock = [0.0]
    lim = RateLimiter(1000, 100000, clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    client = HistoryClient(fake, lim, sleep=lambda s: None)
    summ = download_options(client, tmp_path, "NSE:NIFTY50-INDEX", spot, date(2025, 3, 1), date(2025, 3, 31),
                            days_before=3, strikes_each_side=4, progress=lambda *_: None)
    assert summ.expiries == 1 and summ.fetched == summ.contracts > 0
    n_fno = fake.calls.count("fno")
    again = download_options(client, tmp_path, "NSE:NIFTY50-INDEX", spot, date(2025, 3, 1), date(2025, 3, 31),
                             days_before=3, strikes_each_side=4, progress=lambda *_: None)
    assert again.skipped == summ.contracts and fake.calls.count("fno") == n_fno  # resumable

    exps = list_expiries(tmp_path, "NSE:NIFTY50-INDEX")
    chain = load_expiry(tmp_path, "NSE:NIFTY50-INDEX", exps[0])
    assert {"strike", "typ", "iv", "oi"} <= set(chain.columns)
    vix = make_minutes(8, start="2025-03-17", price=14, seed=6, index=True)
    ctx = index_context(spot, vix)
    tr = simulate(chain, spot, exps[0], ctx, ("13:00", "14:00"), target=10, take_profit=3)
    assert not tr.empty and set(tr["dte"]) <= {0, 1, 2}
    assert (tr["ce_strike"] > tr["spot"]).all() and (tr["pe_strike"] < tr["spot"]).all()
    assert np.isclose(tr["net_pts"], tr["gross_pts"] - tr["charges_pts"]).all()
    assert "nearest_level_sigmas" in tr and tr["vix"].notna().all()
    s = summarize(tr, ["entry", "dte"])
    assert {"hit_2x_pct", "avg_net_pts", "total_net_rs_per_lot"} <= set(s.columns)


def test_option_costs_reasonable():
    c = OptionCosts(lot_size=75, slippage_points=0.25)
    pts = c.round_trip_points(10, 20)
    # Rs 40 brokerage on a 75-lot is ~0.53 pts + GST + slippage 0.5 -> a bit over 1 point per leg
    assert 1.0 < pts < 2.0


def test_bad_contract_is_skipped_not_fatal(tmp_path):
    spot = make_minutes(8, start="2025-03-17", price=23000, seed=5, index=True)
    fake = FakeFyers(spot, date(2025, 3, 26), range(22000, 24001, 50))
    real = fake.fno_historical_data

    def flaky(data):
        if data["symbol"].endswith("23000PE"):
            return {"s": "error", "code": -99, "message": "Bad request"}
        return real(data)

    fake.fno_historical_data = flaky
    client = HistoryClient(fake, RateLimiter(1000, 100000), sleep=lambda s: None)
    s = download_options(client, tmp_path, "NSE:NIFTY50-INDEX", spot, date(2025, 3, 1), date(2025, 3, 31),
                         days_before=3, strikes_each_side=4, progress=lambda *_: None)
    assert len(s.failed) == 1 and s.fetched == s.contracts - 1
