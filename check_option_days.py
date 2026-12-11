# check_option_days.py - read-only: how many trading days does each downloaded expiry hold?
#   python check_option_days.py BSE:SENSEX-INDEX
# Flags expiries whose contracts hold fewer than 4 days (e.g. files left from a --days-before 3 run).
import sys
from pathlib import Path

import pandas as pd

und = sys.argv[1] if len(sys.argv) > 1 else "BSE:SENSEX-INDEX"
folder = Path("data") / "options" / und.replace(":", "_")
rows = []
for exp in sorted(p for p in folder.iterdir() if p.is_dir()):
    days = []
    for f in sorted(exp.glob("*.parquet"))[:40]:          # a sample of contracts is enough
        df = pd.read_parquet(f)                           # "no data" files are empty, without a ts column
        if len(df) and "ts" in df.columns:
            days.append(pd.to_datetime(df["ts"]).dt.date.nunique())
    rows.append({"expiry": exp.name, "files": len(list(exp.glob("*.parquet"))),
                 "most days": max(days) if days else 0, "typical days": int(pd.Series(days).median()) if days else 0})
t = pd.DataFrame(rows)
print(t["typical days"].value_counts().sort_index().rename("expiries with N typical days").to_string())
short = t[t["typical days"] < 4]
print(f"\n{len(t)} expiries, {len(short)} with fewer than 4 days per contract")
if len(short):
    print(short.to_string(index=False))