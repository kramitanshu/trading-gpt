import re
from pathlib import Path
import pandas as pd

ROOT = Path("data/options/NSE_NIFTY50-INDEX")
pat = re.compile(r"(\d{5})(CE|PE)$")   # strike (5 digits) + CE/PE at the end of the name

rows, unmatched = [], []
for exp_dir in sorted(p for p in ROOT.iterdir() if p.is_dir()):
    strikes = {"CE": set(), "PE": set()}
    for f in exp_dir.glob("*.parquet"):
        m = pat.search(f.stem)
        if m:
            strikes[m.group(2)].add(int(m.group(1)))
        else:
            unmatched.append(f.name)
    for typ, s in strikes.items():
        if not s:
            continue
        lo, hi = min(s), max(s)
        missing = [k for k in range(lo, hi + 50, 50) if k not in s]
        rows.append({"expiry": exp_dir.name, "typ": typ, "count": len(s),
                     "lowest": lo, "highest": hi, "missing_50s": len(missing)})

df = pd.DataFrame(rows)
print(df.to_string(index=False))
print("\nfiles whose name didn't match:", len(unmatched), unmatched[:3])