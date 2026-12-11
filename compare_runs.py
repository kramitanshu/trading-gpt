import sys
import pandas as pd

a = pd.read_csv(f"{sys.argv[1]}/tf_5/trades.csv")
b = pd.read_csv(f"{sys.argv[2]}/tf_5/trades.csv")
k = ["day", "typ", "strike", "entry_at"]
gone = a.merge(b[k], on=k, how="left", indicator=True).query("_merge == 'left_only'")
new = b.merge(a[k], on=k, how="left", indicator=True).query("_merge == 'left_only'")
print(f"in {sys.argv[1]} only: {len(gone)} trades, NET Rs {gone['net_rs'].sum():,.0f}")
print(f"in {sys.argv[2]} only: {len(new)} trades, NET Rs {new['net_rs'].sum():,.0f}")
print("\nbiggest winners removed:")
print(gone.nlargest(8, "net_rs")[["day", "typ", "strike", "entry_at", "entry", "net_rs"]].to_string(index=False))