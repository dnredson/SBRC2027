"""Freeze the v1 candidates for the independent E0.6b validation.

Fitted on the full E0.6a development table (E0.2 + valid E0.5 runs).  Choices were
fixed from the inner-partition selections of E0.6a (not from held-out aggregates):
  age_only       Ridge(alpha=10) on (age, log1p(age), sqrt(age))
  te_a           D_A(lag 1 message) * age / T     (variant 'lin', selected in 24/24 folds)
  te_b           D(tau) over a 120 s local window, linear interpolation, hold beyond 30 s,
                 transmitted as 7 bytes (uint8, 0.5 pp)          (selected majority variant)
  gb_rel_b       HistGB risk, scenario-B relative features (no absolute CPU)  [primary GB]
  gb_rel_a       HistGB risk, scenario-A relative features (no payload)       [secondary GB]
  cpu_gb_rel_b   HistGB of u(t_dec) - last_cpu on scenario-B relative features (direct CPU)
HistGB: depth 6, min_samples_leaf 200, lr 0.05, 300 iterations (chosen in 100% of inner
selections; this is the grid edge, a documented limitation).  Nothing here may be
refitted after E0.6b data are seen.
"""
import argparse
import hashlib
import importlib.metadata as md
import json
import pickle
import platform
import sys
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_dev import REL_A, REL_B  # noqa: E402
from freshbind.portable_hgb import PortableHGB, export  # noqa: E402

PARAMS = dict(loss="squared_error", learning_rate=0.05, max_iter=300, early_stopping=False, random_state=0,
              max_depth=6, min_samples_leaf=200)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", type=Path, default=Path("results/e06a/dev.npz"))
    ap.add_argument("--out", type=Path, default=Path("models/freshbind-v1"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)            # a frozen directory is never overwritten
    with np.load(a.dev) as z:
        d = dict(z)
    y, cpu = d["target"], d["cpu_dec"]
    arts = {}
    age = d["age_s"]
    basis = np.column_stack((age, np.log1p(age), np.sqrt(age)))
    r = Ridge(alpha=10).fit(basis, y)
    (a.out / "age_only.json").write_text(json.dumps(dict(
        format="freshbind-portable-linear", version=1, basis=["age_s", "log1p(age_s)", "sqrt(age_s)"],
        coef=[float(c) for c in r.coef_], intercept=float(r.intercept_), clip=[0.0, 100.0])))
    arts["age_only"] = dict(role="reference", file="age_only.json")
    (a.out / "te_a.json").write_text(json.dumps(dict(
        format="freshbind-te-a", version=1, k_messages=8, scale="lin", rule="D_A(1 msg) * min(age/T, 1); "
        "beyond one interval: D_A * min(sqrt(age/T), 2)", fallback="age_only.json")))
    arts["te_a"] = dict(role="temporal estimator, scenario A (no payload)", file="te_a.json")
    (a.out / "te_b.json").write_text(json.dumps(dict(
        format="freshbind-te-b", version=1, window_s=120, lags_s=[0.25, 1, 2, 5, 10, 15, 30], interp="lin",
        below_first_lag="linear to 0", beyond_last_lag="hold", encoding="uint8, 0.5 pp steps, 255 = unavailable",
        payload_bytes=7, fallback="age_only.json", implementation="freshbind/dfunction.py")))
    arts["te_b"] = dict(role="temporal estimator, scenario B (7-byte local descriptor)", file="te_b.json")
    models = (("gb_rel_b", REL_A + REL_B, y, None), ("gb_rel_a", REL_A, y, None),
              ("cpu_gb_rel_b", REL_A + REL_B, cpu - d["last_cpu"], "last_cpu"))
    rng = np.random.default_rng(0)
    check = rng.choice(len(y), 3000, replace=False)
    for name, cols, target, offset in models:
        X = np.column_stack([d[c] for c in cols])
        m = HistGradientBoostingRegressor(**PARAMS).fit(X, target)
        (a.out / (name + ".pkl")).write_bytes(pickle.dumps(m, protocol=5))
        spec = export(m, cols, offset_feature=offset)
        (a.out / (name + ".portable.json")).write_text(json.dumps(spec, separators=(",", ":")))
        port = PortableHGB(spec)
        sk = np.clip(m.predict(X[check]) + (d[offset][check] if offset else 0), 0, 100)
        pp = np.array([port.predict_one({c: float(d[c][i]) for c in cols + ([offset] if offset else [])})
                       for i in check])
        diff = float(np.max(np.abs(sk - pp)))
        assert diff < 1e-6, (name, diff)
        arts[name] = dict(role={"gb_rel_b": "GB risk, relative features, scenario B [primary]",
                                "gb_rel_a": "GB risk, relative features, scenario A [secondary]",
                                "cpu_gb_rel_b": "direct CPU predictor (comparative)"}[name],
                          file=name + ".portable.json", features=cols, offset_feature=offset,
                          hyperparameters={k: v for k, v in PARAMS.items()},
                          portable_vs_sklearn_max_abs_diff=diff, portable_check_rows=len(check))
    manifest = dict(
        frozen_before="E0.6b collection (no E0.6b data existed when this was created)",
        development_data=dict(file=str(a.dev), sha256=sha(a.dev), rows=int(len(y)), runs=int(len(set(d["run"]))),
                              note="E0.2 (seeds 101-105) + valid E0.5 runs (107); E0.1 pilot excluded"),
        environment=dict(python=platform.python_version(),
                         packages={p: md.version(p) for p in ("numpy", "scipy", "scikit-learn")}),
        artifacts=arts, files={p.name: sha(p) for p in sorted(a.out.iterdir())})
    (a.out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    with (a.out / "SHA256SUMS").open("w") as f:
        for p in sorted(a.out.iterdir()):
            if p.name != "SHA256SUMS":
                f.write("%s  %s\n" % (sha(p), p.name))
    print(json.dumps({k: v.get("portable_vs_sklearn_max_abs_diff", "-") for k, v in arts.items()}))


if __name__ == "__main__":
    main()
