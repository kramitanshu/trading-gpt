"""Parquet storage: one file per (symbol, resolution, chunk), so downloads can resume."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pandas as pd

from tgpt.fyers.history import CANDLE_COLUMNS


def safe_symbol(symbol: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", symbol)


class CandleStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _dir(self, symbol: str, resolution: str) -> Path:
        return self.root / "candles" / f"res_{resolution}" / safe_symbol(symbol)

    def chunk_path(self, symbol: str, resolution: str, frm: date, to: date) -> Path:
        return self._dir(symbol, resolution) / f"{frm.isoformat()}_{to.isoformat()}.parquet"

    def has_chunk(self, symbol: str, resolution: str, frm: date, to: date, today: date) -> bool:
        """A chunk counts as done only if it exists and ended before today (today's data is still growing)."""
        return to < today and self.chunk_path(symbol, resolution, frm, to).exists()

    def write_chunk(self, df: pd.DataFrame, symbol: str, resolution: str, frm: date, to: date) -> Path:
        path = self.chunk_path(symbol, resolution, frm, to)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(path)  # atomic: a crash never leaves a half-written chunk that looks finished
        return path

    def load(self, symbol: str, resolution: str) -> pd.DataFrame:
        files = sorted(self._dir(symbol, resolution).glob("*.parquet"))
        frames = [pd.read_parquet(f) for f in files]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return pd.DataFrame(columns=CANDLE_COLUMNS)
        df = pd.concat(frames, ignore_index=True)
        return df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)

    def clean_path(self, symbol: str, resolution: str) -> Path:
        return self.root / "clean" / f"res_{resolution}" / f"{safe_symbol(symbol)}.parquet"

    def write_clean(self, df: pd.DataFrame, symbol: str, resolution: str) -> Path:
        path = self.clean_path(symbol, resolution)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(path)
        return path

    def load_clean(self, symbol: str, resolution: str) -> pd.DataFrame:
        """Training-ready data written by `python -m tgpt clean-data`."""
        return pd.read_parquet(self.clean_path(symbol, resolution))

    def symbols(self, resolution: str) -> list[str]:
        base = self.root / "candles" / f"res_{resolution}"
        return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.exists() else []
