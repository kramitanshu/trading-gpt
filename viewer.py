# viewer.py - run with:  streamlit run viewer.py
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from tgpt.candles.bars import resample
from tgpt.fyers.store import CandleStore
from tgpt.options.download import list_expiries, load_expiry
from tgpt.strategy.day_setup import day_setup
from tgpt.strategy.premium_zones import contract_day, remembered_zones
from tgpt.strategy.spot_levels import opening_range, yesterday_levels
from tgpt.strategy.triggers import find_fbds, tradeable

UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]
BG, GRID, UP, DOWN = "#131722", "#2a2e39", "#26a69a", "#ef5350"
st.set_page_config(page_title="TGPT terminal", layout="wide")


# ---------- data (loaded once, then cached) ----------
@st.cache_data
def load_spot_vix():
    store = CandleStore("data")
    return store.load_clean(UNDERLYING, "1"), store.load_clean("NSE:INDIAVIX-INDEX", "1")


@st.cache_data
def load_chain(expiry):
    return load_expiry(Path("data"), UNDERLYING, expiry)


@st.cache_data
def load_results(tf, name):
    path = Path("results") / f"tf_{tf}" / name
    return pd.read_csv(path) if path.exists() else pd.DataFrame()


def chain_table(chain, d):
    """Option chain for the day: one row per strike, CE and PE day open -> close."""
    ts = pd.to_datetime(chain["ts"])
    day = chain[ts.dt.date == d].sort_values("ts")
    g = day.groupby(["strike", "typ"])
    t = pd.DataFrame({"open": g["open"].first(), "close": g["close"].last()}).reset_index()
    t["chg%"] = (100 * (t["close"] / t["open"] - 1)).round(1)
    wide = t.pivot(index="strike", columns="typ", values=["close", "chg%"])
    wide.columns = [f"{typ} {col}" for col, typ in wide.columns]
    cols = [c for c in ["CE close", "CE chg%", "PE close", "PE chg%"] if c in wide.columns]
    return wide[cols].reset_index().sort_values("strike")


# ---------- chart helpers ----------
def add_candles(fig, bars, row):
    fig.add_trace(go.Candlestick(x=bars["ts"], open=bars["open"], high=bars["high"], low=bars["low"],
                                 close=bars["close"], increasing_line_color=UP, decreasing_line_color=DOWN,
                                 increasing_fillcolor=UP, decreasing_fillcolor=DOWN), row=row, col=1)


def add_band(fig, x0, x1, lo, hi, row, color, opacity=0.15):
    fig.add_shape(type="rect", x0=x0, x1=x1, y0=lo, y1=hi, line_width=0,
                  fillcolor=color, opacity=opacity, row=row, col=1)


def add_markers(fig, x, y, symbol, color, text, size=12):
    if len(x):
        fig.add_trace(go.Scatter(x=x, y=y, mode="markers", text=text, hoverinfo="text",
                                 marker=dict(symbol=symbol, size=size, color=color,
                                             line=dict(width=1, color="white"))), row=2, col=1)


# ---------- sidebar ----------
spot, vix = load_spot_vix()
st.sidebar.title("TGPT terminal")
d = st.sidebar.date_input("Day", date(2026, 11, 20))
tf = st.sidebar.selectbox("Timeframe (min)", [1, 2, 4, 5], index=3)
show_zones = st.sidebar.checkbox("Zones (today)", value=True)
show_old = st.sidebar.checkbox("Zones (earlier days)", value=False)
show_signals = st.sidebar.checkbox("FBD signals", value=True)

expiries = list_expiries(Path("data"), UNDERLYING)
expiry = next((e for e in expiries if e >= d.isoformat()), None)
if expiry is None:
    st.error("No option data for this day.")
    st.stop()
try:
    setup = day_setup(spot, vix, d)
except ValueError:
    st.error("No market data for this day (holiday or weekend?).")
    st.stop()
chain = load_chain(expiry)
st.sidebar.caption(f"Expiry {expiry}  \n09:45 spot {setup.spot:,.2f} | VIX {setup.vix:.2f}  \n"
                   f"Strikes: CE {setup.ce_strike} / PE {setup.pe_strike}")

# ---------- left: option chain + day's trades ----------
left, right = st.columns([1, 3])
with left:
    st.subheader("Option chain")
    table = chain_table(chain, d)
    if table.empty:
        st.error("No option candles for this day.")
        st.stop()
    pick = st.dataframe(table, hide_index=True, on_select="rerun", selection_mode="single-row",
                        height=330, key=f"chain_{d}")
    typ = st.radio("Side", ["CE", "PE"], horizontal=True)

    st.subheader(f"Trades ({tf}-min)")
    trades = load_results(tf, "trades.csv")
    if not trades.empty:
        trades = trades[trades["day"] == d.isoformat()].reset_index(drop=True)
    if trades.empty:
        st.caption("No trades logged for this day (run run_backtest.py for this timeframe).")
        tpick = None
    else:
        show = trades[["typ", "strike", "entry", "exit_reason", "pnl_rs"]].copy()
        show["time"] = pd.to_datetime(trades["entry_at"]).dt.strftime("%H:%M")
        tpick = st.dataframe(show[["time", "typ", "strike", "entry", "exit_reason", "pnl_rs"]],
                             hide_index=True, on_select="rerun", selection_mode="single-row", key=f"tr_{d}_{tf}")
        st.metric("Day P&L", f"Rs {trades['pnl_rs'].sum():,.0f}")

# which contract to open: a clicked trade wins, then a clicked strike, else the 09:45 strike
if tpick is not None and tpick.selection.rows:
    row = trades.iloc[tpick.selection.rows[0]]
    typ, strike = row["typ"], float(row["strike"])
elif pick.selection.rows:
    strike = float(table.iloc[pick.selection.rows[0]]["strike"])
else:
    strike = float(setup.ce_strike if typ == "CE" else setup.pe_strike)

# ---------- right: chart ----------
with right:
    c = contract_day(chain, typ, strike, d)
    if c.empty:
        st.error(f"No data for {strike:.0f} {typ} on {d}.")
        st.stop()
    prem = resample(c[COLS], tf)
    spot_bars = resample(spot[pd.to_datetime(spot["ts"]).dt.date == d], tf)
    x0, x1 = spot_bars["ts"].iloc[0], spot_bars["ts"].iloc[-1]

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.03, row_heights=[0.35, 0.65],
                        subplot_titles=("NIFTY 50", f"NIFTY {strike:.0f} {typ}  (exp {expiry})"))
    add_candles(fig, spot_bars, 1)
    add_candles(fig, prem, 2)

    o = opening_range(spot, d)
    add_band(fig, x0, x1, o.low, o.high, 1, "#5c6bc0")
    for z in yesterday_levels(spot, d):
        add_band(fig, x0, x1, z.low, max(z.high, z.low + 2), 1, "#ffa726")

    if show_zones or show_old:
        until = pd.Timestamp(f"{d.isoformat()} 15:30", tz="Asia/Kolkata")
        acc, sup = remembered_zones(chain, typ, strike, until, tf)
        for z in acc:
            today = z.start.date() == d
            if (today and show_zones) or (not today and show_old):
                add_band(fig, z.start if today else x0, x1, z.low, z.high, 2, UP)
        for s in sup:
            today = s.top_at.date() == d
            if (today and show_zones) or (not today and show_old):
                add_band(fig, s.top_at if today else x0, x1, s.low, s.high, 2, DOWN)

    if show_signals:
        sigs = [s for s in find_fbds(chain, typ, strike, d, tf)]
        add_markers(fig, [s.reclaim_at for s in sigs], [s.setup_low for s in sigs], "triangle-up",
                    ["#ffeb3b" if tradeable(s, tf) else "#787b86" for s in sigs],
                    [f"FBD base {s.zone_low}-{s.zone_high} entry {s.entry} stop {s.stop}" for s in sigs], 10)

    # trades on this contract: entry, bookings, stop moves, exits
    events = load_results(tf, "events.csv")
    if not trades.empty:
        mine = trades[(trades["typ"] == typ) & (trades["strike"] == strike)]
        for _, t in mine.iterrows():
            ea, xa = pd.Timestamp(t["entry_at"]), pd.Timestamp(t["exit_at"])
            fig.add_shape(type="line", x0=ea, x1=xa, y0=t["stop"], y1=t["stop"],
                          line=dict(color=DOWN, dash="dot", width=1), row=2, col=1)
            add_markers(fig, [ea], [t["entry"]], "triangle-right", "#2962ff",
                        [f"ENTRY {t['entry']}  stop {t['stop']}  ({t['stop_pct']}%)"], 14)
        if not events.empty and not mine.empty:
            ev = events[(events["day"] == d.isoformat()) & (events["typ"] == typ)
                        & (events["entry_at"].isin(mine["entry_at"]))]
            moves = ev[ev["action"].str.contains("->")]
            books = ev[ev["action"].str.contains("book")]
            exits = ev[~ev["action"].str.contains("->") & ~ev["action"].str.contains("book")]
            add_markers(fig, pd.to_datetime(books["time"]), books["price"], "circle", "#00e676",
                        [f"{a}  @ {p}" for a, p in zip(books["action"], books["price"])])
            add_markers(fig, pd.to_datetime(moves["time"]), moves["price"], "line-ew-open", "#ffa726",
                        [f"{a}  {p}" for a, p in zip(moves["action"], moves["price"])], 16)
            add_markers(fig, pd.to_datetime(exits["time"]), exits["price"], "x", "#ff1744",
                        [f"EXIT {a}  @ {p}" for a, p in zip(exits["action"], exits["price"])], 13)

    fig.update_layout(height=820, showlegend=False, margin=dict(l=10, r=10, t=30, b=10),
                      paper_bgcolor=BG, plot_bgcolor=BG, font=dict(color="#d1d4dc"), hovermode="x unified")
    fig.update_xaxes(rangeslider_visible=False, gridcolor=GRID)
    fig.update_yaxes(gridcolor=GRID, side="right")
    st.plotly_chart(fig, use_container_width=True, theme=None)