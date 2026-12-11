from datetime import date
from pathlib import Path

from tgpt.fyers.store import CandleStore
from tgpt.strategy.day_setup import day_setup
from tgpt.strategy.strike_trail import trail_strikes

store = CandleStore(Path("data"))
spot = store.load_clean("NSE:NIFTY50-INDEX", "1")
vix = store.load_clean("NSE:INDIAVIX-INDEX", "1")

for d in [date(2026, 11, 19), date(2026, 11, 20)]:
    setup = day_setup(spot, vix, d)
    print(d, "09:45 strikes -> CE", setup.ce_strike, "PE", setup.pe_strike)
    for w in trail_strikes(spot, d, setup.ce_strike, setup.pe_strike):
        print("   ", w)