import math
from dataclasses import dataclass
from datetime import date, time


import pandas as pd

STRIKE_STEP = 50          # Nifty strikes are 50 points apart (Sensex: 100, pass step=100)
SETUP_TIME = time(9, 45)  # Rule 1: calculate at 09:45


@dataclass
class DaySetup:
    day: date
    spot: float
    vix: float
    day_range: float      # R
    ce_strike: int
    pe_strike: int


def value_at(df_1min: pd.DataFrame, day: date, at: time) -> float:
    """Last price known at `at`: the close of the last candle that finished before it."""
    ts = pd.to_datetime(df_1min["ts"])
    mask = (ts.dt.date == day) & (ts.dt.time < at)
    if not mask.any():
        raise ValueError(f"No data before {at} on {day}")
    return float(df_1min.loc[mask, "close"].iloc[-1])


def round_down(price: float, step: int = STRIKE_STEP) -> int:
    """Rule 1: always the lower strike. 26255 -> 26250, 25885 -> 25850."""
    return int(math.floor(price / step) * step)

def round_up(price: float, step: int = STRIKE_STEP) -> int:
    """PE side: the strike just above, i.e. closer to spot. 25979 -> 26000."""
    return int(math.ceil(price / step) * step)

def day_setup(spot_1min: pd.DataFrame, vix_1min: pd.DataFrame, day: date, step: int = STRIKE_STEP) -> DaySetup:
    spot = value_at(spot_1min, day, SETUP_TIME)
    vix = value_at(vix_1min, day, SETUP_TIME)
    day_range = spot * vix / 100 / math.sqrt(252)
    return DaySetup(
        day=day, spot=spot, vix=vix, day_range=day_range,
        ce_strike=round_down(spot + day_range / 2, step),
        pe_strike=round_up(spot - day_range / 2, step),
    )