"""End-to-end: synthetic candles -> features -> dataset -> train -> evaluate."""
from dataclasses import asdict

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from tgpt.candles.build import BuildConfig, build_symbol  # noqa: E402
from tgpt.candles.dataset import build_dataset, load_meta, load_split  # noqa: E402
from tgpt.candles.evaluate import evaluate, guard_test, predict  # noqa: E402
from tgpt.candles.model import ModelConfig, TradingGPT  # noqa: E402
from tgpt.candles.report import combine, edge_table  # noqa: E402
from tgpt.candles.synthetic import make_minutes  # noqa: E402
from tgpt.candles.train import TrainConfig, load_model, train  # noqa: E402


def test_model_is_causal():
    cfg = ModelConfig(vocab=109, n_feats=16, n_setups=30, context=32, d_model=32, n_layers=2, n_heads=4,
                      dropout=0.0)
    m = TradingGPT(cfg).eval()
    tok = torch.randint(1, 109, (1, 32))
    ft = torch.randn(1, 32, 16)
    st = torch.zeros(1, 32, 30)
    _, a = m(tok, ft, st)
    tok2, ft2 = tok.clone(), ft.clone()
    tok2[0, 20:] = 5
    ft2[0, 20:] += 3
    _, b = m(tok2, ft2, st)
    assert torch.allclose(a[0, :20], b[0, :20], atol=1e-5)  # the past can't see the future
    assert not torch.allclose(a[0, 20:], b[0, 20:])


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    root = tmp_path_factory.mktemp("pipe")
    cfg = BuildConfig(timeframe=5)
    vix = make_minutes(40, seed=7, price=14, index=True)
    frames = {
        "NSE_AAA-EQ": build_symbol(make_minutes(40, seed=1), "NSE_AAA-EQ", cfg, vix),
        "NSE_NIFTY50-INDEX": build_symbol(make_minutes(40, seed=2, index=True), "NSE_NIFTY50-INDEX", cfg, vix),
    }
    out = root / "dataset"
    meta = build_dataset(frames, out, asdict(cfg))
    return root, out, meta


def test_dataset_split_and_meta(dataset):
    _, out, meta = dataset
    assert meta["rows"]["train"] == 2 * 20 * 75 and meta["rows"]["val"] == 2 * 12 * 75
    tr = load_split(out, "train")
    assert tr["feats"].shape[1] == len(meta["features"]) and tr["setups"].shape[1] == len(meta["setups"])
    assert list(tr["seg_start"]) == [0, 1500] and tr["tradable"][:1500].all() and not tr["tradable"][1500:].any()
    assert np.isfinite(tr["feats"]).all()
    va = load_split(out, "val")
    assert tr["ts"].max() < va["ts"].min()  # validation strictly after train


def test_setup_report_runs(dataset):
    _, out, meta = dataset
    t = edge_table(load_split(out, "train"), meta["setups"], meta["setup_direction"])
    v = edge_table(load_split(out, "val"), meta["setups"], meta["setup_direction"])
    table = combine(t, v)
    assert len(table) == len(meta["setups"]) + 1


def test_train_predict_evaluate(dataset, tmp_path):
    _, out, meta = dataset
    run_dir = tmp_path / "run"
    mcfg = ModelConfig(context=32, d_model=32, n_layers=1, n_heads=2)
    res = train(out, run_dir, mcfg, TrainConfig(steps=20, batch_size=8, eval_every=10, eval_batches=2,
                                                device="cpu"), progress=lambda *_: None)
    assert (run_dir / "best.pt").exists() and np.isfinite(res["best_val_decision_loss"])
    model = load_model(run_dir, torch.device("cpu"))
    va = load_split(out, "val")
    probs = predict(model, va, torch.device("cpu"), batch=16)
    assert np.isfinite(probs).all() and np.allclose(probs.sum(1), 1, atol=1e-4)  # every bar scored once
    r = evaluate(out, run_dir, "val", "cpu")
    assert r["bars_scored"] > 0 and "book_setups_only" in r["backtest"]
    st = r["structure"]
    assert st["break_pdh"]["n"] > 0 and "always_reject" in st["level_events"]["backtest"]
    assert (run_dir / "eval_val.json").exists()


def test_model_a_ignores_setups(dataset, tmp_path):
    _, out, _ = dataset
    run_dir = tmp_path / "a"
    train(out, run_dir, ModelConfig(context=16, d_model=16, n_layers=1, n_heads=2, use_setups=False),
          TrainConfig(steps=5, batch_size=4, eval_every=5, eval_batches=1, device="cpu"), progress=lambda *_: None)
    model = load_model(run_dir, torch.device("cpu"))
    assert model.setup is None


def test_test_split_guard(dataset, tmp_path):
    _, out, _ = dataset
    with pytest.raises(SystemExit):
        guard_test(out, tmp_path, final=False)
    guard_test(out, tmp_path, final=True)
    assert (out / "TEST_SPLIT_USED.txt").read_text().count("run=") == 1


def test_dataset_has_structure(dataset):
    _, out, meta = dataset
    tr = load_split(out, "train")
    for k in ("brk_hi", "brk_lo", "ev_label", "ev_side", "near_level", "ev_cont_ret"):
        assert k in tr and len(tr[k]) == len(tr["tokens"])
    assert "vix_level" in meta["features"] and (tr["ev_label"] >= 0).sum() > 0
    assert meta["event_counts"]["train"]["chop"] >= 0


def test_structure_weights_and_finetune(dataset, tmp_path):
    from tgpt.candles.model import LossWeights, losses
    from tgpt.candles.train import Windows, class_weights

    _, out, meta = dataset
    w = Windows(load_split(out, "train"), 16, True)
    batch = w.sample(4, np.random.default_rng(0), torch.device("cpu"))
    m = TradingGPT(ModelConfig(context=16, d_model=16, n_layers=1, n_heads=2, n_feats=len(meta["features"])))
    _, parts = losses(m, batch, class_weights(meta), LossWeights())
    assert {"lm", "decision", "structure", "break", "event"} <= set(parts)
    lo, _ = losses(m, batch, class_weights(meta), LossWeights(structure=0.0))
    hi, _ = losses(m, batch, class_weights(meta), LossWeights(structure=10.0))
    assert hi > lo  # structure weight really changes the objective

    pre, ft = tmp_path / "pre", tmp_path / "ft"
    small = ModelConfig(context=16, d_model=16, n_layers=1, n_heads=2)
    train(out, pre, small, TrainConfig(steps=4, batch_size=4, eval_every=4, eval_batches=1, device="cpu",
                                       struct_weight=0.0), progress=lambda *_: None)
    msgs = []
    res = train(out, ft, ModelConfig(context=16, d_model=16, n_layers=1, n_heads=2),
                TrainConfig(steps=4, batch_size=4, eval_every=4, eval_batches=1, device="cpu",
                            init_from=str(pre / "best.pt")), progress=msgs.append)
    assert any("fine-tuning from" in x and "loaded" in x for x in msgs) and res["selected_by"] == "structure"
