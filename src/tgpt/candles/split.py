"""Date-based 50/30/20 split shared by ALL symbols, so no day ever appears in two splits.

Labels never cross a day boundary, so splitting on whole days means nothing from the future
split can leak into the past one.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd


@dataclass(frozen=True)
class Split:
    train_end: date   # last day in train
    val_end: date     # last day in validation; test = everything after

    def assign(self, dates: pd.Series) -> pd.Series:
        d = pd.to_datetime(dates).dt.date
        return pd.Series(["train" if x <= self.train_end else "val" if x <= self.val_end else "test" for x in d],
                         index=dates.index)


def make_split(all_dates, train: float = 0.5, val: float = 0.3) -> Split:
    days = sorted(set(all_dates))
    if len(days) < 10:
        raise ValueError("Need at least 10 trading days to split")
    i_train = max(0, int(len(days) * train) - 1)
    i_val = max(i_train + 1, int(len(days) * (train + val)) - 1)
    return Split(train_end=days[i_train], val_end=days[i_val])
