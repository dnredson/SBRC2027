"""Freeze the E0.3 Age-only Ridge and the constant baseline BEFORE E0.5 collection.

E0.3 evaluated these by LOSO but never serialised a final model.  They are fitted
here on the five E0.2 campaigns only (same specification as experiments/e03/
train.py), so E0.5 can evaluate them without touching confirmatory data.
models/freshbind-v0 is left untouched; this writes models/freshbind-v0-addendum.
"""
import argparse
from hashlib import sha256
import importlib.metadata as md
import json
import pickle
import platform
from pathlib import Path

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def digest(p):
    return sha256(Path(p).read_bytes()).hexdigest()


def age_basis(age):
    return np.column_stack((age, np.log1p(age), np.sqrt(age)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", type=Path, help="results/e03/dataset/A-10.npz")
    ap.add_argument("output", type=Path)
    a = ap.parse_args()
    a.output.mkdir(parents=True, exist_ok=False)  # never overwrite a frozen addendum
    with np.load(a.dataset) as d:
        age, y = d["age_s"], d["target"]
    pipe = make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                         StandardScaler(), Ridge(alpha=10)).fit(age_basis(age), y)
    (a.output / "reference-age-ridge.pkl").write_bytes(pickle.dumps(pipe, protocol=5))
    scaler, ridge = pipe[1], pipe[2]
    coef = ridge.coef_ / scaler.scale_
    intercept = float(ridge.intercept_ - np.sum(ridge.coef_ * scaler.mean_ / scaler.scale_))
    portable = dict(format="freshbind-portable-linear", version=1, basis=["age_s", "log1p(age_s)", "sqrt(age_s)"],
                    coef=[float(c) for c in coef], intercept=intercept, clip=[0.0, 100.0])
    (a.output / "reference-age-ridge.portable.json").write_text(json.dumps(portable))
    check = np.clip(pipe.predict(age_basis(age)), 0, 100)
    port = np.clip(age_basis(age) @ coef + intercept, 0, 100)
    constant = dict(format="freshbind-constant", version=1, value=float(y.mean()))
    (a.output / "reference-constant.json").write_text(json.dumps(constant))
    manifest = dict(
        note="Frozen before any E0.5 data was collected; fitted on E0.2 seeds 101-105 only.",
        source_dataset=dict(path=str(a.dataset), sha256=digest(a.dataset), rows=int(len(y))),
        spec="E0.3 'age' model: median imputer + StandardScaler + Ridge(alpha=10) on (age, log1p(age), sqrt(age))",
        portable_vs_sklearn_max_abs_diff_pp=float(np.max(np.abs(check - port))),
        in_sample_mae_pp=dict(age_ridge=float(np.mean(np.abs(check - y))),
                              constant=float(np.mean(np.abs(constant["value"] - y)))),
        environment=dict(python=platform.python_version(),
                         packages={p: md.version(p) for p in ("numpy", "scikit-learn")}),
        files={p.name: digest(p) for p in sorted(a.output.iterdir())})
    (a.output / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
