"""Setup edge report: do the book setups predict anything, before any model is trained?

For each setup, on train and on validation:
  fires          how often it appears
  p_up / p_down  label rates after it fires, vs the base rate of all bars
  dir_net_bps    average net return of trading it in its suggested direction, after costs
A setup is interesting only if it beats the base rate on train AND still does on validation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from tgpt.candles.backtest import Costs


def edge_table(data: dict[str, np.ndarray], setups: list[str], direction: dict[str, int],
               costs: Costs = Costs()) -> pd.DataFrame:
    lab = data["label"]
    ok = lab >= 0
    trad = data["tradable"].astype(bool)
    cost = costs.round_trip_fraction()
    base_up = float((lab[ok] == 1).mean()) if ok.any() else np.nan
    base_dn = float((lab[ok] == 2).mean()) if ok.any() else np.nan
    rows = [{"setup": "(all bars)", "dir": 0, "fires": int(ok.sum()), "p_up": base_up, "p_down": base_dn,
             "dir_net_bps": np.nan}]
    for j, name in enumerate(setups):
        m = (data["setups"][:, j] == 1) & ok
        d = direction[name]
        row = {"setup": name, "dir": d, "fires": int(m.sum()),
               "p_up": float((lab[m] == 1).mean()) if m.any() else np.nan,
               "p_down": float((lab[m] == 2).mean()) if m.any() else np.nan, "dir_net_bps": np.nan}
        if d != 0:
            mt = m & trad
            r = data["long_ret"][mt] if d > 0 else data["short_ret"][mt]
            r = r[np.isfinite(r)]
            if len(r):
                row["dir_net_bps"] = float((r - cost).mean() * 1e4)
        rows.append(row)
    df = pd.DataFrame(rows)
    df["edge_pp"] = np.where(df["dir"] > 0, df["p_up"] - df["p_down"],
                             np.where(df["dir"] < 0, df["p_down"] - df["p_up"], np.nan)) * 100
    df["edge_pp"] -= np.where(df["dir"] > 0, (base_up - base_dn) * 100,
                              np.where(df["dir"] < 0, (base_dn - base_up) * 100, 0))
    return df


def combine(train: pd.DataFrame, val: pd.DataFrame, min_fires: int = 200) -> pd.DataFrame:
    t = train.set_index("setup")
    v = val.set_index("setup")
    out = pd.DataFrame({
        "dir": t["dir"],
        "fires_train": t["fires"],
        "edge_pp_train": t["edge_pp"].round(2),
        "net_bps_train": t["dir_net_bps"].round(1),
        "fires_val": v["fires"],
        "edge_pp_val": v["edge_pp"].round(2),
        "net_bps_val": v["dir_net_bps"].round(1),
    })
    # Too few examples = noise. Require enough fires in both splits before trusting the edge.
    enough = (out["fires_train"] >= min_fires) & (out["fires_val"] >= min_fires // 2)
    good = (out["edge_pp_train"] > 0) & (out["edge_pp_val"] > 0)
    out["holds_up"] = np.where(out["dir"] == 0, "-", np.where(~enough, "too few", np.where(good, "YES", "no")))
    return out.reset_index()


# ---------------------------------------------------------------- market structure report

def _rate_table(df: pd.DataFrame, by: str, label: str, positive: int = 1) -> pd.DataFrame:
    d = df[df[label] >= 0]
    g = d.groupby(by, observed=True)[label]
    return pd.DataFrame({"days_or_events": g.size(), f"rate": g.apply(lambda x: (x == positive).mean()).round(3)})


def structure_report(frames: dict[str, pd.DataFrame], split, costs: Costs = Costs()) -> dict[str, pd.DataFrame]:
    """Break and touch-event statistics, train vs validation. No model involved."""
    rows = []
    for name, f in frames.items():
        f = f.copy()
        f["symbol"] = name
        f["split"] = split.assign(f["date"]).to_numpy()
        rows.append(f)
    df = pd.concat(rows, ignore_index=True)
    df = df[df["split"].isin(["train", "val"])]
    t = pd.to_datetime(df["ts"])
    df["session"] = pd.cut(t.dt.hour * 60 + t.dt.minute, [0, 11 * 60, 13 * 60 + 30, 24 * 60],
                           labels=["open-11:00", "11:00-13:30", "13:30-close"], right=False)
    df["gap"] = pd.cut(df["gap_pct"], [-100, -0.5, -0.1, 0.1, 0.5, 100],
                       labels=["gap down >0.5%", "small gap down", "flat open", "small gap up", "gap up >0.5%"])
    has_vix = df["vix_available"].max() > 0
    out: dict[str, pd.DataFrame] = {}

    # At the first bar of each day: will the rest of the day break PDH / PDL?
    first = df[df["first_bar"] == 1]
    if has_vix:
        first = first.assign(vix_pdh=pd.cut(first["vix_sigmas_to_pdh"], [-0.01, 0.5, 1, 1.5, 2, 100],
                                            labels=["<0.5 sigma", "0.5-1", "1-1.5", "1.5-2", ">2 sigma"]),
                             vix_pdl=pd.cut(first["vix_sigmas_to_pdl"], [-0.01, 0.5, 1, 1.5, 2, 100],
                                            labels=["<0.5 sigma", "0.5-1", "1-1.5", "1.5-2", ">2 sigma"]))
    for lab, nm in (("brk_hi", "PDH"), ("brk_lo", "PDL")):
        parts = {s: _rate_table(first[first["split"] == s], "gap", lab) for s in ("train", "val")}
        out[f"break_{nm}_by_gap"] = parts["train"].join(parts["val"], lsuffix="_train", rsuffix="_val")
        if has_vix:
            col = "vix_pdh" if nm == "PDH" else "vix_pdl"
            parts = {s: _rate_table(first[first["split"] == s], col, lab) for s in ("train", "val")}
            out[f"break_{nm}_by_vix_distance"] = parts["train"].join(parts["val"], lsuffix="_train", rsuffix="_val")

    # Touch events: continuation / rejection / chop
    ev = df[df["ev_label"] >= 0].copy()
    ev["level"] = np.where(ev["ev_side"] > 0, "PDH", "PDL")
    ev["outcome"] = ev["ev_label"].map({0: "chop", 1: "continue", 2: "reject"})
    for by in ("level", "session", "gap"):
        tab = ev.groupby(["split", by], observed=True)["outcome"].value_counts(normalize=True).unstack().fillna(0).round(3)
        tab["events"] = ev.groupby(["split", by], observed=True).size()
        out[f"events_by_{by}"] = tab
    if has_vix:
        ev["vix_bucket"] = pd.qcut(ev["vix_level"], 4, labels=["low VIX", "mid-low", "mid-high", "high VIX"],
                                   duplicates="drop")
        tab = ev.groupby(["split", "vix_bucket"], observed=True)["outcome"].value_counts(normalize=True).unstack().fillna(0).round(3)
        tab["events"] = ev.groupby(["split", "vix_bucket"], observed=True).size()
        out["events_by_vix"] = tab

    cost = costs.round_trip_fraction()
    trad = ev[~ev["symbol"].str.upper().str.contains("INDEX")]
    bt = []
    for s in ("train", "val"):
        e = trad[trad["split"] == s]
        for plan, col in (("trade every breakout (continue)", "ev_cont_ret"), ("fade every touch (reject)", "ev_rej_ret")):
            r = e[col].dropna()
            bt.append({"split": s, "plan": plan, "trades": len(r), "win": round(float((r - cost > 0).mean()), 3) if len(r) else np.nan,
                       "gross_bps": round(float(r.mean() * 1e4), 1) if len(r) else np.nan,
                       "net_bps": round(float((r - cost).mean() * 1e4), 1) if len(r) else np.nan})
    out["event_trades"] = pd.DataFrame(bt)
    return out
