"""Isolated inference-cost measurement for E0.4 candidates.

Run alone (no concurrent jobs).  The process is pinned to one CPU core and
BLAS/OpenMP are limited to one thread.  Model load (unpickle / JSON parse) is
timed separately from per-call inference.  Per-call timings use warm-up, many
repetitions, and report p50/p95/p99 of single-row calls (pre-processing +
predict + clip) and the median per-row time of whole-fold batch calls.
Feature construction, I/O and network are excluded.
"""
import argparse
import gc
import json
import os
import pickle
import platform
import sys
from pathlib import Path
from time import perf_counter_ns

os.environ["OPENBLAS_NUM_THREADS"] = os.environ["OMP_NUM_THREADS"] = "1"
import numpy as np  # noqa: E402
import sklearn  # noqa: E402
from threadpoolctl import threadpool_limits  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ablation import SETS, load  # noqa: E402
from freshbind.stat_model import StatModel, VARIANTS  # noqa: E402

SEEDS = (101, 102, 103, 104, 105)


def percentiles(ns):
    a = np.asarray(ns) / 1e3
    return dict(p50_us=float(np.percentile(a, 50)), p95_us=float(np.percentile(a, 95)),
                p99_us=float(np.percentile(a, 99)), mean_us=float(a.mean()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("msg", type=Path)
    parser.add_argument("ablation", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--core", type=int, default=3)
    parser.add_argument("--warmup", type=int, default=300)
    parser.add_argument("--reps", type=int, default=3000)
    parser.add_argument("--configs", nargs="*", default=["A1-10", "A3-10", "A6-10", "A7-10"])
    args = parser.parse_args()
    if hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, {args.core})
    data = load(args.dataset, args.msg, 10)
    test = data["seed"] == 101
    rng = np.random.default_rng(2027)
    rows_idx = rng.choice(np.flatnonzero(test), size=args.reps, replace=True)
    results = []
    with threadpool_limits(1):
        for config in args.configs:
            feats = SETS[config.split("-")[0]]
            x_all = np.column_stack([data[k] for k in feats])
            x_test = x_all[test]
            singles = [x_all[i:i + 1].copy() for i in rows_idx]
            for model_name in ("boosting", "forest"):
                folder = args.ablation / "folds" / config / model_name
                sizes = [(folder / f"{s}.pkl").stat().st_size for s in SEEDS]
                blob = (folder / "101.pkl").read_bytes()
                load_ns = []
                for _ in range(20):
                    t0 = perf_counter_ns()
                    model = pickle.loads(blob)
                    load_ns.append(perf_counter_ns() - t0)
                for i in range(args.warmup):
                    np.clip(model.predict(singles[i % len(singles)]), 0, 100)
                gc.collect()
                single = []
                for row in singles:
                    t0 = perf_counter_ns()
                    np.clip(model.predict(row), 0, 100)
                    single.append(perf_counter_ns() - t0)
                batch = []
                for _ in range(5):
                    t0 = perf_counter_ns()
                    np.clip(model.predict(x_test), 0, 100)
                    batch.append((perf_counter_ns() - t0) / len(x_test))
                results.append(dict(config=config, model=model_name, n_features=len(feats),
                                    serialized_bytes_median=int(np.median(sizes)),
                                    serialized_bytes_min=min(sizes), serialized_bytes_max=max(sizes),
                                    load_ms_median=float(np.median(load_ns) / 1e6),
                                    batch_ns_per_row_median=float(np.median(batch)), **percentiles(single)))
                print(results[-1], flush=True)
        for name, inputs in VARIANTS.items():
            text = (args.ablation / "folds" / name / "stat" / "101.json").read_text()
            sizes = [len((args.ablation / "folds" / name / "stat" / f"{s}.json").read_bytes()) for s in SEEDS]
            load_ns = []
            for _ in range(20):
                t0 = perf_counter_ns()
                model = StatModel.from_json(text)
                load_ns.append(perf_counter_ns() - t0)
            samples = [{k: float(data[k][i]) for k in inputs} for i in rows_idx]
            for i in range(args.warmup):
                model.predict_one(samples[i % len(samples)])
            gc.collect()
            single = []
            for s in samples:
                t0 = perf_counter_ns()
                model.predict_one(s)
                single.append(perf_counter_ns() - t0)
            results.append(dict(config=name, model="stat", n_features=len(inputs),
                                serialized_bytes_median=int(np.median(sizes)), serialized_bytes_min=min(sizes),
                                serialized_bytes_max=max(sizes), load_ms_median=float(np.median(load_ns) / 1e6),
                                batch_ns_per_row_median=float("nan"), **percentiles(single)))
            print(results[-1], flush=True)
    args.output.mkdir(parents=True, exist_ok=True)
    import csv
    with (args.output / "cost.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)
    (args.output / "cost_environment.json").write_text(json.dumps(dict(
        host=platform.node(), machine=platform.machine(), processor_model=_cpu_model(),
        python=platform.python_version(), numpy=np.__version__, sklearn=sklearn.__version__,
        pinned_core=args.core, warmup=args.warmup, reps=args.reps,
        note="single-row = pre-processing (imputer) + predict + clip; excludes feature construction, I/O, network"),
        indent=1))


def _cpu_model():
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


if __name__ == "__main__":
    main()
