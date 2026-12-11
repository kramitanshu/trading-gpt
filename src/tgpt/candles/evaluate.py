"""Step 4: score a trained model on validation (or, once, on test) and backtest it against the book.

Reports:
  1. Classification vs. naive baselines (always-majority, base rates).
  2. Confidence table: when the model is more sure, is it more right?
  3. Cost-aware backtest of the model at several confidence thresholds.
  4. Same backtest for the plain book rules ("trade every setup in its direction").
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from tgpt.candles import backtest
from tgpt.candles.dataset import load_meta, load_split
from tgpt.candles.train import load_model, pick_device

THRESHOLDS = (0.05, 0.10, 0.15, 0.20, 0.30)


HEADS = {"decision": 3, "break_hi": 2, "break_lo": 2, "event": 3}


@torch.no_grad()
def predict(model, data: dict[str, np.ndarray], device: torch.device, batch: int = 128) -> np.ndarray:
    return predict_all(model, data, device, batch)["decision"]


@torch.no_grad()
def predict_all(model, data: dict[str, np.ndarray], device: torch.device, batch: int = 128) -> dict[str, np.ndarray]:
    """Probabilities [N,3] for every bar, each made with up to `context` bars of history (causal).

    Windows step by half a context; the first half of each window (short history) is used only
    for the first window of a symbol.
    """
    t = model.cfg.context
    half = t // 2
    n = len(data["tokens"])
    probs = {h: np.full((n, k), np.nan, dtype="float32") for h, k in HEADS.items()}
    jobs = []  # (window start, first position to keep)
    for a, b in zip(data["seg_start"], data["seg_end"]):
        if b - a < 2:
            continue
        w = min(t, b - a)
        starts = list(range(a, b - w + 1, half)) or [a]
        if starts[-1] != b - w:
            starts.append(b - w)
        prev_end = a
        for s in starts:
            jobs.append((s, w, prev_end - s))
            prev_end = s + w
    for i in range(0, len(jobs), batch):
        chunk = jobs[i:i + batch]
        for w in sorted({j[1] for j in chunk}):
            sub = [j for j in chunk if j[1] == w]
            rows = np.array([s for s, _, _ in sub])[:, None] + np.arange(w)[None, :]
            tok = torch.from_numpy(data["tokens"][rows].astype("int64")).to(device)
            ft = torch.from_numpy(data["feats"][rows]).to(device)
            st = torch.from_numpy(data["setups"][rows].astype("float32")).to(device) if model.cfg.use_setups else None
            out = model.heads(tok, ft, st)
            ps = {h: torch.softmax(out[h].float(), -1).cpu().numpy() for h in HEADS}
            for k, (s, _, keep_from) in enumerate(sub):
                keep_from = max(0, keep_from)
                for h in HEADS:
                    probs[h][s + keep_from:s + w] = ps[h][k, keep_from:]
    return probs


def _binary_metrics(p_yes: np.ndarray, y: np.ndarray) -> dict:
    ok = (y >= 0) & np.isfinite(p_yes)
    if not ok.any():
        return {"n": 0}
    p, t = p_yes[ok].clip(1e-6, 1 - 1e-6), y[ok]
    base = t.mean()
    ll = float(-(t * np.log(p) + (1 - t) * np.log(1 - p)).mean())
    bll = float(-(t * np.log(base) + (1 - t) * np.log(1 - base)).mean()) if 0 < base < 1 else 0.0
    q = pd.qcut(pd.Series(p), 5, labels=False, duplicates="drop")
    buckets = pd.DataFrame({"q": q, "p": p, "y": t}).groupby("q").agg(predicted=("p", "mean"), actual=("y", "mean"),
                                                                       n=("y", "size")).round(3)
    return {"n": int(ok.sum()), "base_rate": round(float(base), 3), "log_loss": round(ll, 4),
            "base_rate_log_loss": round(bll, 4), "quintiles": buckets.reset_index().to_dict(orient="records")}


def structure_metrics(data: dict[str, np.ndarray], allp: dict[str, np.ndarray], costs: backtest.Costs) -> dict:
    res = {"break_pdh": _binary_metrics(allp["break_hi"][:, 1], data["brk_hi"]),
           "break_pdl": _binary_metrics(allp["break_lo"][:, 1], data["brk_lo"])}
    ev, pe = data["ev_label"], allp["event"]
    ok = (ev >= 0) & np.isfinite(pe).all(axis=1)
    counts = np.bincount(ev[ok], minlength=3)
    ev_res = {"events": int(ok.sum()),
              "base_rates": {n: round(float(c / max(1, counts.sum())), 3) for n, c in zip(["chop", "continue", "reject"], counts)}}
    if ok.any():
        pred = pe[ok].argmax(1)
        ev_res["accuracy"] = round(float((pred == ev[ok]).mean()), 4)
        ev_res["majority_baseline_accuracy"] = round(float(counts.max() / counts.sum()), 4)
        ev_res["log_loss"] = round(float(-np.log(pe[ok, ev[ok]].clip(1e-7, 1)).mean()), 4)
        bp = counts / counts.sum()
        ev_res["base_rate_log_loss"] = round(float(-np.log(bp[ev[ok]].clip(1e-7, 1)).mean()), 4)
    cost = costs.round_trip_fraction()
    trad = data["tradable"].astype(bool) & ok
    bts = {}
    margin = pe[:, 1] - pe[:, 2]
    plans = {"always_continue": np.where(trad, 1, 0), "always_reject": np.where(trad, -1, 0)}
    for th in (0.1, 0.2, 0.3):
        plans[f"model_margin>{th}"] = np.where(trad & (margin > th), 1, np.where(trad & (margin < -th), -1, 0))
    for name, plan in plans.items():
        r = np.where(plan > 0, data["ev_cont_ret"], np.where(plan < 0, data["ev_rej_ret"], np.nan))
        m = (plan != 0) & np.isfinite(r)
        trades = pd.DataFrame({"ts": pd.to_datetime(data["ts"][m]).tz_localize("UTC").tz_convert("Asia/Kolkata"),
                               "sym": data["sym"][m], "side": plan[m], "gross": r[m], "net": r[m] - cost})
        bts[name] = backtest.summarize(trades, costs)
    ev_res["backtest"] = bts
    res["level_events"] = ev_res
    return res


def setup_signal(data: dict[str, np.ndarray], meta: dict) -> np.ndarray:
    d = np.array([meta["setup_direction"][s] for s in meta["setups"]])
    bull = (data["setups"][:, d > 0] == 1).any(axis=1)
    bear = (data["setups"][:, d < 0] == 1).any(axis=1)
    return np.where(bull & ~bear, 1, np.where(bear & ~bull, -1, 0))


def evaluate(data_dir: Path, run_dir: Path, split: str = "val", device_name: str = "auto",
             costs: backtest.Costs = backtest.Costs()) -> dict:
    device = pick_device(device_name)
    meta = load_meta(data_dir)
    data = load_split(data_dir, split)
    model = load_model(run_dir, device)
    allp = predict_all(model, data, device)
    probs = allp["decision"]
    horizon = int(meta["build"]["horizon"])

    lab = data["label"]
    ok = (lab >= 0) & np.isfinite(probs).all(axis=1)
    pred = probs.argmax(1)
    counts = np.bincount(lab[ok], minlength=3)
    out: dict = {"split": split, "run": str(run_dir), "bars_scored": int(ok.sum()),
                 "base_rates": {n: round(float(c / counts.sum()), 3) for n, c in zip(["flat", "up", "down"], counts)}}
    out["accuracy"] = round(float((pred[ok] == lab[ok]).mean()), 4)
    out["majority_baseline_accuracy"] = round(float(counts.max() / counts.sum()), 4)
    p_true = probs[ok, lab[ok]].clip(1e-7, 1)
    out["log_loss"] = round(float(-np.log(p_true).mean()), 4)
    base_p = counts / counts.sum()
    out["base_rate_log_loss"] = round(float(-np.log(base_p[lab[ok]]).mean()), 4)
    per = {}
    for c, name in enumerate(["flat", "up", "down"]):
        tp = int(((pred == c) & (lab == c) & ok).sum())
        pp = int(((pred == c) & ok).sum())
        ap = int(((lab == c) & ok).sum())
        per[name] = {"precision": round(tp / pp, 3) if pp else None, "recall": round(tp / ap, 3) if ap else None}
    out["per_class"] = per

    # Confidence table on edge = p(up) - p(down)
    edge = probs[:, 1] - probs[:, 2]
    tbl = pd.DataFrame({"edge": edge[ok], "label": lab[ok]})
    tbl["bucket"] = pd.qcut(tbl["edge"], 10, labels=False, duplicates="drop")
    conf = tbl.groupby("bucket").agg(edge_mean=("edge", "mean"), bars=("label", "size"),
                                     actual_up=("label", lambda x: (x == 1).mean()),
                                     actual_down=("label", lambda x: (x == 2).mean())).round(3)
    out["confidence_deciles"] = conf.reset_index().to_dict(orient="records")

    # Backtests
    bt = {}
    for th in THRESHOLDS:
        sig = np.where(edge > th, 1, np.where(edge < -th, -1, 0))
        sig[~np.isfinite(edge)] = 0
        trades = backtest.run(sig, data["long_ret"], data["short_ret"], data["sym"], data["ts"],
                              data["tradable"], horizon, costs)
        bt[f"model_edge>{th}"] = backtest.summarize(trades, costs)
    trades = backtest.run(setup_signal(data, meta), data["long_ret"], data["short_ret"], data["sym"], data["ts"],
                          data["tradable"], horizon, costs)
    bt["book_setups_only"] = backtest.summarize(trades, costs)
    out["backtest"] = bt
    out["costs_round_trip_bps"] = round(costs.round_trip_fraction() * 1e4, 2)
    if "ev_label" in data:
        out["structure"] = structure_metrics(data, allp, costs)

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / f"eval_{split}.json").write_text(json.dumps(out, indent=2, default=str))
    return out


def guard_test(data_dir: Path, run_dir: Path, final: bool) -> None:
    """The test split is for ONE final check. Refuse unless --final; remember when it was used."""
    marker = data_dir / "TEST_SPLIT_USED.txt"
    if not final:
        raise SystemExit("The test split is the untouched 20%. Use it once, at the very end, with --final.")
    if marker.exists():
        print("WARNING: the test split has been used before:\n" + marker.read_text())
    with open(marker, "a") as fh:
        fh.write(f"{datetime.now().isoformat(timespec='seconds')}  run={run_dir}\n")


def format_report(r: dict) -> str:
    lines = [
        f"Split: {r['split']}  |  bars scored: {r['bars_scored']:,}  |  base rates {r['base_rates']}",
        f"Accuracy {r['accuracy']:.3f} vs always-majority {r['majority_baseline_accuracy']:.3f}",
        f"Log loss {r['log_loss']:.4f} vs base-rate guess {r['base_rate_log_loss']:.4f}  (lower is better)",
        "",
        "Confidence deciles (edge = p_up - p_down; does more confidence mean more right?):",
    ]
    for row in r["confidence_deciles"]:
        lines.append(f"  decile {int(row['bucket']):>2}  edge {row['edge_mean']:+.3f}  bars {int(row['bars']):>7,}  "
                     f"actual up {row['actual_up']:.3f}  down {row['actual_down']:.3f}")
    lines += ["", f"Backtest (costs about {r['costs_round_trip_bps']} bps per round trip, Rs 1L per trade):"]
    lines += _bt_lines(r["backtest"])
    if "structure" in r:
        st = r["structure"]
        lines += ["", "MARKET STRUCTURE"]
        for key, title in (("break_pdh", "Rest of day breaks yesterday's HIGH"), ("break_pdl", "Rest of day breaks yesterday's LOW")):
            b = st[key]
            if b.get("n", 0) == 0:
                continue
            lines.append(f"{title}: base rate {b['base_rate']:.3f} | log loss {b['log_loss']:.4f} vs base {b['base_rate_log_loss']:.4f}")
            for q in b["quintiles"]:
                lines.append(f"    model says {q['predicted']:.2f} -> actually {q['actual']:.2f}  ({int(q['n']):,} bars)")
        e = st["level_events"]
        lines.append(f"Level events (first approach of PDH/PDL): {e['events']:,} | base rates {e['base_rates']}")
        if "accuracy" in e:
            lines.append(f"    accuracy {e['accuracy']:.3f} vs majority {e['majority_baseline_accuracy']:.3f} | "
                         f"log loss {e['log_loss']:.4f} vs base {e['base_rate_log_loss']:.4f}")
        lines.append("    Event trades (continuation = trade the breakout, reject = fade it; 2.5 ATR target/stop):")
        lines += ["  " + x for x in _bt_lines(e["backtest"])]
    return "\n".join(lines)


def _bt_lines(bt: dict) -> list[str]:
    lines = []
    for name, s in bt.items():
        if s.get("trades", 0) == 0:
            lines.append(f"  {name:<22} no trades")
            continue
        lines.append(f"  {name:<22} trades {s['trades']:>6}  win {s['win_rate']:.2f}  gross {s['avg_gross_bps']:+6.1f} bps  "
                     f"net {s['avg_net_bps']:+6.1f} bps  total Rs {s['total_net_rupees']:>10,.0f}  "
                     f"maxDD Rs {s['max_drawdown_rupees']:>9,.0f}  sharpe {s['sharpe_daily']:+.2f}")
    return lines
