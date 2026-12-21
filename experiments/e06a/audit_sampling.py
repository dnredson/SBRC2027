"""Audit: sampling regularity of raw traces and DTracker (count window) vs offline
(time window) D(tau) on the real physical traces of E0.2 and E0.5."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from features import load_e02, load_e05, local_features, replay_index  # noqa: E402
from freshbind.dfunction import DTracker, predict  # noqa: E402

LAGS = (0.25, 1, 2, 5, 10, 15, 30)


def main():
    out_dir = Path("analysis/e06a/audit")
    out_dir.mkdir(parents=True, exist_ok=True)
    per_ds = {}
    dmax, dmean, pmax = [], [], []
    for meta, t, u in list(load_e02(Path.home() / "freshbind-e02.tar.gz")) + list(
            load_e05("results/e05/campaign/raw", "results/e05/dataset/runs.csv")):
        dt = np.diff(t)
        key = meta["dataset"] + ":" + meta["device"]
        s = per_ds.setdefault(key, dict(traces=0, intervals=0, dev_gt_10pct=0, dev_gt_50pct=0, max_dt=0.0,
                                         mean_dt=[], p99_dt=[]))
        s["traces"] += 1
        s["intervals"] += len(dt)
        s["dev_gt_10pct"] += int(np.sum(np.abs(dt - 0.25) > 0.025))
        s["dev_gt_50pct"] += int(np.sum(np.abs(dt - 0.25) > 0.125))
        s["max_dt"] = max(s["max_dt"], float(dt.max()))
        s["mean_dt"].append(float(dt.mean()))
        s["p99_dt"].append(float(np.quantile(dt, .99)))
        # equivalence on the 5 s grid, phase 0 (every message)
        sent, _, _ = replay_index(t, 5, 0)
        obs = sent[t[sent] >= t[0] + 120]
        off = local_features(t, u, obs, 120)
        tr = DTracker(window_s=120)
        j = 0
        for i, x in enumerate(u):
            tr.update(float(x))
            while j < len(obs) and obs[j] == i:
                snap = tr.snapshot()
                diffs = [abs(a - off["D%g" % l][j]) for l, a in zip(LAGS, snap) if a is not None]
                dmax.append(max(diffs))
                dmean.append(float(np.mean(diffs)))
                for age in (1.0, 4.0, 12.0, 25.0):
                    off_curve = [off["D%g" % l][j] for l in LAGS]
                    pmax.append(abs(predict(snap, age) - predict([None if np.isnan(v) else v for v in off_curve], age)))
                j += 1
    for s in per_ds.values():
        s["mean_dt"] = float(np.mean(s["mean_dt"]))
        s["p99_dt"] = float(np.max(s["p99_dt"]))
        s["share_dev_gt_10pct"] = s["dev_gt_10pct"] / s["intervals"]
    res = dict(sampling=per_ds, dtracker_vs_offline=dict(
        observations=len(dmax), D_abs_diff_max_pp=float(np.max(dmax)), D_abs_diff_p99_pp=float(np.quantile(dmax, .99)),
        D_abs_diff_mean_pp=float(np.mean(dmean)), predicted_risk_abs_diff_max_pp=float(np.max(pmax)),
        predicted_risk_abs_diff_p99_pp=float(np.quantile(pmax, .99))))
    (out_dir / "sampling_and_equivalence.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
