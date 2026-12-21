"""Build the E0.6a development table (E0.2 + valid E0.5 runs) with causal features,
targets, grouping metadata and, for E0.5 rows, the frozen v0 predictions (joined
exactly from results/e05/dataset/e05_rows.npz)."""
import argparse
import csv
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from features import PERIODS, load_e02, load_e05, trace_rows  # noqa: E402

V0 = ("gb_a3", "rf_a3", "gb_a6", "age_only", "fb_stat", "stat_age", "constant")


def key(run_idx, period, phase, row):
    pidx = np.searchsorted(PERIODS, period)
    phidx = np.round(phase / period * 4).astype(int)
    return ((run_idx.astype(np.int64) * 4 + pidx) * 4 + phidx) * 10000 + row.astype(np.int64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--e02", type=Path, default=Path.home() / "freshbind-e02.tar.gz")
    ap.add_argument("--e05-raw", type=Path, default=Path("results/e05/campaign/raw"))
    ap.add_argument("--e05-dataset", type=Path, default=Path("results/e05/dataset"))
    ap.add_argument("--out", type=Path, default=Path("results/e06a/dev.npz"))
    ap.add_argument("--per-period", type=int, default=1000)
    a = ap.parse_args()
    rng = np.random.default_rng(2026)
    parts = []
    for loader in (load_e02(a.e02), load_e05(a.e05_raw, a.e05_dataset / "runs.csv")):
        for meta, t, u in loader:
            assert np.all(np.diff(t) > 0) and np.isfinite(u).all(), meta["run"]
            parts.append(trace_rows(t, u, meta, rng, a.per_period))
            print(meta["run"], len(parts[-1]["target"]), flush=True)
    data = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    # join frozen v0 predictions for E0.5 rows
    runs = [r["run"] for r in csv.DictReader(open(a.e05_dataset / "runs.csv"))]
    run_index = {r: i for i, r in enumerate(runs)}
    with np.load(a.e05_dataset / "e05_rows.npz") as z:
        k05 = key(z["run_index"], z["period_s"], z["phase_s"], z["decision_row"])
        order = np.argsort(k05)
        k05s = k05[order]
        preds = {m: z["pred_" + m][order] for m in V0}
        tgt05 = z["target"][order]
    is05 = data["dataset"] == "e05"
    ridx = np.array([run_index.get(r, -1) for r in data["run"]])
    kd = key(ridx[is05], data["period_s"][is05], data["phase_s"][is05], data["decision_row"][is05])
    pos = np.searchsorted(k05s, kd)
    assert np.all(k05s[pos] == kd), "join failed"
    assert np.allclose(tgt05[pos], data["target"][is05]), "target mismatch between E0.5 replays"
    for m in V0:
        col = np.full(len(data["target"]), np.nan)
        col[is05] = preds[m][pos]
        data["v0_" + m] = col
    a.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(a.out, **data)
    print("rows", len(data["target"]), "runs", len(set(data["run"])), "groups", sorted(set(data["group"])))


if __name__ == "__main__":
    main()
