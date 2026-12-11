"""Step 3: train TradingGPT on the train split, keep the checkpoint that does best on validation."""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable

import numpy as np
import torch

from tgpt.candles.dataset import load_meta, load_split
from tgpt.candles.model import LossWeights, ModelConfig, TradingGPT, losses

STRUCT_KEYS = ("brk_hi", "brk_lo", "ev_label", "near_level")


@dataclass
class TrainConfig:
    steps: int = 3000
    batch_size: int = 64
    lr: float = 3e-4
    weight_decay: float = 0.1
    warmup: int = 200
    eval_every: int = 250
    eval_batches: int = 40
    lm_weight: float = 0.1        # next candle (grammar helper)
    struct_weight: float = 3.0    # PDH/PDL break + level events (main lesson); 0 = old behaviour
    near_weight: float = 5.0      # extra weight for bars near key levels in the decision loss
    init_from: str = ""           # fine-tune: start from another run's best.pt
    select_by: str = "auto"       # keep the checkpoint with best val "structure" or "decision" loss
    seed: int = 42
    device: str = "auto"

    def loss_weights(self) -> LossWeights:
        return LossWeights(lm=self.lm_weight, structure=self.struct_weight, near_level=self.near_weight)

    def selection_metric(self) -> str:
        if self.select_by != "auto":
            return self.select_by
        return "structure" if self.struct_weight > 0 else "decision"


def pick_device(name: str) -> torch.device:
    if name != "auto":
        return torch.device(name)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


class Windows:
    """Random fixed-length windows that never cross from one symbol into another."""

    def __init__(self, data: dict[str, np.ndarray], context: int, use_setups: bool):
        self.d, self.t, self.use_setups = data, context, use_setups
        starts = [np.arange(a, b - context + 1) for a, b in zip(data["seg_start"], data["seg_end"]) if b - a >= context]
        self.starts = np.concatenate(starts) if starts else np.zeros(0, dtype=int)
        if len(self.starts) == 0:
            raise SystemExit(f"Not enough bars for a context of {context}. Use a smaller --context.")

    def batch(self, idx: np.ndarray, device: torch.device) -> dict[str, torch.Tensor]:
        rows = self.starts[idx][:, None] + np.arange(self.t)[None, :]
        b = {
            "tokens": torch.from_numpy(self.d["tokens"][rows].astype("int64")),
            "feats": torch.from_numpy(self.d["feats"][rows]),
            "label": torch.from_numpy(self.d["label"][rows].astype("int64")),
        }
        if self.use_setups:
            b["setups"] = torch.from_numpy(self.d["setups"][rows].astype("float32"))
        if all(k in self.d for k in STRUCT_KEYS):  # datasets built before the structure update lack these
            for k in STRUCT_KEYS:
                b[k] = torch.from_numpy(self.d[k][rows].astype("int64"))
        return {k: v.to(device) for k, v in b.items()}

    def sample(self, n: int, rng: np.random.Generator, device: torch.device):
        return self.batch(rng.integers(0, len(self.starts), n), device)


def class_weights(meta: dict) -> torch.Tensor:
    c = meta["label_counts"]["train"]
    counts = np.array([c["flat"], c["up"], c["down"]], dtype="float64").clip(min=1)
    w = counts.sum() / (3 * counts)
    return torch.tensor(w / w.mean(), dtype=torch.float32)


def train(data_dir: Path, run_dir: Path, mcfg: ModelConfig, tcfg: TrainConfig,
          progress: Callable[[str], None] = print) -> dict:
    torch.manual_seed(tcfg.seed)
    rng = np.random.default_rng(tcfg.seed)
    meta = load_meta(data_dir)
    mcfg.vocab, mcfg.n_feats, mcfg.n_setups = meta["vocab"], len(meta["features"]), len(meta["setups"])
    device = pick_device(tcfg.device)
    tr = Windows(load_split(data_dir, "train"), mcfg.context, mcfg.use_setups)
    va = Windows(load_split(data_dir, "val"), mcfg.context, mcfg.use_setups)
    val_idx = np.random.default_rng(0).integers(0, len(va.starts), (tcfg.eval_batches, tcfg.batch_size))

    model = TradingGPT(mcfg).to(device)
    if tcfg.init_from:
        ck = torch.load(Path(tcfg.init_from), map_location=device, weights_only=False)
        own = model.state_dict()
        loaded = {k: v for k, v in ck["model"].items() if k in own and own[k].shape == v.shape}
        model.load_state_dict(loaded, strict=False)
        progress(f"fine-tuning from {tcfg.init_from}: loaded {len(loaded)}/{len(own)} weight tensors")
    cw = class_weights(meta).to(device)
    lw = tcfg.loss_weights()
    metric = tcfg.selection_metric()
    opt = torch.optim.AdamW(model.parameters(), lr=tcfg.lr, weight_decay=tcfg.weight_decay, betas=(0.9, 0.95))

    def lr_at(step: int) -> float:
        if step < tcfg.warmup:
            return tcfg.lr * (step + 1) / tcfg.warmup
        p = (step - tcfg.warmup) / max(1, tcfg.steps - tcfg.warmup)
        return tcfg.lr * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * p)))

    @torch.no_grad()
    def evaluate() -> dict[str, float]:
        model.eval()
        sums: dict[str, float] = {}
        for row in val_idx:
            _, parts = losses(model, va.batch(row, device), cw, lw)
            for k, v in parts.items():
                sums[k] = sums.get(k, 0.0) + v.item()
        model.train()
        return {k: v / len(val_idx) for k, v in sums.items()}

    run_dir.mkdir(parents=True, exist_ok=True)
    log = []
    best = float("inf")
    progress(f"device={device} params={model.n_params():,} train_windows={len(tr.starts):,} "
             f"setups={'on (model B)' if mcfg.use_setups else 'off (model A)'} | weights: next-candle {lw.lm}, "
             f"decision {lw.decision}, structure {lw.structure}, near-level x{lw.near_level} | keep best by {metric}")
    if metric == "structure" and "brk_hi" not in tr.d:
        raise SystemExit("This dataset has no structure labels. Re-run candles-build and dataset-build.")
    t0 = time.time()
    for step in range(tcfg.steps):
        for g in opt.param_groups:
            g["lr"] = lr_at(step)
        loss, tparts = losses(model, tr.sample(tcfg.batch_size, rng, device), cw, lw)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        if (step + 1) % tcfg.eval_every == 0 or step + 1 == tcfg.steps:
            v = evaluate()
            score = v[metric]
            improved = score < best
            if improved:
                best = score
                torch.save({"model": model.state_dict(), "model_cfg": mcfg.to_dict(), "train_cfg": asdict(tcfg),
                            "step": step + 1, "val": v, "selected_by": metric}, run_dir / "best.pt")
            log.append({"step": step + 1, **{f"train_{k}": x.item() for k, x in tparts.items()},
                        **{f"val_{k}": x for k, x in v.items()}, "secs": round(time.time() - t0, 1)})
            struct_txt = (f" break {v['break']:.3f} event {v['event']:.3f}" if "event" in v else "")
            progress(f"step {step + 1:>6} | val next-candle {v['lm']:.3f} decision {v['decision']:.3f}{struct_txt}"
                     f"{'  *best' if improved else ''} | {time.time() - t0:.0f}s")
    (run_dir / "train_log.json").write_text(json.dumps(log, indent=2))
    (run_dir / "config.json").write_text(json.dumps({"model": mcfg.to_dict(), "train": asdict(tcfg),
                                                     "data_dir": str(data_dir)}, indent=2))
    return {"best_val_loss": best, "selected_by": metric, "best_val_decision_loss": best, "log": log}


def load_model(run_dir: Path, device: torch.device) -> TradingGPT:
    ck = torch.load(run_dir / "best.pt", map_location=device, weights_only=False)
    model = TradingGPT(ModelConfig(**ck["model_cfg"])).to(device)
    model.load_state_dict(ck["model"])
    model.eval()
    return model
