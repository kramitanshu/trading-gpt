# review_basin.py - run with:  streamlit run review_basin.py
"""Clean viewer for basin-setup trades: one trade at a time, only its zone, entry, stop and exits."""
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from tgpt.candles.bars import resample
from tgpt.fyers.store import CandleStore
from tgpt.options.download import load_expiry
from tgpt.strategy import basin, basin_v6
from tgpt.strategy.premium_zones import SESSION_END, SESSION_START

UNDERLYING = "NSE:NIFTY50-INDEX"
COLS = ["ts", "open", "high", "low", "close", "volume"]
BG, GRID, UP, DOWN = "#131722", "#2a2e39", "#26a69a", "#ef5350"
st.set_page_config(page_title="TGPT basin review", layout="wide")


@st.cache_data
def load_spot():
    return CandleStore("data").load_clean(UNDERLYING, "1")


@st.cache_data
def load_chain(expiry):
    return load_expiry(Path("data"), UNDERLYING, expiry)


@st.cache_data
def load_run(run, tf):
    f = Path(run) / f"tf_{tf}"
    read = lambda n: pd.read_csv(f / n) if (f / n).exists() else pd.DataFrame()
    return read("trades.csv"), read("events.csv"), read("signals.csv"), read("days.csv")


def session_only(df):
    t = pd.to_datetime(df["ts"])
    return df[(t.dt.time >= SESSION_START) & (t.dt.time < SESSION_END)]


def naive(values):
    """Plotly can't hide nights on time-zone-aware times, so drop the zone (all IST)."""
    return pd.to_datetime(pd.Series(list(values))).dt.tz_localize(None)


def candles(fig, bars, row):
    fig.add_trace(go.Candlestick(x=naive(bars["ts"]), open=bars["open"], high=bars["high"],
                                 low=bars["low"], close=bars["close"], showlegend=False,
                                 increasing_line_color=UP, decreasing_line_color=DOWN,
                                 increasing_fillcolor=UP, decreasing_fillcolor=DOWN), row=row, col=1)


def marker(fig, x, y, symbol, color, text, size=14):
    if len(x):
        fig.add_trace(go.Scatter(x=naive(x), y=list(y), mode="markers", text=list(text), hoverinfo="text",
                                 showlegend=False, marker=dict(symbol=symbol, size=size, color=color,
                                                               line=dict(width=1, color="white"))), row=1, col=1)


REVIEWED = Path("results") / "reviewed_basin.csv"


def keys(df, run):
    """One text key per trade AND per run folder: a rerun after a code change starts unreviewed."""
    return (run + "|" + df["day"].astype(str) + "|" + df["typ"] + "|"
            + df["strike"].astype(float).astype(int).astype(str) + "|" + df["entry_at"].astype(str))


def load_reviewed():
    return pd.read_csv(REVIEWED) if REVIEWED.exists() else pd.DataFrame(columns=["key"])


DRAWN = Path("results") / "drawn_zones.csv"
DRAWN_COLS = ["saved_at", "expiry", "typ", "strike", "day", "x0", "x1", "y0", "y1", "kind", "note"]


def load_drawn():
    return pd.read_csv(DRAWN) if DRAWN.exists() else pd.DataFrame(columns=DRAWN_COLS)


# ---------- sidebar ----------
st.sidebar.title("Basin review")
runs = sorted(p.parent.name for p in Path(".").glob("*/tf_*") if p.is_dir())   # any run folder (results*, val26_*, ...)
runs = sorted(set(runs))
default = "results_v6_g10_bmap"
run = st.sidebar.selectbox("Results folder", runs, index=runs.index(default) if default in runs else 0)
tf = st.sidebar.selectbox("Timeframe (min)", [1, 2, 4, 5], index=3)
trades, events, signals, days = load_run(run, tf)
if trades.empty:
    st.error(f"No trades in {run}/tf_{tf}.")
    st.stop()
trades["month"] = trades["day"].astype(str).str[:7]
BANDS = ["under 20", "20-50", "50-100", "100-150", "150+"]
trades["band"] = pd.cut(trades["entry"], [0, 20, 50, 100, 150, float("inf")], labels=BANDS, right=False).astype(str)
trades["stop_pct"] = (100 * (trades["entry"] - trades["stop"]) / trades["entry"]).round(1)
# zone height of each trade: (zone high / zone low - 1) from the taken signal
if {"base_low", "base_high", "decision"} <= set(signals.columns):
    zs = signals[signals["decision"] == "taken"][["day", "typ", "reclaim_at", "base_low", "base_high"]]
    trades = trades.merge(zs.drop_duplicates(["day", "typ", "reclaim_at"]), how="left",
                          left_on=["day", "typ", "entry_at"], right_on=["day", "typ", "reclaim_at"])
    trades["zone_pct"] = (100 * (trades["base_high"] / trades["base_low"] - 1)).round(0)
else:
    trades["zone_pct"] = float("nan")
view = st.sidebar.radio("List", ["To review", "Reviewed"], horizontal=True)
kind = st.sidebar.radio("Show", ["Losing trades", "Winning trades", "All trades"])
month = st.sidebar.selectbox("Month", ["All"] + sorted(trades["month"].unique()))
side = st.sidebar.multiselect("Side", ["CE", "PE"], default=["CE", "PE"])
bands = st.sidebar.multiselect("Entry premium (Rs)", BANDS, default=BANDS)
min_zone = st.sidebar.slider("Zone height at least (%)", 0, 200, 0, step=10,
                             help="zone high / zone low - 1; tall zones = the whole move became one zone")
order = st.sidebar.radio("Order", ["By date", "Biggest first"])
show_saved = st.sidebar.checkbox("Show saved basin zones", value=False)
show_other = st.sidebar.checkbox("Show other basin entries", value=False)
show_build = st.sidebar.checkbox("Show zone construction (every zone, step by step)", value=False,
                                 help="purple lines = the live zone's high/low candle by candle; table below the chart")
draw_mode = st.sidebar.checkbox("Drawing mode (drag a box on the chart to save a zone)", value=False)
is_v6 = "v6" in run or (run.startswith("val26") and "v51" not in run)   # val26_* runs are v6 unless v51
if is_v6:      # v6 rules used to redraw saved zones / other entries - set them to match the run's command
    with st.sidebar.expander("v6 rules (match the run's command)"):
        v6_rules = dict(
            merge_gap=st.number_input("--merge-gap", value=0.10, step=0.05),
            base_pct=st.number_input("--base-pct", value=0.30, step=0.10),
            base_map=basin_v6.parse_base_map(st.text_input("--base-map", value="50:0.4,100:0.3,150:1.0")),
            cap_map=basin_v6.parse_base_map(st.text_input("--cap-map", value="0:0.5" if "cap50" in run else "")),
            lockout=st.selectbox("--lockout", ["low", "close", "off", "pair", "track"]),
            start_rule=st.selectbox("--start-rule", ["off", "wait", "tall"]))

# month-by-month summary of the whole run
by_month = trades.groupby("month").agg(trades=("net_rs", "size"), wins=("net_rs", lambda x: int((x > 0).sum())),
                                       net=("net_rs", "sum")).round(0)
st.sidebar.dataframe(by_month, height=260)

# premium-band summary of the whole run
by_band = trades.groupby("band").agg(trades=("net_rs", "size"), wins=("net_rs", lambda x: int((x > 0).sum())),
                                     stopped=("exit_reason", lambda x: int((x == "stop").sum())),
                                     stop_pct=("stop_pct", "median"), net=("net_rs", "sum"))
st.sidebar.dataframe(by_band.reindex([b for b in BANDS if b in by_band.index]).round(1), height=230)

pick = trades
if kind == "Losing trades":
    pick = pick[pick["net_rs"] <= 0]
elif kind == "Winning trades":
    pick = pick[pick["net_rs"] > 0]
if month != "All":
    pick = pick[pick["month"] == month]
pick = pick[pick["typ"].isin(side)]
pick = pick[pick["band"].isin(bands)]
if min_zone:
    pick = pick[pick["zone_pct"] >= min_zone]
done = keys(pick, run).isin(set(load_reviewed()["key"]))
pick = pick[done] if view == "Reviewed" else pick[~done]
if order == "Biggest first":
    pick = pick.reindex(pick["net_rs"].abs().sort_values(ascending=False).index)
pick = pick.reset_index(drop=True)
st.sidebar.caption(f"{len(pick)} trades | total Rs {pick['net_rs'].sum():,.0f}")

# ---------- left: the list ----------
left, right = st.columns([1, 3])
with left:
    table = pd.DataFrame({"day": pick["day"],
                          "time": pd.to_datetime(pick["entry_at"]).dt.strftime("%H:%M"),
                          "side": pick["typ"], "band": pick["band"], "entry": pick["entry"], "stop": pick["stop"],
                          "stop %": pick["stop_pct"], "zone %": pick["zone_pct"],
                          "exit": pick["exit_reason"], "net": pick["net_rs"].round(0)})
    sel = st.dataframe(table, hide_index=True, on_select="rerun", selection_mode="single-row",
                       height=750, key=f"basin_{run}_{kind}_{order}_{month}_{view}_{'-'.join(bands)}_{min_zone}")
if not sel.selection.rows:
    right.info("Click a trade to open it.")
    st.stop()
t = pick.iloc[sel.selection.rows[0]]

# ---------- right: one trade ----------
with right:
    label = "✓ Mark reviewed" if view == "To review" else "↩ Move back to review"
    if st.button(label, key="mark"):
        r = load_reviewed()
        k = keys(pick.iloc[[sel.selection.rows[0]]], run).iloc[0]
        r = pd.concat([r, pd.DataFrame({"key": [k]})]) if view == "To review" else r[r["key"] != k]
        REVIEWED.parent.mkdir(exist_ok=True)
        r.drop_duplicates().to_csv(REVIEWED, index=False)
        st.rerun()

    expiry = days.loc[days["day"] == t["day"], "expiry"].iloc[0]
    chain = load_chain(expiry)
    c = chain[(chain["typ"] == t["typ"]) & (chain["strike"] == float(t["strike"]))]
    prem = resample(session_only(c).drop_duplicates("ts").sort_values("ts")[COLS], tf)
    trade_day = pd.Timestamp(t["day"]).date()
    prem = prem[prem["date"] <= trade_day].reset_index(drop=True)     # nothing from later days
    dates = sorted(prem["date"].unique())
    spot = load_spot()
    s = spot[pd.to_datetime(spot["ts"]).dt.date.isin(dates)]
    spot_bars = resample(session_only(s), tf)

    title = (f"NIFTY {float(t['strike']):.0f} {t['typ']}  exp {expiry}  |  {t['day']}  "
             f"{t['exit_reason']}  Rs {t['net_rs']:,.0f}")
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.03,
                        row_heights=[0.72, 0.28], subplot_titles=(title, "NIFTY 50"))
    candles(fig, prem, 1)
    candles(fig, spot_bars, 2)

    day0 = pd.Timestamp(f"{t['day']} 09:15")
    ea = naive([t["entry_at"]])[0] + pd.Timedelta(minutes=tf)      # filled when the signal candle closes
    xa = naive([t["exit_at"]])[0]

    # the zone this trade broke out of
    lo_col = "base_low" if "base_low" in signals.columns else "zone_low"
    hi_col = "base_high" if "base_high" in signals.columns else "zone_high"
    sig = signals[(signals["decision"] == "taken") & (signals["day"] == t["day"])
                  & (signals["typ"] == t["typ"]) & (signals["reclaim_at"] == t["entry_at"])]
    if not sig.empty:
        b = sig.iloc[0]
        z0 = naive([b["break_at"]])[0] if "break_at" in signals.columns else day0
        fig.add_shape(type="rect", x0=z0, x1=xa, y0=b[lo_col], y1=b[hi_col],
                      line=dict(color="#40c4ff", width=1.5), fillcolor="rgba(64,196,255,0.12)",
                      layer="below", row=1, col=1)

    # optional: every saved zone / every basin entry the setup saw on this contract
    if show_saved or show_other:
        if is_v6:
            _, bsig, bzones = basin_v6.basin_track(prem, tf, **v6_rules)
        else:
            _, bsig, bzones = basin.basin_track(prem, tf)
        if show_saved:
            for q in bzones:
                fig.add_shape(type="rect", x0=naive([q.start])[0],
                              x1=naive([q.end])[0] + pd.Timedelta(minutes=tf), y0=q.low, y1=q.high,
                              line=dict(color="rgba(255,213,79,0.6)", width=1),
                              fillcolor="rgba(255,213,79,0.06)", layer="below", row=1, col=1)
        if show_other:
            marker(fig, [q.at for q in bsig], [q.entry for q in bsig], "star", "#90a4ae",
                   [f"basin entry {q.entry} room {'none above' if q.room is None else f'{q.room:.0%}'}"
                    for q in bsig], 9)

    # zone construction: every zone the v6 rules built on this contract, candle by candle
    zone_tab, ev_tab = None, None
    if show_build:
        trk, _, _ = (basin_v6.basin_track(prem, tf, **v6_rules) if is_v6 else basin.basin_track(prem, tf))
        trk = trk.copy()
        trk["t"] = naive(trk["ts"])
        trk["zs"] = naive(trk["zone_start"])
        live = trk[trk["zone_high"].notna()]
        xs, his, los = [], [], []
        for _, g in live.groupby("zs", sort=False):                # one segment per zone, gaps between
            xs += list(g["t"]) + [g["t"].iloc[-1] + pd.Timedelta(minutes=tf), None]
            his += list(g["zone_high"]) + [g["zone_high"].iloc[-1], None]
            los += list(g["zone_low"]) + [g["zone_low"].iloc[-1], None]
        fig.add_trace(go.Scatter(x=xs, y=his, mode="lines", line=dict(color="#e040fb", width=1.3, shape="hv"),
                                 name="zone high", hoverinfo="skip", showlegend=False), row=1, col=1)
        fig.add_trace(go.Scatter(x=xs, y=los, mode="lines", line=dict(color="#e040fb", width=1.3, dash="dot",
                                 shape="hv"), name="zone low", hoverinfo="skip", showlegend=False), row=1, col=1)
        grow = trk[trk["event"].str.contains("wick: zone high moved up|sweep: zone low moved down", na=False)]
        up = grow[grow["event"].str.contains("wick")]
        dn = grow[grow["event"].str.contains("sweep")]
        marker(fig, up["t"], up["zone_high"], "triangle-up", "#e040fb", ["zone high extended"] * len(up), 7)
        marker(fig, dn["t"], dn["zone_low"], "triangle-down", "#e040fb", ["zone low extended"] * len(dn), 7)

        # table: one row per zone
        rows = []
        tr_day = trades[(trades["typ"] == t["typ"]) & (trades["strike"].astype(float) == float(t["strike"]))]
        tr_times = [(naive([x])[0], x == t["entry_at"]) for x in tr_day["entry_at"]]
        for n, (zs, g) in enumerate(live.groupby("zs", sort=False), 1):
            ev = g["event"].fillna("")
            last = g.iloc[-1]
            nxt = trk.loc[g.index[-1] + 1, "event"] if g.index[-1] + 1 in trk.index else ""
            how = next((k for k in ("cap", "locked", "fall", "reset") if k in str(nxt) or k in ev.iloc[-1]), "open")
            how = {"cap": "too tall (cap)", "locked": "close above (locked)", "fall": "fall (ended)",
                   "reset": "reset (rebuilt)"}.get(how, how)
            t0, t1 = g["t"].iloc[0], g["t"].iloc[-1] + pd.Timedelta(minutes=tf)
            hit = [this for x, this in tr_times if t0 <= x < t1]
            ent = ev.str.contains("ENTRY").sum()
            rows.append({"_t0": t0, "zone": n, "from": t0.strftime("%d %b %H:%M"), "to": t1.strftime("%d %b %H:%M"),
                         "candles": len(g), "low": round(last["zone_low"], 2), "high": round(last["zone_high"], 2),
                         "height %": round(100 * (last["zone_high"] / last["zone_low"] - 1), 0)
                         if last["zone_low"] else None,
                         "high extended": int(ev.str.contains("wick").sum()),
                         "low extended": int(ev.str.contains("sweep").sum()),
                         "ended by": how, "entries": int(ent),
                         "trade": "THIS TRADE" if any(hit) else ("other trade" if hit else "")})
        zone_tab = pd.DataFrame(rows)
        for _, r in zone_tab.iterrows():
            fig.add_annotation(x=r["_t0"], y=r["high"], text=f"Z{r['zone']}",
                               showarrow=False, xanchor="left", yanchor="bottom",
                               font=dict(color="#e040fb", size=10), row=1, col=1)
        ev_tab = trk.loc[trk["event"].fillna("") != "", ["t", "zone_low", "zone_high", "target", "event"]]

    # the trade: stop line, entry, bookings, stop moves, exit
    fig.add_shape(type="line", x0=ea, x1=xa, y0=t["stop"], y1=t["stop"],
                  line=dict(color=DOWN, dash="dot", width=1.5), row=1, col=1)
    marker(fig, [ea], [t["entry"]], "triangle-right", "#2962ff",
           [f"ENTRY {t['entry']}  stop {t['stop']}"], 15)
    ev = events[(events["day"] == t["day"]) & (events["typ"] == t["typ"]) & (events["entry_at"] == t["entry_at"])]
    books = ev[ev["action"].str.contains("book")]
    moves = ev[ev["action"].str.contains("->")]
    exits = ev[~ev["action"].str.contains("->") & ~ev["action"].str.contains("book")]
    marker(fig, books["time"], books["price"], "circle", "#00e676",
           [f"{a} @ {p}" for a, p in zip(books["action"], books["price"])])
    marker(fig, moves["time"], moves["price"], "line-ew-open", "#ffa726",
           [f"{a} {p}" for a, p in zip(moves["action"], moves["price"])], 16)
    marker(fig, exits["time"], exits["price"], "x", "#ff1744",
           [f"EXIT {a} @ {p}" for a, p in zip(exits["action"], exits["price"])])

    # your own drawings for this contract (saved earlier)
    drawn = load_drawn()
    mine = drawn[(drawn["expiry"].astype(str) == str(expiry)) & (drawn["typ"] == t["typ"])
                 & (drawn["strike"].astype(float) == float(t["strike"]))].reset_index(drop=True)
    for n, d in mine.iterrows():
        fig.add_shape(type="rect", x0=pd.Timestamp(d["x0"]), x1=pd.Timestamp(d["x1"]), y0=d["y0"], y1=d["y1"],
                      line=dict(color="#ff9100", width=2, dash="dash"), fillcolor="rgba(255,145,0,0.08)",
                      row=1, col=1)
        fig.add_annotation(x=pd.Timestamp(d["x0"]), y=d["y1"], text=f"{n + 1}. {d['kind']}: {d['note']}",
                           showarrow=False, xanchor="left", yanchor="bottom",
                           font=dict(color="#ff9100", size=11), row=1, col=1)

    i = dates.index(trade_day)
    start = pd.Timestamp(f"{dates[max(0, i - 1)]} 09:15")            # open on the previous day + trade day
    fig.update_layout(height=820, paper_bgcolor=BG, plot_bgcolor=BG, font=dict(color="#d1d4dc"),
                      margin=dict(l=10, r=10, t=40, b=10), dragmode="pan")
    fig.update_xaxes(gridcolor=GRID, rangeslider_visible=False,
                     rangebreaks=[dict(bounds=[15.5, 9.25], pattern="hour"), dict(bounds=["sat", "mon"])],
                     range=[start, pd.Timestamp(f"{t['day']} 15:30")])
    fig.update_yaxes(gridcolor=GRID)
    cfg = {"scrollZoom": True, "modeBarButtonsToAdd": ["drawrect", "drawline", "drawopenpath", "eraseshape"]}
    if draw_mode:
        fig.update_layout(dragmode="select")
        chart = st.plotly_chart(fig, use_container_width=True, config=cfg, on_select="rerun",
                                selection_mode=("box",), key=f"chart_{run}_{t['day']}_{t['entry_at']}")
        boxes = chart.selection.get("box", []) if chart and chart.selection else []
        if boxes:
            b = boxes[-1]
            if b.get("yref", "y") != "y":
                st.warning("Draw the box on the premium chart (top), not on NIFTY 50.")
            else:
                x0, x1 = sorted(pd.to_datetime(b["x"]))
                y0, y1 = sorted(float(v) for v in b["y"])
                st.info(f"Selected: {x0:%d %b %H:%M} -> {x1:%d %b %H:%M}  |  Rs {y0:.2f} - {y1:.2f}")
                c1, c2, c3 = st.columns([1, 3, 1])
                what = c1.selectbox("What is it", ["base", "supply", "FBD entry", "should enter here",
                                                   "should NOT enter", "other"])
                note = c2.text_input("Step / note", placeholder="e.g. step 1: real base after the big drop")
                if c3.button("Save drawing"):
                    row = pd.DataFrame([{"saved_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
                                         "expiry": expiry, "typ": t["typ"], "strike": float(t["strike"]),
                                         "day": t["day"], "x0": x0, "x1": x1, "y0": round(y0, 2),
                                         "y1": round(y1, 2), "kind": what, "note": note}])
                    DRAWN.parent.mkdir(exist_ok=True)
                    pd.concat([load_drawn(), row]).to_csv(DRAWN, index=False)
                    st.rerun()
    else:
        st.plotly_chart(fig, use_container_width=True, config=cfg)

    if not mine.empty:
        st.caption("Your drawings on this contract (orange, dashed)")
        st.dataframe(mine[["day", "kind", "note", "x0", "x1", "y0", "y1"]], hide_index=True)
        if st.button("Delete my last drawing on this contract"):
            all_d = load_drawn()
            last = all_d[(all_d["expiry"].astype(str) == str(expiry)) & (all_d["typ"] == t["typ"])
                         & (all_d["strike"].astype(float) == float(t["strike"]))].index[-1]
            all_d.drop(last).to_csv(DRAWN, index=False)
            st.rerun()

    if zone_tab is not None:
        st.caption("Zones built on this contract (purple). height % = zone high / zone low - 1; "
                   "extended = how many candles pushed the zone high up (wick) or low down (sweep)")
        st.dataframe(zone_tab.drop(columns="_t0"), hide_index=True)
        with st.expander("Every zone event, candle by candle"):
            st.dataframe(ev_tab.rename(columns={"t": "time"}), hide_index=True, height=400)

    risk = 100 * (t["entry"] - t["stop"]) / t["entry"]
    dte = days.loc[days["day"] == t["day"], "dte"].iloc[0] if "dte" in days.columns else "?"
    st.caption(f"entry {t['entry']} | stop {t['stop']} ({risk:.0f}% below entry) | exit {t['exit_reason']} | "
               f"net Rs {t['net_rs']:,.0f} | days to expiry {dte}")