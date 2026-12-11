"""TradingGPT: a small causal transformer over candle tokens (nanoGPT style).

Input per bar t:  candle token  +  candle features  (+ book setup flags in model B)
Outputs per bar, each using only bars <= t (causal attention):
  next_token head: predicts the NEXT candle token          (the market's "grammar")
  decision head:   flat / up / down in the next hour        (when a trade works)
  break_hi/lo:     will the rest of today break PDH / PDL?  (market structure)
  event head:      at a PDH/PDL approach: chop / continue / reject (market structure)
How much each lesson counts is set by loss weights (see LossWeights).
Model A = candles only (use_setups=False). Model B = candles + book setups (use_setups=True).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class ModelConfig:
    vocab: int = 109
    n_feats: int = 16
    n_setups: int = 30
    use_setups: bool = True
    context: int = 96        # bars of memory (96 x 5 min = about 1.3 trading days)
    d_model: int = 128
    n_layers: int = 4
    n_heads: int = 4
    dropout: float = 0.1
    n_classes: int = 3

    def to_dict(self) -> dict:
        return asdict(self)


class Block(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.ln1 = nn.LayerNorm(cfg.d_model)
        self.qkv = nn.Linear(cfg.d_model, 3 * cfg.d_model)
        self.proj = nn.Linear(cfg.d_model, cfg.d_model)
        self.ln2 = nn.LayerNorm(cfg.d_model)
        self.mlp = nn.Sequential(nn.Linear(cfg.d_model, 4 * cfg.d_model), nn.GELU(),
                                 nn.Linear(4 * cfg.d_model, cfg.d_model), nn.Dropout(cfg.dropout))
        self.n_heads = cfg.n_heads
        self.dropout = cfg.dropout

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, t, d = x.shape
        q, k, v = self.qkv(self.ln1(x)).split(d, dim=2)
        q, k, v = (z.view(b, t, self.n_heads, d // self.n_heads).transpose(1, 2) for z in (q, k, v))
        y = F.scaled_dot_product_attention(q, k, v, is_causal=True,
                                           dropout_p=self.dropout if self.training else 0.0)
        x = x + self.proj(y.transpose(1, 2).reshape(b, t, d))
        return x + self.mlp(self.ln2(x))


class TradingGPT(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.cfg = cfg
        self.tok = nn.Embedding(cfg.vocab, cfg.d_model)
        self.pos = nn.Embedding(cfg.context, cfg.d_model)
        self.feat = nn.Linear(cfg.n_feats, cfg.d_model)
        self.setup = nn.Linear(cfg.n_setups, cfg.d_model, bias=False) if cfg.use_setups else None
        self.drop = nn.Dropout(cfg.dropout)
        self.blocks = nn.ModuleList(Block(cfg) for _ in range(cfg.n_layers))
        self.ln_f = nn.LayerNorm(cfg.d_model)
        self.next_token = nn.Linear(cfg.d_model, cfg.vocab)
        self.decision = nn.Linear(cfg.d_model, cfg.n_classes)
        self.break_hi = nn.Linear(cfg.d_model, 2)
        self.break_lo = nn.Linear(cfg.d_model, 2)
        self.event = nn.Linear(cfg.d_model, 3)
        self.apply(self._init)

    @staticmethod
    def _init(m: nn.Module) -> None:
        if isinstance(m, (nn.Linear, nn.Embedding)):
            nn.init.normal_(m.weight, std=0.02)
        if isinstance(m, nn.Linear) and m.bias is not None:
            nn.init.zeros_(m.bias)

    def n_params(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def forward(self, tokens, feats, setups=None):
        h = self.heads(tokens, feats, setups)
        return h["lm"], h["decision"]

    def heads(self, tokens, feats, setups=None) -> dict[str, torch.Tensor]:
        """All outputs at once (used for training and structure evaluation)."""
        b, t = tokens.shape
        x = self.tok(tokens) + self.pos(torch.arange(t, device=tokens.device)) + self.feat(feats)
        if self.setup is not None:
            x = x + self.setup(setups.float())
        x = self.drop(x)
        for blk in self.blocks:
            x = blk(x)
        x = self.ln_f(x)
        return {"lm": self.next_token(x), "decision": self.decision(x), "break_hi": self.break_hi(x),
                "break_lo": self.break_lo(x), "event": self.event(x)}


@dataclass
class LossWeights:
    """How much each lesson counts. Structure gets the most weight by default."""
    lm: float = 0.1          # next candle (grammar): small, it's only a helper lesson
    decision: float = 1.0    # flat/up/down in the next hour
    structure: float = 3.0   # PDH/PDL break + level events: the main exam
    near_level: float = 5.0  # bars near PDH/PDL/opening range count this many times more in the decision loss


def _masked_ce(logits, target, sample_w=None, class_w=None):
    """Cross-entropy over positions with target >= 0, optionally weighted per position."""
    t = target.long()
    mask = t >= 0
    if not mask.any():
        return logits.sum() * 0.0
    ce = F.cross_entropy(logits[mask], t[mask], weight=class_w, reduction="none")
    if sample_w is None:
        return ce.mean()
    w = sample_w[mask]
    return (ce * w).sum() / w.sum().clamp(min=1e-8)


def losses(model: TradingGPT, batch: dict, class_weights: torch.Tensor, weights: LossWeights | float = None):
    """Returns (total, parts) where parts holds the detached value of each lesson."""
    if weights is None or isinstance(weights, (int, float)):
        weights = LossWeights(lm=0.5 if weights is None else float(weights), structure=0.0, near_level=1.0)
    out = model.heads(batch["tokens"], batch["feats"], batch.get("setups"))
    v = out["lm"].size(-1)
    tgt = batch["tokens"][:, 1:].long().clone()
    tgt[tgt == 0] = -1  # unknown tokens are ignored
    lm = _masked_ce(out["lm"][:, :-1].reshape(-1, v), tgt.reshape(-1))
    near = batch.get("near_level")
    sw = None if near is None else (1.0 + (weights.near_level - 1.0) * near.float()).reshape(-1)
    dec = _masked_ce(out["decision"].reshape(-1, 3), batch["label"].reshape(-1), sw, class_weights)
    total = weights.lm * lm + weights.decision * dec
    parts = {"lm": lm.detach(), "decision": dec.detach()}
    if "brk_hi" in batch:
        bh = _masked_ce(out["break_hi"].reshape(-1, 2), batch["brk_hi"].reshape(-1))
        bl = _masked_ce(out["break_lo"].reshape(-1, 2), batch["brk_lo"].reshape(-1))
        ev = _masked_ce(out["event"].reshape(-1, 3), batch["ev_label"].reshape(-1))
        struct = (bh + bl) / 2 + ev
        total = total + weights.structure * struct
        parts.update({"structure": struct.detach(), "break": ((bh + bl) / 2).detach(), "event": ev.detach()})
    return total, parts
