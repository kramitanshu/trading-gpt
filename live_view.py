# live_view.py - watch the zones the model draws, live, while paper_trader.py runs.
#   streamlit run live_view.py
# Reads only what paper_trader saves (paper/<date>/data, trades.csv, events.log). Sends nothing, changes nothing.
# Zones are rebuilt with the SAME basin_v6 code and rules as the paper trader, on finished candles only.
import json
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from tgpt.candles.bars import resample
from tgpt.options.symbols import parse
from tgpt.strategy import basin_v6
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

COLS = ["ts", "open", "high", "low", "close", "volume"]
BG, GRID, UP, DOWN, ZONE = "#131722", "#2a2e39", "#26a69a", "#ef5350", "#e040fb"
st.set_page_config(page_title="TGPT live zones", layout="wide")


def naive(values):
    return pd.to_datetime(pd.Series(list(values))).dt.tz_localize(None)


def session_only(df):
    t = pd.to_datetime(df["ts"])
    return df[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END)]


def finished(df, tf):
    """Drop the candle that is still forming (same as the paper trader)."""
    cut = pd.Timestamp.now(tz="Asia/Kolkata").floor(f"{tf}min")
    t = pd.to_datetime(df["ts"])
    if t.dt.tz is None:
        t = t.dt.tz_localize("Asia/Kolkata")
    return df[t < cut]


def candles(fig, bars, row):
    fig.add_trace(go.Candlestick(x=naive(bars["ts"]), open=bars["open"], high=bars["high"], low=bars["low"],
                                 close=bars["close"], showlegend=False, increasing_line_color=UP,
                                 decreasing_line_color=DOWN, increasing_fillcolor=UP,
                                 decreasing_fillcolor=DOWN), row=row, col=1)


def marker(fig, x, y, symbol, color, text, size=14):
    if len(x):
        fig.add_trace(go.Scatter(x=naive(x), y=list(y), mode="markers", text=list(text), hoverinfo="text",
                                 showlegend=False, marker=dict(symbol=symbol, size=size, color=color,
                                                               line=dict(width=1, color="white"))), row=1, col=1)


# ---------------- sidebar
st.sidebar.title("Live zones (paper)")
root = Path(st.sidebar.text_input("Paper folder", value=r"X:\Trading gpt\paper gpt trades"))
days = sorted([p.name for p in root.glob("20*") if (p / "meta.json").exists()], reverse=True)
if not days:
    st.warning(f"No paper days in {root}. Start paper_trader.py with --out pointing here.")
    st.stop()
day_dir = root / st.sidebar.selectbox("Day", days)
meta = json.loads((day_dir / "meta.json").read_text())
tf = st.sidebar.selectbox("Timeframe (min)", [5, 1, 2, 4], index=0)
auto = st.sidebar.checkbox("Auto refresh every 60 s", value=True)

with st.sidebar.expander("v6 rules (same as the paper command)"):
    rules = dict(merge_gap=st.number_input("--merge-gap", value=0.10, step=0.05),
                 base_pct=st.number_input("--base-pct", value=0.30, step=0.10),
                 base_map=basin_v6.parse_base_map(st.text_input("--base-map", value="50:0.4,100:0.3,150:1.0")),
                 cap_map=basin_v6.parse_base_map(st.text_input("--cap-map", value="0:0.5")),
                 lockout=st.selectbox("--lockout", ["low", "close", "off", "pair", "track"]),
                 start_rule=st.selectbox("--start-rule", ["off", "wait", "tall"]))
show_prev = st.sidebar.checkbox("Show previous day too", value=False)


data = day_dir / "data"
contracts = {}
for f in sorted(data.glob("*.parquet")):
    o = parse(f.stem.replace("_", ":", 1))
    if o:
        contracts[f"{o.typ} {int(float(o.strike))}"] = f
if not contracts:
    st.info("No option data saved yet - the paper trader saves it from 09:45. Press R to reload.")
    st.stop()
_tr = pd.read_csv(day_dir / "trades.csv") if (day_dir / "trades.csv").exists() else pd.DataFrame()
traded = set() if _tr.empty else {f"{a} {int(b)}" for a, b in zip(_tr["typ"], _tr["strike"])}
names = sorted(contracts, key=lambda k: (k not in traded, k))
pick = st.sidebar.radio("Contract (● = traded today; press R for new strikes)", names,
                        format_func=lambda k: f"{k}  ●" if k in traded else k)
SPOT = next((data / f for f in ("NSE_NIFTY50-INDEX.parquet", "BSE_SENSEX-INDEX.parquet") if (data / f).exists()), None)


def chart():
    trades = pd.read_csv(day_dir / "trades.csv") if (day_dir / "trades.csv").exists() else pd.DataFrame()

    raw = finished(pd.read_parquet(contracts[pick]), tf)
    prem = resample(session_only(raw).drop_duplicates("ts").sort_values("ts")[COLS], tf).reset_index(drop=True)
    today = date.fromisoformat(meta["day"])
    trk, sig, _ = basin_v6.basin_track(prem, tf, **rules)

    dates = sorted(prem["date"].unique())
    keep = dates[-2:] if show_prev else [today]
    view = prem[prem["date"].isin(keep)]
    spot = resample(session_only(finished(pd.read_parquet(SPOT), tf))[COLS], tf) if SPOT else None
    if spot is not None:
        spot = spot[spot["date"].isin(keep)]

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.03, row_heights=[0.72, 0.28],
                        subplot_titles=(f"{pick}  exp {meta['expiry']}  dte {meta['dte']}  |  last candle "
                                        f"{naive(view['ts']).iloc[-1]:%H:%M}" if len(view) else pick, "SPOT"))
    candles(fig, view, 1)
    if spot is not None:
        candles(fig, spot, 2)

    # zone construction, candle by candle (same drawing as review_basin "Show zone construction")
    trk = trk.copy()
    trk["t"], trk["zs"] = naive(trk["ts"]), naive(trk["zone_start"])
    trk = trk[trk["t"].dt.date.isin(keep)]
    live = trk[trk["zone_high"].notna()]
    xs, his, los, labels = [], [], [], []
    for n, (_, g) in enumerate(live.groupby("zs", sort=False), 1):
        xs += list(g["t"]) + [g["t"].iloc[-1] + pd.Timedelta(minutes=tf), None]
        his += list(g["zone_high"]) + [g["zone_high"].iloc[-1], None]
        los += list(g["zone_low"]) + [g["zone_low"].iloc[-1], None]
        labels.append((g["t"].iloc[0], g["zone_high"].iloc[-1], n))
    fig.add_trace(go.Scatter(x=xs, y=his, mode="lines", line=dict(color=ZONE, width=1.4, shape="hv"),
                             hoverinfo="skip", showlegend=False), row=1, col=1)
    fig.add_trace(go.Scatter(x=xs, y=los, mode="lines", line=dict(color=ZONE, width=1.4, dash="dot", shape="hv"),
                             hoverinfo="skip", showlegend=False), row=1, col=1)
    for t0, hi, n in labels:
        fig.add_annotation(x=t0, y=hi, text=f"Z{n}", showarrow=False, xanchor="left", yanchor="bottom",
                           font=dict(color=ZONE, size=10), row=1, col=1)
    ev = trk["event"].fillna("")
    up, dn = trk[ev.str.contains("wick: zone high moved up")], trk[ev.str.contains("sweep: zone low moved down")]
    marker(fig, up["t"], up["zone_high"], "triangle-up", ZONE, ["zone high extended"] * len(up), 7)
    marker(fig, dn["t"], dn["zone_low"], "triangle-down", ZONE, ["zone low extended"] * len(dn), 7)
    brk = trk[ev.str.contains("ENTRY")]
    marker(fig, brk["t"], brk["close"] if "close" in brk else brk["zone_high"], "star", "#ffd54f",
           [f"breakout: {e}" for e in brk["event"]], 11)

    # paper trades on this contract
    if not trades.empty:
        mine = trades[(trades["typ"] + " " + trades["strike"].astype(float).astype(int).astype(str)) == pick]
        for _, t in mine.iterrows():
            ea = naive([t["entry_at"]])[0] + pd.Timedelta(minutes=tf)
            xa = naive([t["exit_at"]])[0] if isinstance(t["exit_at"], str) else naive(view["ts"]).iloc[-1]
            fig.add_shape(type="line", x0=ea, x1=xa, y0=t["stop"], y1=t["stop"],
                          line=dict(color=DOWN, dash="dot", width=1.5), row=1, col=1)
            marker(fig, [ea], [t["entry"]], "triangle-right", "#2962ff",
                   [f"BUY {t['entry']} stop {t['stop']} | {t['status']} Rs {t['net_rs']:,.0f}"], 15)
            if t["status"] != "OPEN":
                marker(fig, [xa], [t["entry"]], "x", "#ff1744", [f"EXIT {t['status']}"], 12)

    fig.update_layout(height=780, paper_bgcolor=BG, plot_bgcolor=BG, font=dict(color="#d1d4dc"),
                      margin=dict(l=10, r=10, t=40, b=10), dragmode="pan", uirevision=pick)
    fig.update_xaxes(gridcolor=GRID, rangeslider_visible=False,
                     rangebreaks=[dict(bounds=[15.5, 9.25], pattern="hour"), dict(bounds=["sat", "mon"])])
    fig.update_yaxes(gridcolor=GRID)
    st.plotly_chart(fig, use_container_width=True, config={"scrollZoom": True})

    c1, c2 = st.columns(2)
    c1.caption("Trades today")
    c1.dataframe(trades, hide_index=True, height=200)
    log = day_dir / "events.log"
    c2.caption("Paper trader log (latest at the bottom)")
    c2.code("\n".join(log.read_text(encoding="utf-8").splitlines()[-25:]) if log.exists() else "no log yet")
    st.caption("Zone events on this contract (today)")
    st.dataframe(trk.loc[ev != "", ["t", "zone_low", "zone_high", "event"]].iloc[::-1], hide_index=True, height=260)


if auto and hasattr(st, "fragment"):
    st.fragment(run_every=60)(chart)()
else:
    chart()