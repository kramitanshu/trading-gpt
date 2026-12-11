"""TGPT's opinion at every 5-minute index bar, saved so option trades can be filtered by it.

For each index bar (decision at its close): probability the rest of the day breaks yesterday's
high / low, up / down for the next hour, and continue / reject at a level event.
Predictions on the TRAIN period are in-sample (the model saw those days): only judge the
filter on validation (and, once, test) trades.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import torch

from tgpt.candles.dataset import load_meta, load_split
from tgpt.candles.evaluate import predict_all
from tgpt.candles.train import load_model, pick_device


def predict_symbol(data_dir: Path, run_dir: Path, symbol: str, device_name: str = "auto") -> pd.DataFrame:
    meta = load_meta(data_dir)
    name = symbol.replace(":", "_")
    if name not in meta["symbols"]:
        raise SystemExit(f"{symbol} is not in the dataset ({meta['symbols']}). Rebuild candles/dataset with it.")
    sid = meta["symbols"].index(name)
    device = pick_device(device_name)
    model = load_model(run_dir, device)
    frames = []
    for split in ("train", "val", "test"):
        d = load_split(data_dir, split)
        m = d["sym"] == sid
        if not m.any():
            continue
        a, b = np.flatnonzero(m)[[0, -1]]
        sub = {k: (v[a:b + 1] if isinstance(v, np.ndarray) and v.ndim >= 1 and len(v) == len(d["sym"]) else v)
               for k, v in d.items()}
        sub["seg_start"], sub["seg_end"] = np.array([0]), np.array([b - a + 1])
        p = predict_all(model, sub, device)
        frames.append(pd.DataFrame({
            "bar_ts": pd.to_datetime(sub["ts"], utc=True).tz_convert("Asia/Kolkata"),
            "split": split,
            "p_break_high": p["break_hi"][:, 1], "p_break_low": p["break_lo"][:, 1],
            "p_up": p["decision"][:, 1], "p_down": p["decision"][:, 2],
            "p_continue": p["event"][:, 1], "p_reject": p["event"][:, 2],
        }))
    out = pd.concat(frames, ignore_index=True)
    out["signal_ts"] = out["bar_ts"] + pd.Timedelta(minutes=int(meta["build"]["timeframe"]))  # known at bar close
    return out
