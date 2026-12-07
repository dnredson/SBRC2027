"""Freeze FreshBind candidate predictors (Frente C).

Final models are fitted on the five E0.2 campaigns only (seeds 101-105), with the
same estimators and hyper-parameters evaluated by LOSO in E0.4.  No data from
future confirmatory campaigns is used.  Each artefact is exported as (i) the
sklearn pipeline pickle and (ii) a portable JSON evaluated in pure Python, and
the two are checked for agreement on every E0.2 decision row.
"""
import argparse
from hashlib import sha256
import importlib.metadata as md
import json
import pickle
import platform
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ablation import SETS, estimator, load  # noqa: E402
from freshbind.portable_trees import PortableTrees, export  # noqa: E402
from freshbind.stat_model import StatModel, VARIANTS  # noqa: E402

CANDIDATES = {
    # name: (family, feature set or stat variant, role)
    "freshbind-ml-gb-a3": ("boosting", "A3", "primary FreshBind-ML candidate"),
    "freshbind-ml-gb-a7": ("boosting", "A7", "secondary/sensitivity: message-count history"),
    "reference-gb-a6": ("boosting", "A6", "E0.3 preliminary candidate (GB, scenario A, 10 s), kept for traceability"),
    "reference-rf-a3": ("forest", "A3", "accuracy reference (RF, same inputs as primary)"),
    "freshbind-stat": ("stat", "stat_age_last_vol", "FreshBind-Stat: age x last CPU x message volatility lookup"),
    "reference-stat-age": ("stat", "stat_age", "age-only lookup (AoI-style reference)"),
}


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("msg", type=Path)
    parser.add_argument("archive", type=Path, help="freshbind-e02.tar.gz (hash recorded)")
    parser.add_argument("output", type=Path)
    parser.add_argument("--check-rows", type=int, default=0, help="0 = all rows")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    data = load(args.dataset, args.msg, 10)
    y = data["target"]
    check = np.arange(len(y)) if not args.check_rows else np.random.default_rng(2027).choice(
        len(y), args.check_rows, replace=False)
    manifest = dict(
        created_utc=__import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        training_data=dict(campaigns=["e02-101", "e02-102", "e02-103", "e02-104", "e02-105"], rows=int(len(y)),
                           scenario="A (orchestrator-visible history)", replay="experiments/e03/build_dataset.py",
                           archive=args.archive.name, archive_sha256=digest(args.archive),
                           dataset_files={p.name: digest(p) for p in (args.dataset / "A-10.npz", args.msg)}),
        target="|cpu(decision) - cpu(last delivered observation)| in pp, clipped to [0, 100]",
        environment=dict(python=platform.python_version(), machine=platform.machine(),
                         packages={p: md.version(p) for p in ("numpy", "scipy", "scikit-learn", "joblib",
                                                              "threadpoolctl")}),
        artifacts={})
    for name, (family, spec, role) in CANDIDATES.items():
        entry = dict(role=role, family=family)
        if family == "stat":
            inputs = VARIANTS[spec]
            model = StatModel.fit({k: data[k] for k in inputs}, y, inputs)
            path = args.output / f"{name}.json"
            path.write_text(model.to_json())
            reloaded = StatModel.from_json(path.read_text())
            pred = np.array(reloaded.predict({k: data[k] for k in inputs}))
            entry.update(features=list(inputs), files={path.name: digest(path)},
                         in_sample_mae_pp=float(np.mean(np.abs(pred - y))))
        else:
            feats = SETS[spec]
            x = np.column_stack([data[k] for k in feats])
            pipe = estimator(family).fit(x, y)
            pkl = args.output / f"{name}.pkl"
            pkl.write_bytes(pickle.dumps(pipe, protocol=5))
            port = args.output / f"{name}.portable.json"
            port.write_text(json.dumps(export(pipe, feats), separators=(",", ":")))
            sk = np.clip(pipe.predict(x[check]), 0, 100)
            portable = PortableTrees(port.read_text())
            pp = np.array([portable.predict_one({k: float(data[k][i]) for k in feats}) for i in check])
            diff = float(np.max(np.abs(sk - pp)))
            assert diff < 1e-6, (name, diff)
            entry.update(features=list(feats), hyperparameters={k: v for k, v in pipe[-1].get_params().items()
                                                                 if not callable(v)},
                         imputer=dict(strategy="median", add_indicator=True, keep_empty_features=True,
                                      medians=pipe[0].statistics_.tolist(),
                                      indicator_features=[] if pipe[0].indicator_ is None
                                      else pipe[0].indicator_.features_.tolist()),
                         output_clip=[0, 100], files={pkl.name: digest(pkl), port.name: digest(port)},
                         serialized_bytes=dict(pickle=pkl.stat().st_size, portable_json=port.stat().st_size),
                         portable_vs_sklearn_max_abs_diff_pp=diff, portable_check_rows=int(len(check)),
                         in_sample_mae_pp=float(np.mean(np.abs(np.clip(pipe.predict(x), 0, 100) - y))))
        manifest["artifacts"][name] = entry
        print(name, {k: v for k, v in entry.items() if k in ("files", "portable_vs_sklearn_max_abs_diff_pp")},
              flush=True)
    (args.output / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, default=str))
    with (args.output / "SHA256SUMS").open("w") as f:
        for p in sorted(args.output.iterdir()):
            if p.name != "SHA256SUMS":
                f.write(f"{digest(p)}  {p.name}\n")


if __name__ == "__main__":
    main()
