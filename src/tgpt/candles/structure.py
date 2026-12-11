"""Market structure: features (what is known at bar t) and labels (what happened after t).

Features (inputs, use only bars <= t):
  dist_dayhi_atr / dist_daylo_atr   close vs today's high/low so far, in ATRs
  day_range_atr / prev_range_atr    today's range so far, yesterday's range
  pdh_broken / pdl_broken           has today already traded beyond yesterday's high/low?
  vix_*                             India VIX: level, implied move for the REST of the day,
                                    and how many implied sigmas price needs to reach PDH / PDL
Labels (targets, look ahead within the same day only):
  brk_hi / brk_lo    will the rest of today break yesterday's high / low? (-1 if already broken)
  ev_label           at the FIRST approach of PDH or PDL today (within 0.3 ATR), measured from that
                     bar's close over the next 2 hours: 1 continuation (2.5 ATR further in the
                     level's direction), 2 rejection (2.5 ATR back the other way), 0 chop, -1 none
  ev_side            +1 event at PDH, -1 at PDL, 0 none
  ev_cont_ret / ev_rej_ret   gross return of trading the breakout / the reversal from that event
  near_level         bar is close to PDH/PDL/opening range (these bars get extra weight)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

STRUCT_FEATURES = [
    "dist_dayhi_atr", "dist_daylo_atr", "day_range_atr", "prev_range_atr", "pdh_broken", "pdl_broken",
    "vix_available", "vix_level", "vix_rem_move_atr", "vix_sigmas_to_pdh", "vix_sigmas_to_pdl",
]

APPROACH_ATR = 0.3   # within this distance of PDH/PDL counts as an approach
CONT_ATR = 2.5       # continuation = travels 2.5 ATR beyond the level ...
REJ_ATR = 2.5        # ... rejection = falls back 2.5 ATR the other way first (big moves, so costs matter less)
EVENT_HORIZON_MULT = 2  # events are judged over 2x the normal label horizon (2 hours on 5-min bars)
NEAR_ATR = 0.5       # bars within this of a key level get extra training weight


def add_structure_features(df: pd.DataFrame, bar_minutes: int, vix: pd.DataFrame | None = None) -> pd.DataFrame:
    out = df.copy()
    c, a = out["close"], out["atr"].replace(0, np.nan)
    day = out["date"]
    day_hi = out.groupby("date")["high"].cummax()
    day_lo = out.groupby("date")["low"].cummin()
    out["dist_dayhi_atr"] = ((c - day_hi) / a).clip(-20, 20)
    out["dist_daylo_atr"] = ((c - day_lo) / a).clip(-20, 20)
    out["day_range_atr"] = ((day_hi - day_lo) / a).clip(0, 40)
    out["prev_range_atr"] = ((out["pdh"] - out["pdl"]) / a).clip(0, 60)
    out["pdh_broken"] = (day_hi > out["pdh"]).astype(float)
    out["pdl_broken"] = (day_lo < out["pdl"]).astype(float)

    if vix is not None and not vix.empty:
        v = vix[["ts", "close"]].rename(columns={"close": "vix"}).sort_values("ts")
        merged = pd.merge_asof(out[["ts"]].sort_values("ts"), v, on="ts", direction="backward")
        out["vix_level"] = merged["vix"].to_numpy()
        t = pd.to_datetime(out["ts"])
        minutes_left = (15 * 60 + 30) - (t.dt.hour * 60 + t.dt.minute + bar_minutes)  # after this bar closes
        frac_left = (minutes_left.clip(lower=0) / 375).to_numpy()
        sigma_rem = out["vix_level"] / 100 / np.sqrt(252) * np.sqrt(frac_left) * c   # rupees / points
        out["vix_available"] = out["vix_level"].notna().astype(float)
        out["vix_rem_move_atr"] = (sigma_rem / a).clip(0, 50)
        s = sigma_rem.replace(0, np.nan)
        out["vix_sigmas_to_pdh"] = ((out["pdh"] - c).clip(lower=0) / s).clip(0, 10)
        out["vix_sigmas_to_pdl"] = ((c - out["pdl"]).clip(lower=0) / s).clip(0, 10)
    else:
        for col in ["vix_available", "vix_level", "vix_rem_move_atr", "vix_sigmas_to_pdh", "vix_sigmas_to_pdl"]:
            out[col] = 0.0
    for col in STRUCT_FEATURES:
        out[col] = out[col].replace([np.inf, -np.inf], np.nan).fillna(0).astype("float32")
    return out


def _directional_trade(o, h, l, c, day, a, i_ok, direction, tp_atr, sl_atr, horizon):
    """Gross return of entering at next open in `direction` with tp/sl in ATRs; stop wins ties."""
    n = len(o)
    entry = np.full(n, np.nan)
    entry[:-1] = o[1:]
    tp = entry + direction * tp_atr * a
    sl = entry - direction * sl_atr * a
    ret = np.full(n, np.nan)
    last = np.full(n, np.nan)
    done = ~i_ok
    for k in range(1, horizon + 1):
        idx = np.minimum(np.arange(n) + k, n - 1)
        act = ~done & (np.arange(n) + k < n) & (day[idx] == day)
        if not act.any():
            break
        if direction > 0:
            hit_tp, hit_sl = act & (h[idx] >= tp), act & (l[idx] <= sl)
        else:
            hit_tp, hit_sl = act & (l[idx] <= tp), act & (h[idx] >= sl)
        stop = hit_sl
        win = hit_tp & ~hit_sl
        ret[stop] = direction * (sl[stop] / entry[stop] - 1)
        ret[win] = direction * (tp[win] / entry[win] - 1)
        done |= hit_tp | hit_sl
        still = act & ~(hit_tp | hit_sl)
        last[still] = c[idx][still]
    to = i_ok & np.isnan(ret)
    ret[to] = direction * (last[to] / entry[to] - 1)
    return ret


def structure_labels(df: pd.DataFrame, horizon: int = 12) -> pd.DataFrame:
    horizon = horizon * EVENT_HORIZON_MULT
    n = len(df)
    day = df["date"].to_numpy()
    o, h, l, c = (df[k].to_numpy(dtype="float64") for k in ("open", "high", "low", "close"))
    a = df["atr"].to_numpy(dtype="float64")
    pdh, pdl = df["pdh"].to_numpy(dtype="float64"), df["pdl"].to_numpy(dtype="float64")

    # Rest-of-day maxima/minima strictly AFTER bar t (same day).
    s = pd.DataFrame({"date": day, "h": h, "l": l})
    rev = s.iloc[::-1]
    fut_hi = rev.groupby("date")["h"].cummax().iloc[::-1].groupby(s["date"]).shift(-1).to_numpy()
    fut_lo = rev.groupby("date")["l"].cummin().iloc[::-1].groupby(s["date"]).shift(-1).to_numpy()
    day_hi = s.groupby("date")["h"].cummax().to_numpy()
    day_lo = s.groupby("date")["l"].cummin().to_numpy()

    has_next = np.zeros(n, dtype=bool)
    has_next[:-1] = day[1:] == day[:-1]
    ok = has_next & np.isfinite(a) & (a > 0)

    brk_hi = np.where(ok & np.isfinite(pdh) & (day_hi <= pdh), (fut_hi > pdh).astype(int), -1)
    brk_lo = np.where(ok & np.isfinite(pdl) & (day_lo >= pdl), (fut_lo < pdl).astype(int), -1)

    # First approach of PDH (from below) / PDL (from above) each day.
    prev_day_hi = pd.Series(day_hi).groupby(day).shift(1).to_numpy()
    prev_day_lo = pd.Series(day_lo).groupby(day).shift(1).to_numpy()
    near_hi_now = h >= pdh - APPROACH_ATR * a
    near_lo_now = l <= pdl + APPROACH_ATR * a
    first_hi = ok & np.isfinite(pdh) & near_hi_now & ~(np.nan_to_num(prev_day_hi, nan=-np.inf) >= pdh - APPROACH_ATR * a)
    first_lo = ok & np.isfinite(pdl) & near_lo_now & ~(np.nan_to_num(prev_day_lo, nan=np.inf) <= pdl + APPROACH_ATR * a)
    first_lo &= ~first_hi  # rare tie: a bar touching both counts as a PDH event

    ev_side = np.where(first_hi, 1, np.where(first_lo, -1, 0)).astype("int8")
    ev_label = np.full(n, -1, dtype="int8")
    # Measured from the event bar's close (not the level itself), so pure noise gives equal continue/reject
    # odds and any imbalance in real data is a real effect, not an artefact of where the bar closed.
    lvl = c
    decided = ev_side == 0
    ev_label[~decided] = 0
    for k in range(1, horizon + 1):
        idx = np.minimum(np.arange(n) + k, n - 1)
        act = ~decided & (np.arange(n) + k < n) & (day[idx] == day)
        if not act.any():
            break
        up_far = h[idx] >= lvl + CONT_ATR * a
        dn_far = l[idx] <= lvl - REJ_ATR * a
        dn_far_lo = l[idx] <= lvl - CONT_ATR * a
        up_far_lo = h[idx] >= lvl + REJ_ATR * a
        cont = np.where(ev_side == 1, up_far & ~dn_far, dn_far_lo & ~up_far_lo) & act
        rej = np.where(ev_side == 1, dn_far & ~up_far, up_far_lo & ~dn_far_lo) & act
        both = np.where(ev_side == 1, up_far & dn_far, dn_far_lo & up_far_lo) & act
        ev_label[cont] = 1
        ev_label[rej] = 2
        decided |= cont | rej | both  # both in one bar: stays chop (0), can't tell the order

    side = ev_side.astype(float)
    i_ok = ok & (ev_side != 0)
    long_c = _directional_trade(o, h, l, c, day, a, i_ok & (ev_side == 1), +1, CONT_ATR, REJ_ATR, horizon)
    short_c = _directional_trade(o, h, l, c, day, a, i_ok & (ev_side == -1), -1, CONT_ATR, REJ_ATR, horizon)
    short_r = _directional_trade(o, h, l, c, day, a, i_ok & (ev_side == 1), -1, REJ_ATR, CONT_ATR, horizon)
    long_r = _directional_trade(o, h, l, c, day, a, i_ok & (ev_side == -1), +1, REJ_ATR, CONT_ATR, horizon)
    ev_cont = np.where(side > 0, long_c, np.where(side < 0, short_c, np.nan))
    ev_rej = np.where(side > 0, short_r, np.where(side < 0, long_r, np.nan))

    levels = np.vstack([pdh, pdl, df["orh"].to_numpy(dtype="float64"), df["orl"].to_numpy(dtype="float64")])
    dist = np.abs(c[None, :] - np.nan_to_num(levels, nan=np.inf)).min(axis=0) if n else np.zeros(0)
    near = (dist <= NEAR_ATR * np.nan_to_num(a, nan=0)) | (ev_side != 0)

    return pd.DataFrame({
        "brk_hi": brk_hi.astype("int8"), "brk_lo": brk_lo.astype("int8"),
        "ev_label": ev_label, "ev_side": ev_side,
        "ev_cont_ret": ev_cont.astype("float32"), "ev_rej_ret": ev_rej.astype("float32"),
        "near_level": near.astype("int8"),
    }, index=df.index)
