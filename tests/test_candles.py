import numpy as np
import pandas as pd
import pytest

from tgpt.candles.backtest import Costs, run, summarize
from tgpt.candles.bars import resample
from tgpt.candles.build import BuildConfig, build_symbol
from tgpt.candles.features import CANDLE_FEATURES
from tgpt.candles.labels import triple_barrier
from tgpt.candles.setups import SETUPS
from tgpt.candles.structure import STRUCT_FEATURES, structure_labels
from tgpt.candles.split import make_split
from tgpt.candles.synthetic import make_minutes
from tgpt.candles.tokenizer import VOCAB, CandleTokenizer

CFG = BuildConfig(timeframe=5, barrier_atr=1.5, horizon=12)


def test_resample_5min_session_aligned():
    m = make_minutes(2, seed=1)
    b = resample(m, 5)
    assert len(b) == 2 * 75
    first = b.iloc[0]
    chunk = m.iloc[:5]
    assert first["open"] == chunk["open"].iloc[0] and first["close"] == chunk["close"].iloc[-1]
    assert first["high"] == chunk["high"].max() and first["low"] == chunk["low"].min()
    assert pd.Timestamp(first["ts"]).strftime("%H:%M") == "09:15" and first["n_minutes"] == 5


def test_no_lookahead_in_features_and_setups():
    """Changing the future must not change anything known at bar t."""
    m = make_minutes(30, seed=3)
    vix = make_minutes(30, seed=8, price=14, index=True)
    t = 1500  # some bar in the middle of day 21
    cut_minute = (t + 1) * 5  # first minute after bar t closes
    m2 = m.copy()
    rng = np.random.default_rng(9)
    noise = rng.normal(1, 0.05, len(m2) - cut_minute)
    for col in ("open", "high", "low", "close"):
        m2.loc[cut_minute:, col] *= noise
    m2.loc[cut_minute:, "high"] = m2.loc[cut_minute:, ["open", "high", "low", "close"]].max(axis=1)
    m2.loc[cut_minute:, "low"] = m2.loc[cut_minute:, ["open", "high", "low", "close"]].min(axis=1)
    m2.loc[cut_minute:, "volume"] *= 3
    vix_future_changed = vix.copy()
    vix_future_changed.loc[cut_minute:, ["open", "high", "low", "close"]] *= 1.5
    changed = build_symbol(m2, "NSE_X-EQ", CFG, vix)
    base = build_symbol(m, "NSE_X-EQ", CFG, vix_future_changed)
    cols = CANDLE_FEATURES + STRUCT_FEATURES + list(SETUPS) + ["atr"]
    pd.testing.assert_frame_equal(base.loc[:t, cols], changed.loc[:t, cols])
    # ...while labels (which look ahead by design) do change
    assert not base.loc[t - 5:t, "long_ret"].equals(changed.loc[t - 5:t, "long_ret"])


def _bars(rows):
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df["date"] = [r for r in ["d1"] * len(df)]
    df["atr"] = 1.0
    return df


def test_triple_barrier_cases():
    # entry is next bar's open = 100, barriers 101.5 / 98.5
    up = _bars([(100, 100, 100, 100), (100, 100.5, 99.5, 100), (100, 101.6, 99.9, 101.5), (101, 101, 101, 101)])
    lab = triple_barrier(up, 1.5, 5)
    assert lab["label"].iloc[0] == 1 and abs(lab["long_ret"].iloc[0] - 0.015) < 1e-6
    assert abs(lab["short_ret"].iloc[0] + 0.015) < 1e-6
    dn = _bars([(100, 100, 100, 100), (100, 100.2, 98.4, 99), (99, 99, 99, 99)])
    assert triple_barrier(dn, 1.5, 5)["label"].iloc[0] == 2
    both = _bars([(100, 100, 100, 100), (100, 102, 98, 100)])
    r = triple_barrier(both, 1.5, 5).iloc[0]
    assert r["label"] == 0 and r["long_ret"] < 0 and r["short_ret"] < 0  # conservative: stopped out
    flat = _bars([(100, 100, 100, 100), (100, 100.5, 99.5, 100.2), (100.2, 100.4, 99.9, 100.3)])
    r = triple_barrier(flat, 1.5, 5).iloc[0]
    assert r["label"] == 0 and abs(r["long_ret"] - 0.003) < 1e-6  # time-out at last close
    assert triple_barrier(flat, 1.5, 5)["label"].iloc[-1] == -1  # last bar of day: no trade


def test_labels_never_cross_days():
    df = _bars([(100, 100, 100, 100), (100, 100, 100, 100), (100, 200, 1, 100)])
    df["date"] = ["d1", "d1", "d2"]
    lab = triple_barrier(df, 1.5, 5)
    assert lab["label"].iloc[0] == 0 and lab["label"].iloc[1] == -1


def test_split_is_by_whole_days_in_order():
    days = pd.bdate_range("2024-01-01", periods=100).date
    s = make_split(days)
    assigned = s.assign(pd.Series(pd.to_datetime(days)))
    assert (assigned == "train").sum() == 50 and (assigned == "val").sum() == 30 and (assigned == "test").sum() == 20
    order = assigned.map({"train": 0, "val": 1, "test": 2}).to_numpy()
    assert (np.diff(order) >= 0).all()


def test_tokenizer_range_and_roundtrip():
    df = build_symbol(make_minutes(20, seed=2), "NSE_Y-EQ", CFG)
    tok = CandleTokenizer.fit(df)
    ids = tok.encode(df)
    assert ids.min() >= 0 and ids.max() < VOCAB and (ids[:2] == 0).any()
    assert CandleTokenizer.from_json(tok.to_json()) == tok
    assert "move" in tok.describe(int(ids[-1]))


def test_costs_and_backtest_one_position_per_symbol():
    c = Costs()
    assert 8 < c.round_trip_fraction() * 1e4 < 13  # roughly 10 bps on Rs 1L
    n = 30
    sig = np.zeros(n, dtype=int)
    sig[[0, 2, 20]] = 1
    lr = np.full(n, 0.01, dtype="float32")
    ts = pd.date_range("2024-01-01 09:15", periods=n, freq="5min", tz="Asia/Kolkata").as_unit("ns").asi8
    trades = run(sig, lr, -lr, np.zeros(n, dtype=int), ts, np.ones(n, dtype=int), horizon=12, costs=c)
    assert len(trades) == 2  # signal at 2 ignored: position from 0 still open
    s = summarize(trades, c)
    assert s["trades"] == 2 and s["avg_net_bps"] == pytest.approx(100 - c.round_trip_fraction() * 1e4, abs=0.01)
    no_trade = run(sig, lr, -lr, np.zeros(n, dtype=int), ts, np.zeros(n, dtype=int), 12, c)
    assert no_trade.empty  # indices are not tradable


def _day_frame(rows, pdh=110.0, pdl=90.0):
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df["date"] = "d2"
    df["atr"] = 1.0
    df["pdh"], df["pdl"] = pdh, pdl
    df["orh"], df["orl"] = np.nan, np.nan
    return df


def test_break_labels_rest_of_day():
    df = _day_frame([(100, 101, 99, 100), (100, 105, 99, 104), (104, 111, 103, 110), (110, 110, 109, 109)])
    lab = structure_labels(df, horizon=6)
    assert list(lab["brk_hi"]) == [1, 1, -1, -1]  # broken in bar 2; afterwards already broken; last bar: no next
    assert list(lab["brk_lo"][:3]) == [0, 0, 0]


def test_level_event_continue_and_reject():
    # first approach of PDH (110) at bar 1 (high 109.8 >= 110 - 0.3); close 109.5
    cont = _day_frame([(100, 101, 99, 100), (100, 109.8, 99, 109.5), (109.5, 112.5, 109, 112), (112, 113, 111, 112)])
    lab = structure_labels(cont, horizon=6)
    assert lab["ev_side"].iloc[1] == 1 and lab["ev_label"].iloc[1] == 1  # reached 109.5 + 2.5 = 112
    assert (lab["ev_side"].iloc[[0, 2, 3]] == 0).all()  # only the FIRST approach counts
    assert lab["ev_cont_ret"].iloc[1] > 0 > lab["ev_rej_ret"].iloc[1]
    rej = _day_frame([(100, 101, 99, 100), (100, 109.8, 99, 109.5), (109.5, 109.6, 106.5, 107), (107, 107, 106, 106)])
    assert structure_labels(rej, horizon=6)["ev_label"].iloc[1] == 2
    # PDL approach, then nothing happens -> chop
    chop = _day_frame([(100, 101, 99, 100), (100, 100, 90.2, 91), (91, 91.5, 90.5, 91), (91, 91.4, 90.6, 91)])
    lab = structure_labels(chop, horizon=6)
    assert lab["ev_side"].iloc[1] == -1 and lab["ev_label"].iloc[1] == 0
