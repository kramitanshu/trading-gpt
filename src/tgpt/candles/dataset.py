"""Step 2: turn feature files into train/val/test arrays the model can read.

Saved per split (data/dataset/<tag>/<split>.npz):
  tokens   [N]    candle token ids
  feats    [N,F]  standardized candle features (model A and B)
  setups   [N,S]  book setup flags (model B only)
  label    [N]    0 flat / 1 up / 2 down / -1 none
  long_ret, short_ret [N]  gross trade returns for the backtest
  ts [N], sym [N], tradable [N]
  seg_start, seg_end      contiguous runs of one symbol (windows never cross symbols)
Normalization stats and tokenizer bucket edges come from TRAIN ONLY.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from tgpt.candles.features import CANDLE_FEATURES
from tgpt.candles.structure import STRUCT_FEATURES
from tgpt.candles.setups import SETUPS
from tgpt.candles.split import Split, make_split
from tgpt.candles.tokenizer import VOCAB, CandleTokenizer

SPLITS = ("train", "val", "test")
FEATURES = CANDLE_FEATURES + STRUCT_FEATURES
STRUCT_ARRAYS = {"brk_hi": "int8", "brk_lo": "int8", "ev_label": "int8", "ev_side": "int8",
                 "ev_cont_ret": "float32", "ev_rej_ret": "float32", "near_level": "int8"}


def build_dataset(frames: dict[str, pd.DataFrame], out_dir: Path, build_cfg: dict,
                  train: float = 0.5, val: float = 0.3) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    symbols = sorted(frames)
    all_dates = pd.concat([f["date"] for f in frames.values()])
    split = make_split(all_dates, train, val)
    parts = {s: {} for s in SPLITS}
    for name in symbols:
        f = frames[name]
        which = split.assign(f["date"])
        for s in SPLITS:
            parts[s][name] = f[which == s].reset_index(drop=True)

    train_df = pd.concat(parts["train"].values(), ignore_index=True)
    tok = CandleTokenizer.fit(train_df)
    mu = train_df[FEATURES].mean().fillna(0)
    sd = train_df[FEATURES].std().replace(0, 1).fillna(1)
    setup_names = list(SETUPS)

    meta = {
        "build": build_cfg,
        "symbols": symbols,
        "split": {"train_end": str(split.train_end), "val_end": str(split.val_end),
                  "train_frac": train, "val_frac": val},
        "features": FEATURES,
        "setups": setup_names,
        "setup_direction": SETUPS,
        "vocab": VOCAB,
        "tokenizer": json.loads(tok.to_json()),
        "norm": {"mean": mu.to_dict(), "std": sd.to_dict()},
        "rows": {},
        "label_counts": {},
    }

    for s in SPLITS:
        arrays = {k: [] for k in ("tokens", "feats", "setups", "label", "long_ret", "short_ret", "ts", "sym",
                                  "tradable", *STRUCT_ARRAYS)}
        seg_start, seg_end, pos = [], [], 0
        for sid, name in enumerate(symbols):
            df = parts[s][name]
            if df.empty:
                continue
            feats = ((df[FEATURES] - mu) / sd).fillna(0).clip(-8, 8).to_numpy("float32")
            arrays["tokens"].append(tok.encode(df))
            arrays["feats"].append(feats)
            arrays["setups"].append(df[setup_names].to_numpy("int8"))
            arrays["label"].append(df["label"].to_numpy("int8"))
            arrays["long_ret"].append(df["long_ret"].to_numpy("float32"))
            arrays["short_ret"].append(df["short_ret"].to_numpy("float32"))
            # epoch nanoseconds, UTC (parquet may store micro/milliseconds, so force the unit)
            ts = pd.to_datetime(df["ts"], utc=True).dt.as_unit("ns")
            arrays["ts"].append(ts.astype("int64").to_numpy())
            arrays["sym"].append(np.full(len(df), sid, dtype="int16"))
            arrays["tradable"].append(np.full(len(df), 0 if "INDEX" in name.upper() else 1, dtype="int8"))
            for k, dt in STRUCT_ARRAYS.items():
                arrays[k].append(df[k].to_numpy(dt))
            seg_start.append(pos)
            pos += len(df)
            seg_end.append(pos)
        out = {k: np.concatenate(v) if v else np.zeros(0) for k, v in arrays.items()}
        out["seg_start"] = np.array(seg_start, dtype="int64")
        out["seg_end"] = np.array(seg_end, dtype="int64")
        np.savez_compressed(out_dir / f"{s}.npz", **out)
        meta["rows"][s] = int(pos)
        lab = out["label"]
        meta["label_counts"][s] = {n: int((lab == i).sum()) for i, n in enumerate(["flat", "up", "down"])}
        ev = out["ev_label"]
        meta.setdefault("event_counts", {})[s] = {n: int((ev == i).sum()) for i, n in enumerate(["chop", "continue", "reject"])}
        meta.setdefault("break_rates", {})[s] = {
            "pdh": float((out["brk_hi"] == 1).sum() / max(1, (out["brk_hi"] >= 0).sum())),
            "pdl": float((out["brk_lo"] == 1).sum() / max(1, (out["brk_lo"] >= 0).sum())),
        }

    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, default=str))
    return meta


def load_split(out_dir: Path, split: str) -> dict[str, np.ndarray]:
    path = out_dir / f"{split}.npz"
    if not path.exists():
        raise SystemExit(f"Missing {path}. Run: python -m tgpt dataset-build")
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def load_meta(out_dir: Path) -> dict:
    return json.loads((out_dir / "meta.json").read_text())
