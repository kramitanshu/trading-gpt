"""Command line:  python -m tgpt <command> --help"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from tgpt.config import PLAN_INTRADAY_YEARS, PLAN_LIMITS, data_dir, project_root

IST = ZoneInfo("Asia/Kolkata")


def _today() -> date:
    return datetime.now(IST).date()


def _read_symbols(args) -> list[str]:
    """--symbols wins; the symbols file is used only when no symbols are typed."""
    symbols = list(args.symbols or [])
    if not symbols and args.symbols_file:
        for line in Path(args.symbols_file).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                symbols.append(line)
    if not symbols:
        raise SystemExit("Give --symbols or --symbols-file")
    return list(dict.fromkeys(symbols))


def cmd_fyers_login(args) -> None:
    from tgpt.config import FyersConfig
    from tgpt.fyers import auth

    cfg = FyersConfig.from_env()
    url, state = auth.login_url(cfg)
    print("1) Open this URL, log in to Fyers:\n\n" + url + "\n")
    print("2) After login you land on your redirect URL. Copy that whole URL from the address bar.")
    pasted = input("Paste it here: ")
    token = auth.exchange_code(cfg, auth.extract_auth_code(pasted, state))
    print(f"Logged in. Token saved for today ({len(token)} chars) in .secrets/")


def cmd_find_symbol(args) -> None:
    """Search Fyers' public symbol master files for a name, e.g. VIX, and print the exact symbol."""
    import csv
    import io

    import requests

    q = args.query.upper()
    found = 0
    for seg in args.segments.split(","):
        url = f"https://public.fyers.in/sym_details/{seg}.csv"
        try:
            text = requests.get(url, timeout=60).text
        except Exception as exc:
            print(f"{seg}: could not download ({exc})")
            continue
        for row in csv.reader(io.StringIO(text)):
            line = " ".join(row).upper()
            if q in line:
                sym = next((c for c in row if c.startswith(("NSE:", "BSE:", "MCX:"))), "?")
                print(f"{seg}: {sym:<35} {row[1] if len(row) > 1 else ''}")
                found += 1
                if found >= args.limit:
                    return
    if not found:
        print("No match. Try a shorter word.")


def cmd_fetch_history(args) -> None:
    from tgpt.config import FyersConfig
    from tgpt.fyers import auth
    from tgpt.fyers.download import download_history
    from tgpt.fyers.history import INTRADAY_RESOLUTIONS, INTRADAY_START, HistoryClient
    from tgpt.fyers.ratelimit import RateLimiter
    from tgpt.fyers.store import CandleStore

    cfg = FyersConfig.from_env()
    symbols = _read_symbols(args)
    today = _today()
    end = date.fromisoformat(args.end) if args.end else today
    if args.start:
        start = date.fromisoformat(args.start)
    else:
        years = PLAN_INTRADAY_YEARS[cfg.plan] if args.resolution in INTRADAY_RESOLUTIONS else 5
        start = end - timedelta(days=365 * years)
    if args.resolution in INTRADAY_RESOLUTIONS:
        start = max(start, INTRADAY_START)

    per_s, per_m, per_d = PLAN_LIMITS[cfg.plan]
    limiter = RateLimiter(per_s, per_m, per_d)
    client = HistoryClient(auth.get_client(cfg), limiter)
    store = CandleStore(data_dir())
    print(f"Plan={cfg.plan} limits={per_s}/s {per_m}/min | {len(symbols)} symbols | res={args.resolution} | "
          f"{start} -> {end}")
    s = download_history(client, store, symbols, args.resolution, start, end, today,
                         workers=args.workers, with_oi=args.oi)
    print(f"\nDone: fetched {s.fetched} chunks, {s.candles:,} candles, skipped {s.skipped}, errors {len(s.errors)}")
    if s.stopped_early:
        print(f"Stopped early: {s.stopped_early}")
    for e in s.errors[:20]:
        print("  " + e)


def cmd_check_data(args) -> None:
    from tgpt.fyers.checks import check_intraday
    from tgpt.fyers.store import CandleStore

    from tgpt.fyers.store import safe_symbol

    store = CandleStore(data_dir())
    names = args.symbols or store.symbols(args.resolution)  # folder names are already safe names
    from tgpt.fyers.checks import bad_ohlc_mask

    for name in names:
        df = store.load(name, args.resolution)
        rep = check_intraday(df, int(args.resolution))
        print(f"[{rep.status():<4}] {safe_symbol(name)}\n" + "\n".join("    " + l for l in rep.summary().splitlines()))
        if args.details:
            bad = df[bad_ohlc_mask(df)]
            if not bad.empty:
                print("    broken candles:\n" + "\n".join("      " + l for l in bad.to_string(index=False).splitlines()))
            if rep.short_days:
                print("    short days: " + ", ".join(f"{d} ({n})" for d, n in rep.short_days.items()))
    print("\nOK = clean, WARN = small issues that `clean-data` repairs, FIX = look into it before using.")


def cmd_clean_data(args) -> None:
    from tgpt.fyers.checks import clean_intraday
    from tgpt.fyers.store import CandleStore

    store = CandleStore(data_dir())
    names = args.symbols or store.symbols(args.resolution)
    for name in names:
        df, st = clean_intraday(store.load(name, args.resolution), int(args.resolution))
        path = store.write_clean(df, name, args.resolution)
        print(f"{name}: {st.rows_in:,} -> {st.rows_out:,} rows | widened {st.ohlc_widened}, "
              f"clamped {st.ohlc_clamped} candles | dropped {st.dropped_outside_session} off-hours, "
              f"special days {st.dropped_special_days} | kept weekend sessions {st.kept_weekend_sessions}")
    print(f"\nClean data saved under {data_dir() / 'clean'} (raw data untouched).")


def _catalog():
    from tgpt.books.catalog import Catalog
    from tgpt.config import load_env

    load_env()  # picks up TGPT_CONTACT_EMAIL for the polite User-Agent

    return Catalog(data_dir() / "books" / "catalog.sqlite")


def cmd_books_find(args) -> None:
    from tgpt.books.finder import find

    find(_catalog(), sources=args.sources.split(","), max_per_source=args.max, min_score=args.min_score,
         cache_dir=data_dir() / "books" / "cache")
    print("Next: python -m tgpt books-list --status found   then   python -m tgpt books-download")


def cmd_books_download(args) -> None:
    from tgpt.books.files import download_pending

    stats = download_pending(_catalog(), data_dir() / "books" / "files", min_score=args.min_score, limit=args.limit)
    print(f"Done: {stats}")


def cmd_books_varsity(args) -> None:
    import hashlib

    from tgpt.books.models import BookRecord
    from tgpt.books.sources import varsity

    cat = _catalog()
    fetcher = varsity.Fetcher(cache_dir=data_dir() / "books" / "cache" / "varsity")
    out_dir = data_dir() / "books" / "files" / "varsity"
    for slug in args.modules or varsity.MODULES:
        print(f"{slug}:")
        res = varsity.fetch_module(slug, fetcher, out_dir)
        if not res.path:
            print(f"  no chapters found (page layout may have changed)")
            continue
        rec = BookRecord(source="varsity", source_id=slug, title=f"Zerodha Varsity: {slug.replace('-', ' ').title()}",
                         authors=["Zerodha Varsity"], license="Free to read (Zerodha Varsity); personal research use",
                         landing_url=f"{varsity.BASE}/module/{slug}/", fmt="txt", score=10)
        cat.upsert(rec)
        row = cat.db.execute("SELECT id FROM books WHERE source='varsity' AND source_id=?", (slug,)).fetchone()
        sha = hashlib.sha256(res.path.read_bytes()).hexdigest()
        cat.update(row["id"], status="downloaded", path=str(res.path), sha256=sha, has_text=1)
        note = f", {len(res.empty_chapters)} chapters had no text" if res.empty_chapters else ""
        print(f"  saved {res.chapters} chapters, {res.chars / 1e6:.2f} MB of text -> {res.path.name}{note}")
    print(f"\nDone. {fetcher.fetched} pages fetched (cached pages are reused on re-runs).")


def cmd_books_index_local(args) -> None:
    from tgpt.books.files import index_local_folder

    stats = index_local_folder(_catalog(), Path(args.folder))
    print(f"Done: {stats}")


def cmd_books_list(args) -> None:
    cat = _catalog()
    print(cat.counts())
    for r in cat.rows(args.status)[: args.limit]:
        print(f"[{r['status']:<10}] {r['score']:>5.1f}  {r['source']:<9} {r['title'][:70]}")


# ---------------------------------------------------------------- candle model pipeline

def _build_cfg(args):
    from tgpt.candles.build import BuildConfig

    return BuildConfig(timeframe=args.timeframe, barrier_atr=args.barrier, horizon=args.horizon)


def _dataset_dir(args) -> Path:
    return data_dir() / "dataset" / f"tf{args.timeframe}"


def cmd_candles_build(args) -> None:
    import pandas as pd

    from tgpt.candles.build import build_symbol, features_path, is_vix

    cfg = _build_cfg(args)
    folder = data_dir() / "clean" / "res_1"
    files = sorted(folder.glob("*.parquet")) if folder.exists() else []
    vix_files = [p for p in files if is_vix(p.stem)]
    names = [p.stem for p in files if not is_vix(p.stem)]
    if args.only_index:
        names = [n for n in names if "INDEX" in n.upper()]
    if not names:
        raise SystemExit("No clean 1-minute data. Run: python -m tgpt clean-data")
    vix = pd.read_parquet(vix_files[0]) if vix_files else None
    print("India VIX: " + ("found, adding VIX features" if vix is not None else
          "not found (VIX features = 0). Get it with: python -m tgpt fetch-history --symbols NSE:INDIAVIX-INDEX "
          "then python -m tgpt clean-data"))
    old = data_dir() / "features" / cfg.tag
    for stale in old.glob("*.parquet") if old.exists() else []:
        if is_vix(stale.stem) or stale.stem not in names:  # keep the feature folder in sync with this run
            stale.unlink()
    for name in names:
        df = build_symbol(pd.read_parquet(folder / f"{name}.parquet"), name, cfg, vix)
        path = features_path(data_dir(), cfg, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, index=False)
        lab = df["label"]
        ev = df["ev_label"]
        print(f"{name}: {len(df):,} bars of {cfg.timeframe} min | labels up {(lab == 1).mean():.0%} "
              f"down {(lab == 2).mean():.0%} flat {(lab == 0).mean():.0%} | level events {(ev >= 0).sum():,}")
    print(f"\nSaved under {data_dir() / 'features' / cfg.tag}")


def cmd_dataset_build(args) -> None:
    from dataclasses import asdict

    from tgpt.candles.build import load_all
    from tgpt.candles.dataset import build_dataset

    cfg = _build_cfg(args)
    meta = build_dataset(load_all(data_dir(), cfg), _dataset_dir(args), asdict(cfg), args.train, args.val)
    s = meta["split"]
    print(f"Split by date: train up to {s['train_end']}, validation up to {s['val_end']}, test after that")
    for k, n in meta["rows"].items():
        print(f"  {k:<5} {n:>9,} bars  labels {meta['label_counts'][k]}")
    print(f"Saved to {_dataset_dir(args)}")


def cmd_setup_report(args) -> None:
    import pandas as pd

    from tgpt.candles.backtest import Costs
    from tgpt.candles.dataset import load_meta, load_split
    from tgpt.candles.report import combine, edge_table

    d = _dataset_dir(args)
    meta = load_meta(d)
    costs = Costs(notional=args.notional)
    tr = edge_table(load_split(d, "train"), meta["setups"], meta["setup_direction"], costs)
    va = edge_table(load_split(d, "val"), meta["setups"], meta["setup_direction"], costs)
    table = combine(tr, va)
    pd.set_option("display.width", 200)
    print(table.to_string(index=False))
    out = d / "setup_report.csv"
    table.to_csv(out, index=False)
    print(f"\nedge_pp = how many percentage points more often the setup's direction wins than the base rate.")
    print(f"net_bps = average result per trade after about {costs.round_trip_fraction() * 1e4:.1f} bps of costs.")
    print(f"holds_up = positive edge on train AND validation with enough examples (200+ on train). Saved to {out}")


def cmd_structure_report(args) -> None:
    import pandas as pd

    from tgpt.candles.backtest import Costs
    from tgpt.candles.build import load_all
    from tgpt.candles.dataset import load_meta
    from tgpt.candles.report import structure_report
    from tgpt.candles.split import Split
    from datetime import date

    cfg = _build_cfg(args)
    meta = load_meta(_dataset_dir(args))
    sp = Split(date.fromisoformat(meta["split"]["train_end"]), date.fromisoformat(meta["split"]["val_end"]))
    tables = structure_report(load_all(data_dir(), cfg), sp, Costs(notional=args.notional))
    pd.set_option("display.width", 220)
    titles = {
        "break_PDH_by_gap": "Will the day break yesterday's HIGH? (decided at the first bar, by opening gap)",
        "break_PDL_by_gap": "Will the day break yesterday's LOW? (by opening gap)",
        "break_PDH_by_vix_distance": "Break of yesterday's HIGH by distance in VIX-implied sigmas (does VIX support it?)",
        "break_PDL_by_vix_distance": "Break of yesterday's LOW by distance in VIX-implied sigmas",
        "events_by_level": "First approach of PDH / PDL: continue vs reject vs chop",
        "events_by_session": "Level events by time of day",
        "events_by_gap": "Level events by opening gap",
        "events_by_vix": "Level events by VIX level",
        "event_trades": "Trading every event blindly (2.5 ATR target/stop, after costs)",
    }
    out_dir = _dataset_dir(args) / "structure_report"
    out_dir.mkdir(exist_ok=True)
    for key, tab in tables.items():
        print(f"\n== {titles.get(key, key)} ==")
        print(tab.to_string())
        tab.to_csv(out_dir / f"{key}.csv")
    print(f"\nSaved CSVs to {out_dir}")


def cmd_train(args) -> None:
    from tgpt.candles.model import ModelConfig
    from tgpt.candles.train import TrainConfig, train

    mcfg = ModelConfig(use_setups=not args.no_setups, context=args.context, d_model=args.d_model,
                       n_layers=args.layers, n_heads=args.heads, dropout=args.dropout)
    init = ""
    if args.init_from:
        p = Path(args.init_from)
        init = str(p if p.suffix == ".pt" else data_dir().parent / "runs" / args.init_from / "best.pt")
    tcfg = TrainConfig(steps=args.steps, batch_size=args.batch_size, lr=args.lr, eval_every=args.eval_every,
                       seed=args.seed, device=args.device, lm_weight=args.lm_weight,
                       struct_weight=args.struct_weight, near_weight=args.near_weight, init_from=init,
                       select_by=args.select_by)
    name = args.name or ("modelA_candles" if args.no_setups else "modelB_candles_books")
    run_dir = data_dir().parent / "runs" / name
    res = train(_dataset_dir(args), run_dir, mcfg, tcfg)
    print(f"\nBest validation {res['selected_by']} loss {res['best_val_loss']:.4f}. Checkpoint: {run_dir / 'best.pt'}")
    print(f"Next: python -m tgpt evaluate --name {name}")


def cmd_evaluate(args) -> None:
    from tgpt.candles.backtest import Costs
    from tgpt.candles.evaluate import evaluate, format_report, guard_test

    run_dir = data_dir().parent / "runs" / args.name
    if not (run_dir / "best.pt").exists():
        raise SystemExit(f"No trained model at {run_dir}. Run: python -m tgpt train")
    if args.split == "test":
        guard_test(_dataset_dir(args), run_dir, args.final)
    res = evaluate(_dataset_dir(args), run_dir, args.split, args.device, Costs(notional=args.notional))
    report = format_report(res)
    print(report)
    (run_dir / f"eval_{args.split}.txt").write_text(report)
    print(f"\nSaved to {run_dir}")


# ---------------------------------------------------------------- F&O: expired options

def cmd_options_download(args) -> None:
    from tgpt.config import FyersConfig
    from tgpt.fyers import auth
    from tgpt.fyers.history import HistoryClient
    from tgpt.fyers.ratelimit import RateLimiter
    from tgpt.fyers.store import CandleStore
    from tgpt.options.download import download_options

    cfg = FyersConfig.from_env()
    per_s, per_m, per_d = PLAN_LIMITS[cfg.plan]
    client = HistoryClient(auth.get_client(cfg), RateLimiter(per_s, per_m, per_d))
    store = CandleStore(data_dir())
    end = date.fromisoformat(args.end) if args.end else _today() - timedelta(days=1)
    start = date.fromisoformat(args.start) if args.start else end - timedelta(days=730)
    for und in args.underlying:
        try:
            spot = store.load_clean(und, "1")
        except FileNotFoundError:
            raise SystemExit(f"No clean 1-min data for {und}. Run fetch-history and clean-data for it first.")
        s = download_options(client, data_dir(), und, spot, start, end, args.days_before, args.strikes,
                             args.resolution)
        print(f"{und}: {s.expiries} expiries, {s.contracts} contracts, downloaded {s.fetched} "
              f"({s.empty} with no data), {s.skipped} already on disk")
        if s.no_spot:
            print(f"  skipped {len(s.no_spot)} expiries with no index data around them")
        if s.failed:
            print(f"  {len(s.failed)} contracts failed (Fyers refused them). Re-run later to retry; first few:")
            for f in s.failed[:5]:
                print("   ", f[:160])


def cmd_strangle_report(args) -> None:
    import pandas as pd

    from tgpt.fyers.store import CandleStore, safe_symbol
    from tgpt.options.download import list_expiries, load_expiry
    from tgpt.options.strangle import OptionCosts, index_context, simulate, summarize

    store = CandleStore(data_dir())
    spot = store.load_clean(args.underlying, "1")
    try:
        vix = store.load_clean("NSE:INDIAVIX-INDEX", "1")
    except FileNotFoundError:
        vix = None
    ctx = index_context(spot, vix)
    costs = OptionCosts(lot_size=args.lot_size, slippage_points=args.slippage)
    exps = list_expiries(data_dir(), args.underlying)
    if not exps:
        raise SystemExit(f"No option data for {args.underlying}. Run options-download first.")
    trades = []
    for e in exps:
        t = simulate(load_expiry(data_dir(), args.underlying, e), spot, e, ctx, args.entry_times.split(","),
                     args.target, args.min_price, args.take_profit, args.exit_time, costs)
        if not t.empty:
            trades.append(t[t["dte"] <= args.max_dte])
    if not trades:
        raise SystemExit("No strangles could be formed (check target premium / entry times).")
    tr = pd.concat(trades, ignore_index=True)
    tr["year"] = pd.to_datetime(tr["date"]).dt.year
    if "nearest_level_sigmas" in tr:
        tr["level_distance"] = pd.cut(tr["nearest_level_sigmas"], [-0.01, 0.5, 1, 2, 100],
                                      labels=["<0.5 sigma", "0.5-1 sigma", "1-2 sigma", ">2 sigma"])
    pd.set_option("display.width", 220)
    print(f"{args.underlying}: {len(tr):,} strangles from {len(exps)} expiries | target premium ~{args.target} each leg, "
          f"take profit {args.take_profit}x, exit {args.exit_time}, lot {args.lot_size}")
    print(f"Charges + slippage per strangle about {tr['charges_pts'].mean():.2f} points per unit\n")
    tables = {"by entry time and days to expiry (0 = expiry day)": ["entry", "dte"], "by year": ["year"]}
    if "level_distance" in tr:
        tables["by distance to nearest of yesterday's high/low (VIX sigmas, rest of day)"] = ["level_distance"]
    out_dir = data_dir() / "reports"
    out_dir.mkdir(exist_ok=True)
    for title, by in tables.items():
        print(f"== {title} ==")
        print(summarize(tr, by).to_string())
        print()
    path = out_dir / f"strangles_{safe_symbol(args.underlying)}.csv"
    tr.to_csv(path, index=False)
    print("hit_2x / hit_3x = % of strangles where a leg reached 2x / 3x its entry price before the exit time.")
    print(f"Every trade is saved to {path}")


def cmd_model_predict(args) -> None:
    from tgpt.fyers.store import safe_symbol
    from tgpt.options.model_filter import predict_symbol

    run_dir = data_dir().parent / "runs" / args.name
    if not (run_dir / "best.pt").exists():
        raise SystemExit(f"No trained model at {run_dir}")
    preds = predict_symbol(_dataset_dir(args), run_dir, args.symbol, args.device)
    out = data_dir() / "reports" / f"model_preds_{args.name}_{safe_symbol(args.symbol)}.parquet"
    out.parent.mkdir(exist_ok=True)
    preds.to_parquet(out, index=False)
    print(f"{len(preds):,} bars of predictions saved to {out}")
    print(preds.groupby("split")[["p_break_high", "p_break_low"]].mean().round(3).to_string())


def cmd_premium_report(args) -> None:
    from datetime import date as _date

    import numpy as np
    import pandas as pd

    from tgpt.candles.dataset import load_meta
    from tgpt.candles.evaluate import guard_test
    from tgpt.fyers.store import CandleStore, safe_symbol
    from tgpt.options.download import list_expiries, load_expiry
    from tgpt.options.premium import PremiumRules, run_expiry, summarize
    from tgpt.options.strangle import OptionCosts

    store = CandleStore(data_dir())
    spot = store.load_clean(args.underlying, "1")
    rules = PremiumRules(lookback=args.lookback, max_reclaim=args.max_reclaim, min_red=args.min_red,
                         first_entry=args.first_entry, last_entry=args.last_entry, exit_time=args.exit_time,
                         min_premium=args.min_premium)
    costs = OptionCosts(lot_size=args.lot_size, slippage_points=args.slippage)
    offsets = tuple(int(x) for x in args.strike_offsets.split(","))
    exps = list_expiries(data_dir(), args.underlying)
    if not exps:
        raise SystemExit(f"No option data for {args.underlying}. Run options-download first.")
    parts = []
    for i, e in enumerate(exps, 1):
        tr = run_expiry(load_expiry(data_dir(), args.underlying, e), spot, rules, costs, offsets,
                        tuple(args.setups.split(",")))
        if not tr.empty:
            tr.insert(0, "expiry", e)
            parts.append(tr)
        if i % 20 == 0:
            print(f"  {i}/{len(exps)} expiries processed")
    if not parts:
        raise SystemExit("No setups found. Try a smaller --lookback or check the option data.")
    tr = pd.concat(parts, ignore_index=True)
    tr["dte"] = [int(np.busday_count(d, _date.fromisoformat(e))) for d, e in zip(tr["date"], tr["expiry"])]
    tr["entry_hour"] = pd.to_datetime(tr["entry_ts"]).dt.strftime("%H:00")
    tr["leg"] = np.where(tr["typ"] == "CE", "CE near yesterday's high", "PE near yesterday's low")

    # period from the model's train/val/test dates (so the model filter is judged out of sample)
    dmeta_dir = _dataset_dir(args)
    if (dmeta_dir / "meta.json").exists():
        sp = load_meta(dmeta_dir)["split"]
        te, ve = _date.fromisoformat(sp["train_end"]), _date.fromisoformat(sp["val_end"])
        tr["period"] = ["train" if d <= te else "val" if d <= ve else "test" for d in tr["date"]]
    else:
        tr["period"] = "val"
    if not args.final:
        hidden = int((tr["period"] == "test").sum())
        tr = tr[tr["period"] != "test"]
        if hidden:
            print(f"({hidden} trades in the untouched TEST period are hidden. Use --final once, at the very end.)")
    else:
        guard_test(dmeta_dir, data_dir().parent / "runs" / (args.model or "premium_rules"), True)

    if args.model:
        pf = data_dir() / "reports" / f"model_preds_{args.model}_{safe_symbol(args.underlying)}.parquet"
        if not pf.exists():
            raise SystemExit(f"Run first: python -m tgpt model-predict --name {args.model} --symbol {args.underlying}")
        preds = pd.read_parquet(pf)[["signal_ts", "p_break_high", "p_break_low", "p_up", "p_down"]]
        tr["signal_ts"] = pd.to_datetime(tr["signal_ts"]).dt.tz_convert("Asia/Kolkata").dt.as_unit("ns")
        preds["signal_ts"] = pd.to_datetime(preds["signal_ts"]).dt.tz_convert("Asia/Kolkata").dt.as_unit("ns")
        tr = tr.sort_values("signal_ts")
        preds = preds.sort_values("signal_ts")
        tr = pd.merge_asof(tr, preds, on="signal_ts", direction="backward", tolerance=pd.Timedelta(minutes=5))
        s1 = spot[["ts", "high", "low"]].copy()
        s1["ts"] = pd.to_datetime(s1["ts"]).dt.tz_convert("Asia/Kolkata").dt.as_unit("ns")
        s1["date"] = s1["ts"].dt.date
        s1["day_hi"] = s1.groupby("date")["high"].cummax()
        s1["day_lo"] = s1.groupby("date")["low"].cummin()
        daily = s1.groupby("date").agg(dh=("high", "max"), dl=("low", "min")).shift(1)
        s1["pdh"], s1["pdl"] = s1["date"].map(daily["dh"]), s1["date"].map(daily["dl"])
        s1 = s1.rename(columns={"ts": "signal_ts"})[["signal_ts", "day_hi", "day_lo", "pdh", "pdl"]]
        tr = pd.merge_asof(tr, s1.sort_values("signal_ts"), on="signal_ts", direction="backward")
        broken = np.where(tr["typ"] == "CE", tr["day_hi"] > tr["pdh"], tr["day_lo"] < tr["pdl"])
        p = np.where(tr["typ"] == "CE", tr["p_break_high"], tr["p_break_low"])
        tr["model_view"] = np.select(
            [broken, p >= 0.5, p >= 0.3, p >= 0.15], ["level already broken", "model >= 0.50", "model 0.30-0.50",
                                                     "model 0.15-0.30"], "model < 0.15")

    pd.set_option("display.width", 230)
    print(f"\n{args.underlying}: {len(tr):,} trades | strikes: CE nearest yesterday's high, PE nearest yesterday's low "
          f"(offsets {offsets}) | stop = setup low, trailed to each 5-min candle low | exit by {args.exit_time} | "
          f"lot {args.lot_size}\n")
    tables = {"by setup and leg": ["period", "setup", "leg"], "by entry hour": ["period", "entry_hour"],
              "by days to expiry (0 = expiry day)": ["period", "dte"], "by exit reason": ["period", "exit_reason"]}
    if args.model:
        tables = {f"by model view ({args.model}: chance spot breaks the level later today)": ["period", "model_view"],
                  **tables}
    for title, by in tables.items():
        print(f"== {title} ==")
        print(summarize(tr, by).to_string())
        print()
    out = data_dir() / "reports" / f"premium_trades_{safe_symbol(args.underlying)}.csv"
    out.parent.mkdir(exist_ok=True)
    tr.to_csv(out, index=False)
    print("avg_R = average result in units of the initial risk (entry - setup low). +1R = made what you risked.")
    print(f"Every trade saved to {out}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="tgpt", description=f"Trading GPT data tools (project: {project_root()})")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("fyers-login", help="Log in to Fyers and cache today's token").set_defaults(fn=cmd_fyers_login)

    fs = sub.add_parser("find-symbol", help="Look up an exact Fyers symbol, e.g. find-symbol VIX")
    fs.add_argument("query")
    fs.add_argument("--segments", default="NSE_CM", help="NSE_CM (cash/indices), NSE_FO (F&O)")
    fs.add_argument("--limit", type=int, default=20)
    fs.set_defaults(fn=cmd_find_symbol)

    f = sub.add_parser("fetch-history", help="Download historical candles (resumable)")
    f.add_argument("--symbols", nargs="*", help="e.g. NSE:SBIN-EQ NSE:NIFTY50-INDEX")
    f.add_argument("--symbols-file", default="config/symbols.txt")
    f.add_argument("--resolution", default="1", help="1,5,15,60 (minutes) or D")
    f.add_argument("--start", help="YYYY-MM-DD (default: plan's full intraday history)")
    f.add_argument("--end", help="YYYY-MM-DD (default: today)")
    f.add_argument("--workers", type=int, default=4)
    f.add_argument("--oi", action="store_true", help="Include open interest (F&O)")
    f.set_defaults(fn=cmd_fetch_history)

    c = sub.add_parser("check-data", help="Data-quality report for downloaded candles")
    c.add_argument("--symbols", nargs="*")
    c.add_argument("--resolution", default="1")
    c.add_argument("--details", action="store_true", help="Print broken candles and short days")
    c.set_defaults(fn=cmd_check_data)

    cl = sub.add_parser("clean-data", help="Write training-ready copies (repairs candles, drops special sessions)")
    cl.add_argument("--symbols", nargs="*")
    cl.add_argument("--resolution", default="1")
    cl.set_defaults(fn=cmd_clean_data)

    b = sub.add_parser("books-find", help="Search open sources for trading books/papers")
    b.add_argument("--sources", default="arxiv,gutenberg,openlibrary",
                   help="any of arxiv,gutenberg,openlibrary,oapen,doab (oapen/doab APIs are restricted)")
    b.add_argument("--max", type=int, default=100, help="max results per source")
    b.add_argument("--min-score", type=float, default=3)
    b.set_defaults(fn=cmd_books_find)

    d = sub.add_parser("books-download", help="Download found files (polite, deduped)")
    d.add_argument("--min-score", type=float, default=3)
    d.add_argument("--limit", type=int)
    d.set_defaults(fn=cmd_books_download)

    v = sub.add_parser("books-varsity", help="Fetch Zerodha Varsity modules as clean text")
    v.add_argument("--modules", nargs="*", help="module slugs (default: the trading modules)")
    v.set_defaults(fn=cmd_books_varsity)

    l = sub.add_parser("books-index-local", help="Catalog PDFs you already own")
    l.add_argument("folder")
    l.set_defaults(fn=cmd_books_index_local)

    ls = sub.add_parser("books-list", help="Show the catalog")
    ls.add_argument("--status")
    ls.add_argument("--limit", type=int, default=50)
    ls.set_defaults(fn=cmd_books_list)

    def candle_args(sp):
        sp.add_argument("--timeframe", type=int, default=5, help="minutes per bar (1, 3, 5, 15, 25, 75)")
        sp.add_argument("--barrier", type=float, default=1.5, help="label target/stop in ATRs")
        sp.add_argument("--horizon", type=int, default=12, help="bars to wait for target/stop")

    cb = sub.add_parser("candles-build", help="Bars + features + Varsity setup flags + labels")
    candle_args(cb)
    cb.add_argument("--only-index", action="store_true", help="F&O focus: Nifty / Bank Nifty only, no stocks")
    cb.set_defaults(fn=cmd_candles_build)

    db = sub.add_parser("dataset-build", help="Tokenize and split 50/30/20 by date")
    candle_args(db)
    db.add_argument("--train", type=float, default=0.5)
    db.add_argument("--val", type=float, default=0.3)
    db.set_defaults(fn=cmd_dataset_build)

    sr = sub.add_parser("setup-report", help="Does each book setup have an edge? (train vs validation)")
    candle_args(sr)
    sr.add_argument("--notional", type=float, default=100_000)
    sr.set_defaults(fn=cmd_setup_report)

    tr = sub.add_parser("train", help="Train TradingGPT (model B by default; --no-setups for model A)")
    candle_args(tr)
    tr.add_argument("--name")
    tr.add_argument("--no-setups", action="store_true", help="model A: candles only, no book setups")
    tr.add_argument("--context", type=int, default=96)
    tr.add_argument("--d-model", type=int, default=128)
    tr.add_argument("--layers", type=int, default=4)
    tr.add_argument("--heads", type=int, default=4)
    tr.add_argument("--dropout", type=float, default=0.1)
    tr.add_argument("--steps", type=int, default=3000)
    tr.add_argument("--batch-size", type=int, default=64)
    tr.add_argument("--lr", type=float, default=3e-4)
    tr.add_argument("--eval-every", type=int, default=250)
    tr.add_argument("--seed", type=int, default=42)
    tr.add_argument("--device", default="auto", help="auto, cpu, cuda, mps")
    tr.add_argument("--lm-weight", type=float, default=0.1, help="weight of the next-candle lesson")
    tr.add_argument("--struct-weight", type=float, default=3.0, help="weight of market-structure lessons (0 = off)")
    tr.add_argument("--near-weight", type=float, default=5.0, help="extra weight for bars near key levels")
    tr.add_argument("--init-from", help="fine-tune from a run name (runs/<name>/best.pt) or a .pt path")
    tr.add_argument("--select-by", default="auto", choices=["auto", "structure", "decision"])
    tr.set_defaults(fn=cmd_train)

    st = sub.add_parser("structure-report", help="PDH/PDL break rates and level events: continue / reject / chop")
    candle_args(st)
    st.add_argument("--notional", type=float, default=100_000)
    st.set_defaults(fn=cmd_structure_report)

    ev = sub.add_parser("evaluate", help="Metrics + backtest on validation (or --split test --final, once)")
    candle_args(ev)
    ev.add_argument("--name", default="modelB_candles_books")
    ev.add_argument("--split", default="val", choices=["val", "test"])
    ev.add_argument("--final", action="store_true", help="confirm the one-time use of the test split")
    ev.add_argument("--notional", type=float, default=100_000)
    ev.add_argument("--device", default="auto")
    ev.set_defaults(fn=cmd_evaluate)

    od = sub.add_parser("options-download", help="Download expired index options (1-min, OI, IV, Greeks)")
    od.add_argument("--underlying", nargs="+", default=["NSE:NIFTY50-INDEX"],
                    help="e.g. NSE:NIFTY50-INDEX NSE:NIFTYBANK-INDEX")
    od.add_argument("--start", help="first expiry date (default: 2 years ago)")
    od.add_argument("--end", help="last expiry date (default: yesterday)")
    od.add_argument("--days-before", type=int, default=3, help="trading days before each expiry to download")
    od.add_argument("--strikes", type=int, default=10, help="strike steps beyond the spot range, each side")
    od.add_argument("--resolution", default="1")
    od.set_defaults(fn=cmd_options_download)

    sg = sub.add_parser("strangle-report", help="Test cheap strangles on real expired premiums")
    sg.add_argument("--underlying", default="NSE:NIFTY50-INDEX")
    sg.add_argument("--entry-times", default="13:00,13:30,14:00")
    sg.add_argument("--target", type=float, default=10.0, help="premium per leg to aim for (Rs)")
    sg.add_argument("--min-price", type=float, default=2.0)
    sg.add_argument("--take-profit", type=float, default=3.0, help="sell a leg at this multiple of its price")
    sg.add_argument("--exit-time", default="15:15")
    sg.add_argument("--max-dte", type=int, default=2, help="only days this close to expiry (0 = expiry day)")
    sg.add_argument("--lot-size", type=int, default=75, help="use the CURRENT lot size of the index")
    sg.add_argument("--slippage", type=float, default=0.25, help="points per leg per side")
    sg.set_defaults(fn=cmd_strangle_report)

    mp = sub.add_parser("model-predict", help="Save TGPT's break probabilities for an index (for option filters)")
    candle_args(mp)
    mp.add_argument("--name", default="structure")
    mp.add_argument("--symbol", default="NSE:NIFTY50-INDEX")
    mp.add_argument("--device", default="auto")
    mp.set_defaults(fn=cmd_model_predict)

    pr = sub.add_parser("premium-report", help="Your premium-chart setups: false breakdown / elimination, trailing stop")
    candle_args(pr)
    pr.add_argument("--underlying", default="NSE:NIFTY50-INDEX")
    pr.add_argument("--setups", default="false_breakdown,elimination")
    pr.add_argument("--strike-offsets", default="0", help="0 = strike nearest the level; e.g. 0,1 adds one step OTM")
    pr.add_argument("--lookback", type=int, default=6, help="base = lowest low of this many 5-min candles")
    pr.add_argument("--max-reclaim", type=int, default=3)
    pr.add_argument("--min-red", type=int, default=2)
    pr.add_argument("--first-entry", default="09:30")
    pr.add_argument("--last-entry", default="14:45")
    pr.add_argument("--exit-time", default="15:15")
    pr.add_argument("--min-premium", type=float, default=3.0)
    pr.add_argument("--lot-size", type=int, default=75)
    pr.add_argument("--slippage", type=float, default=0.25)
    pr.add_argument("--model", help="run name whose model-predict output to use as a filter, e.g. structure")
    pr.add_argument("--final", action="store_true", help="include the untouched test period (once, at the end)")
    pr.set_defaults(fn=cmd_premium_report)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
