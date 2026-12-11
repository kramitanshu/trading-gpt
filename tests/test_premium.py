import numpy as np
import pandas as pd

from tgpt.options.premium import PremiumRules, detect, five_min, level_strikes, simulate_contract, summarize
from tgpt.options.strangle import OptionCosts


def minutes_from_5min(bars, date="2025-03-20"):
    rows = []
    t0 = pd.Timestamp(f"{date} 09:15", tz="Asia/Kolkata")
    for i, (o, h, l, c) in enumerate(bars):
        path = [o, l, h, c] if c >= o else [o, h, l, c]
        pts = np.interp(np.linspace(0, 3, 6), [0, 1, 2, 3], path)
        for m in range(5):
            a, b = pts[m], pts[m + 1]
            rows.append({"ts": t0 + pd.Timedelta(minutes=5 * i + m), "open": a, "high": max(a, b),
                         "low": min(a, b), "close": b, "volume": 1.0})
    return pd.DataFrame(rows)


FLAT = [(50, 51, 49, 50)] * 6
RULES = PremiumRules(first_entry="09:15")
NOCOST = OptionCosts(slippage_points=0, brokerage_per_order=0, stt_sell_pct=0, exchange_txn_pct=0,
                     sebi_per_crore=0, stamp_buy_pct=0)


def test_false_breakdown_trade_with_trailing_stop():
    bars = FLAT + [(50, 50, 46, 47), (47, 51, 46.5, 50.5), (50.5, 56, 50, 55), (55, 61, 54, 60), (60, 61, 57, 58),
                   (58, 58, 50, 51)] + [(51, 52, 50, 51)] * 60
    m1 = minutes_from_5min(bars)
    sig = detect(five_min(m1))
    assert list(sig["setup"]) == ["false_breakdown"] and sig["bar"].iloc[0] == 7
    tr = simulate_contract(m1, RULES, NOCOST)
    t = tr.iloc[0]
    assert t["entry_ts"].strftime("%H:%M") == "09:55" and t["entry"] == 50.5   # next candle's open
    assert t["initial_stop"] < 47                                              # below the setup low
    assert t["exit_reason"] == "trailing stop" and abs(t["exit"] - (57.4 - 0.05)) < 0.2  # trailed to a 5-min low
    assert t["r_multiple"] > 1


def test_elimination_and_merge():
    bars = FLAT + [(50, 50.5, 47, 47.5), (47.5, 48, 45.5, 46), (46, 52, 45.8, 51.5)] + [(51.5, 53, 51, 52.5)] * 60
    sig = detect(five_min(minutes_from_5min(bars)))
    assert len(sig) == 1 and "elimination" in sig["setup"].iloc[0]
    # a green candle that does NOT get back above the red candles' opens is not an elimination
    weak = FLAT + [(50, 50.5, 47, 47.5), (47.5, 48, 45.5, 46), (46, 47.6, 45.8, 47.2)] + [(47, 48, 46.5, 47.5)] * 60
    assert "elimination" not in "".join(detect(five_min(minutes_from_5min(weak)))["setup"])


def test_stop_loss_and_time_exit():
    stopped = FLAT + [(50, 50, 46, 47), (47, 51, 46.5, 50.5), (50.5, 50.6, 40, 41)] + [(41, 42, 40, 41)] * 60
    t = simulate_contract(minutes_from_5min(stopped), RULES, NOCOST).iloc[0]
    assert t["exit_reason"] == "stop" and t["exit"] < t["entry"] and -1.3 < t["r_multiple"] < -0.9
    late = FLAT + [(50, 50, 46, 47), (47, 51, 46.5, 50.5)] + [(50.5 + i * 0.01, 51 + i * 0.01, 50.4 + i * 0.01,
                                                                50.9 + i * 0.01) for i in range(80)]
    t2 = simulate_contract(minutes_from_5min(late), PremiumRules(first_entry="09:15", exit_time="10:30"), NOCOST).iloc[0]
    assert t2["exit_reason"] == "time" and t2["exit_ts"].strftime("%H:%M") == "10:30"


def test_detection_has_no_lookahead():
    base = FLAT + [(50, 50, 46, 47), (47, 51, 46.5, 50.5)] + [(51, 52, 50, 51)] * 20
    changed = base[:9] + [(51, 90, 10, 20)] * 20
    a = detect(five_min(minutes_from_5min(base)))
    b = detect(five_min(minutes_from_5min(changed)))
    assert a[a["bar"] <= 8].equals(b[b["bar"] <= 8])


def test_level_strikes_and_summary():
    spot = pd.DataFrame({"ts": pd.to_datetime(["2025-03-19 10:00", "2025-03-19 11:00", "2025-03-20 10:00"]).tz_localize("Asia/Kolkata"),
                         "high": [23110, 23240, 23000], "low": [22900, 22960, 22950]})
    picks = level_strikes(spot, {"CE": [23100, 23200, 23250, 23300], "PE": [22900, 22950, 23000]}, offsets=(0, 1))
    ce = picks[picks["typ"] == "CE"]["strike"].tolist()
    pe = picks[picks["typ"] == "PE"]["strike"].tolist()
    assert ce == [23250, 23300] and pe == [22900]  # PE one step lower (22850) isn't available
    tr = pd.DataFrame({"g": ["a", "a"], "net_pts": [5.0, -2.0], "r_multiple": [1.0, -1.0], "risk_pts": [5, 2],
                       "net_rupees_per_lot": [375.0, -150.0]})
    s = summarize(tr, ["g"])
    assert s.loc["a", "trades"] == 2 and s.loc["a", "win_pct"] == 50.0
