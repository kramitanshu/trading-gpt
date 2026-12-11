"""Candle tokenizer: each bar becomes one 'word' from a small vocabulary of candle shapes.

token = (move bucket) x (range bucket) x (volume bucket)
  move   : close-to-close change in ATRs, 9 buckets (big down ... flat ... big up)
  range  : high-low in ATRs, 4 buckets (tiny ... wide)
  volume : vs its 20-bar average, 3 buckets (quiet, normal, heavy); indices always 'normal'
Bucket edges are quantiles fitted on the TRAIN split only, so each bucket is equally common there.
Token 0 is reserved for 'unknown' (warm-up bars with no ATR yet).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

N_MOVE, N_RANGE, N_VOL = 9, 4, 3
VOCAB = 1 + N_MOVE * N_RANGE * N_VOL  # 109


def _edges(x: np.ndarray, n: int) -> list[float]:
    x = x[np.isfinite(x)]
    qs = np.quantile(x, np.linspace(0, 1, n + 1)[1:-1]) if len(x) else np.zeros(n - 1)
    return [float(q) for q in qs]


@dataclass
class CandleTokenizer:
    move_edges: list[float]
    range_edges: list[float]
    vol_edges: list[float]

    @classmethod
    def fit(cls, df: pd.DataFrame) -> "CandleTokenizer":
        vol = df.loc[df["is_index"] == 0, "vol_rel"].to_numpy()
        return cls(
            move_edges=_edges(df["ret_atr"].to_numpy(), N_MOVE),
            range_edges=_edges(df["range_atr"].to_numpy(), N_RANGE),
            vol_edges=_edges(vol, N_VOL) if len(vol) else [-0.3, 0.3],
        )

    def encode(self, df: pd.DataFrame) -> np.ndarray:
        m = np.digitize(df["ret_atr"].to_numpy(), self.move_edges)
        r = np.digitize(df["range_atr"].to_numpy(), self.range_edges)
        v = np.digitize(df["vol_rel"].to_numpy(), self.vol_edges)
        v = np.where(df["is_index"].to_numpy() == 1, N_VOL // 2, v)
        tok = 1 + (m * N_RANGE + r) * N_VOL + v
        unknown = ~np.isfinite(df["ret_atr"].to_numpy()) | ~np.isfinite(df["range_atr"].to_numpy())
        return np.where(unknown, 0, tok).astype("int16")

    def describe(self, token: int) -> str:
        if token == 0:
            return "unknown"
        t = token - 1
        v, t = t % N_VOL, t // N_VOL
        r, m = t % N_RANGE, t // N_RANGE
        return f"move {m - N_MOVE // 2:+d}, range {r}, volume {['quiet', 'normal', 'heavy'][v]}"

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, s: str) -> "CandleTokenizer":
        return cls(**json.loads(s))
