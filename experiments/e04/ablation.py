"""E0.4 feature ablation with leave-one-seed-out (whole physical campaigns).

Estimators, hyper-parameters, imputation, clipping and folds are identical to
E0.3 (experiments/e03/train.py).  Only the input columns change.  Each
(configuration, model, held-out seed) job is checkpointed on disk; an existing
valid output is never recomputed or overwritten.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import pickle
import sys

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor  # noqa: E402
from sklearn.impute import SimpleImputer  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from freshbind.stat_model import StatModel, VARIANTS  # noqa: E402

SEEDS = (101, 102, 103, 104, 105)
BASIC = ("mean_cpu", "std_cpu")                                   # order-invariant level/dispersion
TEMPORAL = ("mean_abs_step", "slope", "delta_1s", "delta_5s", "delta_10s")  # order-dependent, lags 1/5/10 s
MSG = ("msg_delta1", "msg_absdelta_mean", "msg_std")              # last K=3 messages (supplement)
SETS = {
    "A1": ("age_s",),
    "A2": ("last_cpu",),
    "A3": ("age_s", "last_cpu"),
    "A4": ("age_s", "last_cpu", *BASIC),
    "A5": ("age_s", "last_cpu", *TEMPORAL),
    "A6": ("age_s", "last_cpu", *BASIC, *TEMPORAL),   # exact E0.3 FEATURES order
    "A7": ("age_s", "last_cpu", *MSG),
}
# (config id, feature set, window in seconds).  A1-A3, A7 do not depend on the window.
CONFIGS = [(f"{s}-10", s, 10) for s in SETS] + [
    (f"{s}-{w}", s, w) for w in (30, 60) for s in ("A4", "A5", "A6")]
MODELS = ("boosting", "forest")


def estimator(name):
    model = (GradientBoostingRegressor(n_estimators=60, max_depth=3, min_samples_leaf=80,
                                       subsample=.5, random_state=2027) if name == "boosting" else
             RandomForestRegressor(n_estimators=32, max_depth=8, min_samples_leaf=80,
                                   max_samples=.35, random_state=2027, n_jobs=1))
    return make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True), model)


def load(dataset, msg, window):
    with np.load(dataset / f"A-{window}.npz") as d:
        data = dict(d)
    with np.load(msg) as m:
        data.update(dict(m))
    return data


def run_job(args):
    dataset, msg, out, config, feature_set, window, model_name, seed = args
    target_dir = out / "folds" / config / model_name
    pred_path, model_path = target_dir / f"{seed}.npy", target_dir / f"{seed}.pkl"
    if pred_path.exists() and model_path.exists():
        return config, model_name, seed, "skipped"
    data = load(dataset, msg, window)
    x = np.column_stack([data[k] for k in SETS[feature_set]])
    y, seeds = data["target"], data["seed"]
    test = seeds == seed
    assert set(data["campaign"][test]).isdisjoint(data["campaign"][~test])
    model = estimator(model_name).fit(x[~test], y[~test])
    pred = np.clip(model.predict(x[test]), 0, 100)
    target_dir.mkdir(parents=True, exist_ok=True)
    tmp = model_path.with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(model, protocol=5))
    tmp.replace(model_path)
    np.save(target_dir / f"{seed}.tmp.npy", pred)
    (target_dir / f"{seed}.tmp.npy").replace(pred_path)
    return config, model_name, seed, "done"


def run_stat(dataset, msg, out):
    data = load(dataset, msg, 10)
    y, seeds = data["target"], data["seed"]
    result = {}
    for name, inputs in VARIANTS.items():
        pred = np.full(len(y), np.nan)
        for seed in SEEDS:
            test = seeds == seed
            model = StatModel.fit({k: data[k][~test] for k in inputs}, y[~test], inputs)
            pred[test] = model.predict({k: data[k][test] for k in inputs})
            path = out / "folds" / name / "stat" / f"{seed}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(model.to_json())
        assert np.isfinite(pred).all()
        result[name] = pred
        print("stat", name, "MAE", np.mean(np.abs(pred - y)), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path, help="results/e03/dataset")
    parser.add_argument("msg", type=Path, help="results/e04/dataset/A-msg.npz")
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = parser.parse_args()
    jobs = [(args.dataset, args.msg, args.output, c, s, w, m, seed)
            for c, s, w in CONFIGS for m in MODELS for seed in SEEDS]
    with ProcessPoolExecutor(args.workers) as pool:
        for status in pool.map(run_job, jobs):
            print(*status, flush=True)
    stat = run_stat(args.dataset, args.msg, args.output)
    # Assemble aligned out-of-fold predictions.
    base = load(args.dataset, args.msg, 10)
    keep = ("seed", "profile", "period_s", "phase_s", "decision_row", "age_s", "last_cpu", "target")
    preds = {k: base[k] for k in keep}
    seeds = base["seed"]
    for config, _, _ in CONFIGS:
        for m in MODELS:
            col = np.full(len(seeds), np.nan)
            for seed in SEEDS:
                col[seeds == seed] = np.load(args.output / "folds" / config / m / f"{seed}.npy")
            assert np.isfinite(col).all()
            preds[f"{m}:{config}"] = col
    for name, col in stat.items():
        preds[f"stat:{name}"] = col
    np.savez_compressed(args.output / "predictions.npz", **preds)
    (args.output / "configs.json").write_text(json.dumps(dict(
        sets=SETS, configs=CONFIGS, models=MODELS, stat_variants=VARIANTS), indent=1))


if __name__ == "__main__":
    main()
