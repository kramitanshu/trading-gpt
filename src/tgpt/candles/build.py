"""Step 1: clean 1-min candles -> N-min bars with features, setup flags and labels (one file per symbol)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from tgpt.candles.bars import resample
from tgpt.candles.features import add_features
from tgpt.candles.labels import triple_barrier
from tgpt.candles.setups import SETUPS, detect
from tgpt.candles.structure import add_structure_features, structure_labels


@dataclass(frozen=True)
class BuildConfig:
    timeframe: int = 5          # minutes per bar
    barrier_atr: float = 1.5    # label barrier, in ATRs
    horizon: int = 12           # bars to wait for a barrier (12 x 5 min = 1 hour)

    @property
    def bars_per_day(self) -> int:
        return 375 // self.timeframe

    @property
    def tag(self) -> str:
        return f"tf{self.timeframe}"


def is_index_symbol(name: str) -> bool:
    return "INDEX" in name.upper()


VIX_NAME = "NSE_INDIAVIX-INDEX"


def is_vix(name: str) -> bool:
    return "INDIAVIX" in name.upper()


def build_symbol(clean_1min: pd.DataFrame, name: str, cfg: BuildConfig,
                 vix_1min: pd.DataFrame | None = None) -> pd.DataFrame:
    bars = resample(clean_1min, cfg.timeframe)
    df = add_features(bars, is_index_symbol(name), cfg.bars_per_day)
    vix = resample(vix_1min, cfg.timeframe) if vix_1min is not None and not vix_1min.empty else None
    df = add_structure_features(df, cfg.timeframe, vix)
    df = pd.concat([df, detect(df), triple_barrier(df, cfg.barrier_atr, cfg.horizon),
                    structure_labels(df, cfg.horizon)], axis=1)
    df.insert(0, "symbol", name)
    return df


def features_path(root: Path, cfg: BuildConfig, name: str) -> Path:
    return root / "features" / cfg.tag / f"{name}.parquet"


def load_all(root: Path, cfg: BuildConfig) -> dict[str, pd.DataFrame]:
    folder = root / "features" / cfg.tag
    if not folder.exists():
        raise SystemExit(f"No features in {folder}. Run: python -m tgpt candles-build --timeframe {cfg.timeframe}")
    return {p.stem: pd.read_parquet(p) for p in sorted(folder.glob("*.parquet"))}


__all__ = ["BuildConfig", "build_symbol", "features_path", "load_all", "SETUPS"]
