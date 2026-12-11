# review.py - run with:  streamlit run review.py
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from tgpt.candles.bars import resample
from tgpt.fyers.store import CandleStore
from tgpt.options.download import load_expiry
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START, find_premium_accumulation
from tgpt.strategy.basin import basin_track

UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]
BG, GRID, UP, DOWN = "#131722", "#2a2e39", "#26a69a", "#ef5350"
st.set_page_config(page_title="TGPT trade review", layout="wide")


@st.cache_data
def load_spot():
    return CandleStore("data").load_clean(UNDERLYING, "1")


@st.cache_data
def load_chain(expiry):
    return load_expiry(Path("data"), UNDERLYING, expiry)

@st.cache_data
def load_results(run, tf):
    folder = Path(run) / f"tf_{tf}"
    read = lambda name: pd.read_csv(folder / name) if (folder / name).exists() else pd.DataFrame()
    return read("trades.csv"), read("events.csv"), read("signals.csv"), read("days.csv")


def session_only(df):
    t = pd.to_datetime(df["ts"])
    return df[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END)]


def naive(s):
    """Plotly can't hide overnight gaps on time-zone-aware times, so drop the zone (all IST)."""
    return pd.to_datetime(s).dt.tz_localize(None)


def candles(fig, bars, row):
    fig.add_trace(go.Candlestick(x=naive(bars["ts"]), open=bars["open"], high=bars["high"],
                                 low=bars["low"], close=bars["close"], increasing_line_color=UP,
                                 decreasing_line_color=DOWN, increasing_fillcolor=UP,
                                 decreasing_fillcolor=DOWN), row=row, col=1)


def markers(fig, x, y, symbol, color, text, size=13):
    if len(x):
        fig.add_trace(go.Scatter(x=naive(pd.Series(x)), y=y, mode="markers", text=text, hoverinfo="text",
                                 marker=dict(symbol=symbol, size=size, color=color,
                                             line=dict(width=1, color="white"))), row=1, col=1)


# ---------- sidebar: what to review ----------
st.sidebar.title("Trade review")
runs = sorted(p.name for p in Path(".").glob("results*") if p.is_dir())
run = st.sidebar.selectbox("Results folder", runs, index=runs.index("results_mix") if "results_mix" in runs else 0)
tf = st.sidebar.selectbox("Timeframe (min)", [1, 2, 4, 5], index=3)
trades, events, signals, days = load_results(run, tf)
if trades.empty:
    st.error(f"No trades in {run}/tf_{tf}. Run run_backtest.py first.")
    st.stop()
pnl_col = "net_rs" if "net_rs" in trades.columns else "pnl_rs"
kind = st.sidebar.radio("Show", ["Winning trades", "Losing trades"])
side = st.sidebar.multiselect("Side", ["CE", "PE"], default=["CE", "PE"])
reasons = st.sidebar.multiselect("Exit reason", sorted(trades["exit_reason"].unique()))
show_zones = st.sidebar.checkbox("Show all detected zones", value=True)
show_basin = st.sidebar.checkbox("Show basin zones (new rules)", value=True)

pick = trades[trades[pnl_col] > 0] if kind == "Winning trades" else trades[trades[pnl_col] <= 0]
pick = pick[pick["typ"].isin(side)]
if reasons:
    pick = pick[pick["exit_reason"].isin(reasons)]
pick = pick.reset_index(drop=True)

win = trades[trades[pnl_col] > 0]
st.sidebar.caption(f"All trades: {len(trades)} | winners {len(win)} ({100 * len(win) / len(trades):.1f}%)  \n"
                   f"Showing: {len(pick)} trades, total Rs {pick[pnl_col].sum():,.0f}")

# ---------- left: the list ----------
left, right = st.columns([1, 3])
with left:
    st.subheader(kind)
    table = pick[["day", "typ", "strike", "entry", "exit_reason", pnl_col]].copy()
    table.insert(1, "time", pd.to_datetime(pick["entry_at"]).dt.strftime("%H:%M"))
    sel = st.dataframe(table, hide_index=True, on_select="rerun", selection_mode="single-row",
                       height=700, key=f"list_{tf}_{kind}")

if not sel.selection.rows:
    right.info("Click a trade in the list to open its premium chart.")
    st.stop()
t = pick.iloc[sel.selection.rows[0]]

# ---------- right: the whole week of that premium ----------
with right:
    expiry = days.loc[days["day"] == t["day"], "expiry"].iloc[0]
    chain = load_chain(expiry)
    c = chain[(chain["typ"] == t["typ"]) & (chain["strike"] == float(t["strike"]))]
    prem = resample(session_only(c).drop_duplicates("ts").sort_values("ts")[COLS], tf)
    week_days = sorted(prem["date"].unique())
    spot = load_spot()
    s = spot[pd.to_datetime(spot["ts"]).dt.date.isin(week_days)]
    spot_bars = resample(session_only(s), tf)

    title = f"NIFTY {float(t['strike']):.0f} {t['typ']}  exp {expiry}  |  {t['day']}  {t['exit_reason']}  " \
            f"Rs {t[pnl_col]:,.0f}"
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.03,
                        row_heights=[0.68, 0.32], subplot_titles=(title, "NIFTY 50"))
    candles(fig, prem, 1)
    if show_zones:
        zx, zy, ztext = [], [], []
        for _, day_bars in prem.groupby("date"):
            for z in find_premium_accumulation(day_bars):
                x0 = naive(pd.Series([z.start]))[0]
                x1 = naive(pd.Series([z.end]))[0] + pd.Timedelta(minutes=tf)
                fig.add_shape(type="rect", x0=x0, x1=x1, y0=z.low, y1=z.high,
                              line=dict(color="rgba(255,213,79,0.7)", width=1),
                              fillcolor="rgba(255,213,79,0.10)", layer="below", row=1, col=1)
                zx.append(x0)
                zy.append(z.high)
                ztext.append(f"zone {z.low:.2f}-{z.high:.2f} | {z.candles} candles | "
                             f"{pd.Timestamp(z.start):%d %b %H:%M}")
        if zx:
            fig.add_trace(go.Scatter(x=zx, y=zy, mode="markers", text=ztext, hoverinfo="text",
                                     marker=dict(size=5, color="#ffd54f")), row=1, col=1)
    if show_basin:
        track, bsig, bzones = basin_track(prem, tf)
        for q in bzones:
            fig.add_shape(type="rect", x0=naive(pd.Series([q.start]))[0],
                          x1=naive(pd.Series([q.end]))[0] + pd.Timedelta(minutes=tf), y0=q.low, y1=q.high,
                          line=dict(color="#40c4ff", width=1.5), fillcolor="rgba(64,196,255,0.10)",
                          layer="below", row=1, col=1)
        markers(fig, [s.at for s in bsig], [s.entry for s in bsig], "star", "#40c4ff",
                [f"BASIN ENTRY {s.entry} stop {s.stop} zone {s.zone_low}-{s.zone_high} "
                 f"room {'none above' if s.room is None else f'{s.room:.0%}'}" for s in bsig], 13)
    candles(fig, spot_bars, 2)

    # the base this trade was taken at (from signals.csv)
    taken = signals[(signals["decision"] == "taken") & (signals["day"] == t["day"])
                    & (signals["typ"] == t["typ"]) & (signals["reclaim_at"] == t["entry_at"])]
    ea, xa = naive(pd.Series([t["entry_at"]]))[0], naive(pd.Series([t["exit_at"]]))[0]
    if not taken.empty:
        b = taken.iloc[0]
        fig.add_shape(type="rect", x0=ea - pd.Timedelta(minutes=30 * tf), x1=xa, y0=b["base_low"],
                      y1=b["base_high"], fillcolor=UP, opacity=0.18, line_width=0, layer="below", row=1, col=1)

    fig.add_shape(type="line", x0=ea, x1=xa, y0=t["stop"], y1=t["stop"],
                  line=dict(color=DOWN, dash="dot", width=1.5), row=1, col=1)
    markers(fig, [t["entry_at"]], [t["entry"]], "triangle-right", "#2962ff",
            [f"ENTRY {t['entry']}  stop {t['stop']} ({t['stop_pct']}%)"], 15)

    ev = events[(events["day"] == t["day"]) & (events["typ"] == t["typ"]) & (events["entry_at"] == t["entry_at"])]
    books = ev[ev["action"].str.contains("book")]
    moves = ev[ev["action"].str.contains("->")]
    exits = ev[~ev["action"].str.contains("->") & ~ev["action"].str.contains("book")]
    markers(fig, books["time"], books["price"], "circle", "#00e676",
            [f"{a} @ {p}" for a, p in zip(books["action"], books["price"])])
    markers(fig, moves["time"], moves["price"], "line-ew-open", "#ffa726",
            [f"{a} {p}" for a, p in zip(moves["action"], moves["price"])], 18)
    markers(fig, exits["time"], exits["price"], "x", "#ff1744",
            [f"EXIT {a} @ {p}" for a, p in zip(exits["action"], exits["price"])], 14)

    day0 = pd.Timestamp(f"{t['day']} 09:15")
    fig.update_layout(height=850, showlegend=False, margin=dict(l=10, r=10, t=40, b=10), dragmode="pan",
                      paper_bgcolor=BG, plot_bgcolor=BG, font=dict(color="#d1d4dc"), hovermode="x unified",
                      newshape=dict(line=dict(color="#ffeb3b", width=2), fillcolor="rgba(255,235,59,0.15)"))
    fig.update_xaxes(rangeslider_visible=False, gridcolor=GRID,
                     range=[day0, day0 + pd.Timedelta(hours=6, minutes=15)],      # open on the trade's day
                     rangebreaks=[dict(bounds=[15.5, 9.25], pattern="hour"),     # hide nights
                                  dict(bounds=["sat", "mon"])])                  # hide weekends
    fig.update_yaxes(gridcolor=GRID, side="right")
    st.plotly_chart(fig, use_container_width=True, theme=None, config={
        "scrollZoom": True,
        "displaylogo": False,
        "modeBarButtonsToAdd": ["drawline", "drawrect", "drawopenpath", "eraseshape"],
    })
    st.caption("Drag to scroll left/right through the week, mouse wheel to zoom, double-click to reset.")
        # ---------- your note on this trade ----------
    NOTES = Path("results") / "review_notes.csv"
    key = f"{tf}_{t['day']}_{t['entry_at']}"
    st.subheader("Your note on this trade")
    issue = st.selectbox("What's wrong?", [
        "ok - valid trade",
        "entry price/time wrong",
        "stop hit wrongly (or should have hit)",
        "exit/booking price wrong",
        "base is not a real base",
        "wrong strike / bad premium",
        "should not have traded at all",
        "other",
    ], key=f"issue_{key}")
    text = st.text_area("What should have happened?", key=f"text_{key}")
    if st.button("Save note", key=f"save_{key}"):
        row = pd.DataFrame([{
            "tf": tf, "day": t["day"], "typ": t["typ"], "strike": t["strike"],
            "entry_at": t["entry_at"], "entry": t["entry"], "stop": t["stop"],
            "exit_reason": t["exit_reason"], "result_rs": t[pnl_col], "issue": issue, "note": text,
        }])
        row.to_csv(NOTES, mode="a", header=not NOTES.exists(), index=False)
        st.success(f"Saved to {NOTES}")