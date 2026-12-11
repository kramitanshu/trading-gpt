# zone_replay.py - run with:  streamlit run zone_replay.py
"""Replay how the basin rules build zones, candle by candle, for one contract and day.
Only candles up to the selected one are used, exactly like the backtest (no look-ahead)."""
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from tgpt.candles.bars import resample
from tgpt.options.download import list_expiries, load_expiry
from tgpt.strategy.basin import basin_track
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START
from tgpt.strategy.basin_v6 import basin_track 
UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]
BG, GRID, UP, DOWN = "#131722", "#2a2e39", "#26a69a", "#ef5350"
st.set_page_config(page_title="TGPT zone replay", layout="wide")


@st.cache_data
def chain_for(expiry):
    return load_expiry(Path("data"), UNDERLYING, expiry)


@st.cache_data
def contract_bars(expiry, typ, strike, tf):
    ch = chain_for(expiry)
    c = ch[(ch["typ"] == typ) & (ch["strike"] == strike)]
    t = pd.to_datetime(c["ts"])
    c = c[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END)].drop_duplicates("ts").sort_values("ts")
    return resample(c[COLS], tf).reset_index(drop=True)


def naive(values):
    return pd.to_datetime(pd.Series(list(values))).dt.tz_localize(None)


# ---------- pick the contract ----------
st.sidebar.title("Zone replay")
expiries = list_expiries(Path("data"), UNDERLYING)
expiry = st.sidebar.selectbox("Expiry", expiries, index=0)
typ = st.sidebar.radio("Side", ["CE", "PE"], horizontal=True)
ch = chain_for(expiry)
strikes = sorted(ch.loc[ch["typ"] == typ, "strike"].unique())
strike = st.sidebar.selectbox("Strike", strikes, index=len(strikes) // 2)
tf = st.sidebar.selectbox("Timeframe (min)", [5, 1, 2, 4])
bars = contract_bars(expiry, typ, float(strike), tf)
days = sorted(bars["date"].unique())
day = st.sidebar.selectbox("Day", days, index=len(days) - 1)
show_future = st.sidebar.checkbox("Show the rest of the day (faded)", value=False)

upto = bars[bars["date"] <= day].reset_index(drop=True)       # history + this day, nothing later
start_rule = st.sidebar.radio("Start rule (proposal 2)", ["off", "wait", "tall"], horizontal=True)
track, sigs, zones = basin_track(upto, tf, start_rule=start_rule)                    # each row only uses earlier candles
day_idx = list(upto.index[upto["date"] == day])

# ---------- step through the day ----------
key = f"pos_{expiry}_{typ}_{strike}_{day}_{tf}"
if key not in st.session_state:
    st.session_state[key] = 0
b1, b2, b3, _ = st.columns([1, 1, 1, 5])
if b1.button("◀ prev"):
    st.session_state[key] = max(0, st.session_state[key] - 1)
if b2.button("next ▶"):
    st.session_state[key] = min(len(day_idx) - 1, st.session_state[key] + 1)
if b3.button("next event ⏭"):
    p = st.session_state[key] + 1
    while p < len(day_idx) - 1 and not track.loc[day_idx[p], "event"]:
        p += 1
    st.session_state[key] = min(p, len(day_idx) - 1)
pos = st.slider("Candle of the day", 0, len(day_idx) - 1, key=key)
k = day_idx[pos]
now = pd.Timestamp(upto.loc[k, "ts"])
row, bar = track.loc[k], upto.loc[k]

# ---------- what happened on this candle ----------
st.markdown(f"### {now:%d %b %Y %H:%M}  —  {row['event'] or 'no change'}")
st.caption(f"candle O {bar['open']}  H {bar['high']}  L {bar['low']}  C {bar['close']}   |   "
           + ("no zone (waiting for the next candle)" if pd.isna(row["zone_high"])
              else f"zone {row['zone_low']:.2f} - {row['zone_high']:.2f}, started {pd.Timestamp(row['zone_start']):%d %b %H:%M}"))

# ---------- chart ----------
prev_day = days[max(0, days.index(day) - 1)]
shown = upto[(upto["date"] >= prev_day) & (upto.index <= k)]
fig = go.Figure()
fig.add_trace(go.Candlestick(x=naive(shown["ts"]), open=shown["open"], high=shown["high"], low=shown["low"],
                             close=shown["close"], increasing_line_color=UP, decreasing_line_color=DOWN,
                             increasing_fillcolor=UP, decreasing_fillcolor=DOWN, name="premium"))
if show_future:
    fut = bars[(bars["date"] == day) & (pd.to_datetime(bars["ts"]) > now)]
    fig.add_trace(go.Candlestick(x=naive(fut["ts"]), open=fut["open"], high=fut["high"], low=fut["low"],
                                 close=fut["close"], increasing_line_color="#4a5a6a",
                                 decreasing_line_color="#4a5a6a", opacity=0.5, name="later"))

for q in zones:                                                # zones already saved at this moment
    if pd.Timestamp(q.end) < now:
        fig.add_shape(type="rect", x0=naive([q.start])[0], x1=naive([q.end])[0] + pd.Timedelta(minutes=tf),
                      y0=q.low, y1=q.high, line=dict(color="rgba(255,213,79,0.7)", width=1),
                      fillcolor="rgba(255,213,79,0.08)", layer="below")

if not pd.isna(row["zone_high"]):                              # the live zone right now
    fig.add_shape(type="rect", x0=naive([row["zone_start"]])[0], x1=naive([now])[0] + pd.Timedelta(minutes=tf),
                  y0=row["zone_low"], y1=row["zone_high"], line=dict(color="#40c4ff", width=2),
                  fillcolor="rgba(64,196,255,0.15)", layer="below")

done = [s for s in sigs if pd.Timestamp(s.at) <= now]          # entries so far
if done:
    fig.add_trace(go.Scatter(x=naive([s.at for s in done]) + pd.Timedelta(minutes=tf), y=[s.entry for s in done],
                             mode="markers", marker=dict(symbol="star", size=14, color="#40c4ff",
                                                         line=dict(width=1, color="white")),
                             text=[f"ENTRY {s.entry} stop {s.stop} zone {s.zone_low}-{s.zone_high}" for s in done],
                             hoverinfo="text", name="entries"))

fig.update_layout(height=700, paper_bgcolor=BG, plot_bgcolor=BG, font=dict(color="#d1d4dc"),
                  margin=dict(l=10, r=10, t=10, b=10), dragmode="pan", showlegend=False,
                  xaxis_rangeslider_visible=False)
fig.update_xaxes(gridcolor=GRID, rangebreaks=[dict(bounds=[15.5, 9.25], pattern="hour"),
                                              dict(bounds=["sat", "mon"])])
fig.update_yaxes(gridcolor=GRID)
st.plotly_chart(fig, use_container_width=True,
                config={"scrollZoom": True,
                        "modeBarButtonsToAdd": ["drawrect", "drawline", "drawopenpath", "eraseshape"]})

# ---------- event log of the day so far ----------
log = track.loc[day_idx[:pos + 1]]
log = log[log["event"] != ""][["ts", "event", "zone_low", "zone_high"]].copy()
log["ts"] = pd.to_datetime(log["ts"]).dt.strftime("%H:%M")
st.dataframe(log.iloc[::-1], hide_index=True, height=260)