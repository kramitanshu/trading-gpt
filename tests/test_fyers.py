from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from tgpt.fyers.checks import check_intraday, clean_intraday
from tgpt.fyers.download import download_history
from tgpt.fyers.history import (AuthError, FyersError, HistoryClient, RateLimited, candles_to_frame, date_chunks,
                                max_days_for)
from tgpt.fyers.ratelimit import DailyLimitReached, RateLimiter
from tgpt.fyers.store import CandleStore

IST = ZoneInfo("Asia/Kolkata")


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def epoch(y, m, d, hh, mm):
    return int(datetime(y, m, d, hh, mm, tzinfo=IST).timestamp())


# ---------- rate limiter ----------

def test_limiter_respects_per_second_and_minute():
    clk = FakeClock()
    lim = RateLimiter(per_second=5, per_minute=50, clock=clk, sleep=clk.sleep)
    times = []
    for _ in range(120):
        lim.acquire()
        times.append(clk.t)
    for i in range(len(times)):
        assert sum(1 for t in times if times[i] <= t < times[i] + 1) <= 5
        assert sum(1 for t in times if times[i] <= t < times[i] + 60) <= 50


def test_limiter_daily_budget():
    clk = FakeClock()
    lim = RateLimiter(100, 1000, per_day=3, clock=clk, sleep=clk.sleep)
    for _ in range(3):
        lim.acquire()
    with pytest.raises(DailyLimitReached):
        lim.acquire()


# ---------- chunking ----------

def test_date_chunks_cover_range_without_overlap():
    chunks = date_chunks(date(2021, 1, 1), date(2025, 12, 31), max_days_for("1"))
    assert chunks[0][0] == date(2021, 1, 1) and chunks[-1][1] == date(2025, 12, 31)
    for (a, b), (c, _) in zip(chunks, chunks[1:]):
        assert (c - b).days == 1
    assert all((b - a).days <= 99 for a, b in chunks)
    assert len(chunks) == 19


def test_date_chunks_daily_and_empty():
    assert len(date_chunks(date(2020, 1, 1), date(2024, 12, 31), max_days_for("D"))) == 5
    assert date_chunks(date(2024, 1, 2), date(2024, 1, 1), 100) == []


# ---------- frame conversion ----------

def test_candles_to_frame_ist_and_dedupe():
    ts = epoch(2025, 1, 6, 9, 15)
    df = candles_to_frame([[ts + 60, 2, 3, 1, 2, 10], [ts, 1, 2, 1, 2, 5], [ts, 1, 2, 1, 2, 5]])
    assert len(df) == 2
    assert str(df["ts"].dt.tz) == "Asia/Kolkata"
    assert df["ts"].iloc[0].hour == 9 and df["ts"].iloc[0].minute == 15


def test_candles_to_frame_empty_and_oi():
    assert candles_to_frame([]).empty
    df = candles_to_frame([[epoch(2025, 1, 6, 9, 15), 1, 2, 1, 2, 5, 999]], with_oi=True)
    assert df["oi"].iloc[0] == 999


# ---------- history client ----------

class FakeFyers:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def history(self, data):
        self.calls.append(data)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make_client(responses):
    clk = FakeClock()
    return HistoryClient(FakeFyers(responses), RateLimiter(100, 1000, clock=clk, sleep=clk.sleep), sleep=clk.sleep)


def test_fetch_ok_and_payload():
    c = make_client([{"s": "ok", "candles": [[1, 1, 1, 1, 1, 1]]}])
    assert c.fetch_chunk("NSE:SBIN-EQ", "1", date(2025, 1, 1), date(2025, 2, 1), with_oi=True) == [[1, 1, 1, 1, 1, 1]]
    call = c.fyers.calls[0]
    assert call["range_from"] == "2025-01-01" and call["date_format"] == "1" and call["oi_flag"] == "1"


def test_fetch_no_data():
    assert make_client([{"s": "no_data", "candles": [], "nextTime": 1}]).fetch_chunk("X", "1", date(2025, 1, 1), date(2025, 1, 2)) == []


def test_fetch_retries_network_then_ok():
    c = make_client([ConnectionError("boom"), {"s": "ok", "candles": []}])
    assert c.fetch_chunk("X", "1", date(2025, 1, 1), date(2025, 1, 2)) == []


def test_rate_limit_once_retries_twice_stops():
    c = make_client([{"s": "error", "code": 429, "message": "request limit reached"}, {"s": "ok", "candles": []}])
    assert c.fetch_chunk("X", "1", date(2025, 1, 1), date(2025, 1, 2)) == []
    c2 = make_client([{"s": "error", "code": 429, "message": "x"}] * 2)
    with pytest.raises(RateLimited):
        c2.fetch_chunk("X", "1", date(2025, 1, 1), date(2025, 1, 2))


def test_auth_and_other_errors():
    with pytest.raises(AuthError):
        make_client([{"s": "error", "code": -16, "message": "Could not authenticate the user"}]).fetch_chunk(
            "X", "1", date(2025, 1, 1), date(2025, 1, 2))
    with pytest.raises(FyersError):
        make_client([{"s": "error", "code": -300, "message": "Invalid symbol"}]).fetch_chunk(
            "X", "1", date(2025, 1, 1), date(2025, 1, 2))


# ---------- store + orchestration ----------

def test_download_resumes_and_skips(tmp_path):
    store = CandleStore(tmp_path)
    today = date(2025, 12, 1)

    class Always:
        def __init__(self):
            self.n = 0

        def history(self, data):
            self.n += 1
            ts = int(datetime.fromisoformat(data["range_from"] + "T09:15:00+05:30").timestamp())
            return {"s": "ok", "candles": [[ts, 1, 2, 1, 2, 10]]}

    clk = FakeClock()
    fy = Always()
    client = HistoryClient(fy, RateLimiter(100, 1000, clock=clk, sleep=clk.sleep), sleep=clk.sleep)
    s1 = download_history(client, store, ["NSE:A-EQ", "NSE:B-EQ"], "1", date(2025, 1, 1), today, today,
                          workers=3, progress=lambda *_: None)
    assert s1.fetched == s1.planned == 8 and not s1.errors
    # second run: everything finished before today is skipped; the chunk ending today is refetched
    s2 = download_history(client, store, ["NSE:A-EQ", "NSE:B-EQ"], "1", date(2025, 1, 1), today, today,
                          progress=lambda *_: None)
    assert s2.skipped == 6 and s2.fetched == 2
    df = store.load("NSE:A-EQ", "1")
    assert len(df) == 4 and df["ts"].is_monotonic_increasing


def test_download_stops_on_auth_error(tmp_path):
    class Bad:
        def history(self, data):
            return {"s": "error", "code": -16, "message": "token expired"}

    clk = FakeClock()
    client = HistoryClient(Bad(), RateLimiter(100, 1000, clock=clk, sleep=clk.sleep), sleep=clk.sleep)
    s = download_history(client, CandleStore(tmp_path), ["NSE:A-EQ"], "1", date(2025, 1, 1), date(2025, 6, 1),
                         date(2025, 6, 2), workers=1, progress=lambda *_: None)
    assert s.stopped_early and s.fetched == 0


# ---------- quality checks ----------

def test_quality_checks_find_problems():
    base = pd.Timestamp("2025-01-06 09:15", tz=IST)  # Monday
    ts = list(pd.date_range(base, periods=375, freq="min"))  # full day
    ts += list(pd.date_range(base + pd.Timedelta(days=2), periods=100, freq="min"))  # Wed short day, Tue missing
    df = pd.DataFrame({"ts": ts, "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 1.0})
    df.loc[5, "high"] = 8.0          # bad OHLC
    df.loc[6, "close"] = -1.0        # non-positive
    df = pd.concat([df, df.iloc[[0]]])  # duplicate
    rep = check_intraday(df, 1)
    assert rep.duplicates == 1 and rep.bad_ohlc >= 1 and rep.non_positive_prices == 1
    assert rep.trading_days == 2 and "2025-01-08" in rep.short_days and rep.missing_weekdays == ["2025-01-07"]
    assert not rep.ok() and rep.status() == "FIX"


def _day(start: str, periods: int) -> list:
    return list(pd.date_range(pd.Timestamp(start, tz=IST), periods=periods, freq="min"))


def test_status_levels_and_cleaning():
    ts = []
    for d in ["2025-01-06", "2025-01-07", "2025-01-08"]:  # Mon-Wed full sessions
        ts += _day(f"{d} 09:15", 375)
    ts += _day("2025-01-09 18:15", 60)   # Thu evening Muhurat-style session only (off-hours)
    ts += _day("2025-01-11 09:15", 105)  # Saturday DR drill (short) -> dropped
    ts += _day("2025-02-01 09:15", 375)  # Saturday Budget day (full session) -> kept
    df = pd.DataFrame({"ts": ts, "open": 1000.0, "high": 1001.0, "low": 999.0, "close": 1000.5, "volume": 1.0})
    df.loc[3, "close"] = 1001.4          # 0.04% above high: auction-style mismatch -> widen
    df.loc[10, "open"] = 1030.0          # 3% above high: vendor glitch -> clamp

    rep = check_intraday(df, 1)
    assert rep.bad_ohlc == 2 and rep.weekend_rows == 480 and rep.outside_session == 60
    assert rep.status() == "FIX"  # 2 in ~1.9k rows is above 0.01%; in 463k rows it would be WARN

    clean, st = clean_intraday(df, 1)
    assert st.ohlc_widened == 1 and st.ohlc_clamped == 1 and st.dropped_outside_session == 60
    assert st.dropped_special_days == ["2025-01-11"] and st.kept_weekend_sessions == ["2025-02-01"]
    assert st.rows_out == 4 * 375
    assert clean.loc[3, "high"] == 1001.4                                # widened
    assert clean.loc[10, "open"] == 1001.0 and clean.loc[10, "high"] == 1001.0  # clamped, no fake spike
    assert check_intraday(clean, 1).status() == "OK"


def test_warn_for_rare_glitches():
    ts = []
    for d in pd.bdate_range("2025-01-06", periods=30):
        ts += _day(f"{d.date()} 09:15", 375)
    df = pd.DataFrame({"ts": ts, "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 1.0})
    df.loc[100, "low"] = 10.8  # low above open: 1 in 11,250 rows (< 0.01%)
    assert check_intraday(df, 1).status() == "WARN"
