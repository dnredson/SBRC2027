"""E0.5: rebuild scenario-A decision rows from the raw physical traces and score
the frozen models.  The replay clock, target, warm-up and history definitions are
imported unchanged from E0.3/E0.4.  No model is fitted here.

Output: one NPZ with all decision rows (aligned columns) + per-run metadata CSV.
"""
import argparse
import csv
import io
import json
import os
import pickle
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments" / "e03"))
sys.path.insert(0, str(ROOT / "experiments" / "e04"))
from build_dataset import replay as replay_e03  # noqa: E402
from build_msg_history import replay as replay_msg, MSG_FEATURES  # noqa: E402
from freshbind.stat_model import StatModel  # noqa: E402
from freshbind.frozen import load as load_portable  # noqa: E402
from audit import PERIODS  # noqa: E402

A6 = ("age_s", "last_cpu", "mean_cpu", "std_cpu", "mean_abs_step", "slope", "delta_1s", "delta_5s", "delta_10s")
A3 = ("age_s", "last_cpu")


def read_trace(path):
    meta, end, rows = None, None, []
    with open(path) as f:
        for line in f:
            if line.startswith("#META"):
                meta = json.loads(line[6:])
            elif line.startswith("#END"):
                end = json.loads(line[5:])
            elif not line.startswith("elapsed_s"):
                rows.append(line)
    data = np.loadtxt(io.StringIO("".join(rows)), delimiter=",", usecols=(0, 2, 3)) if rows else np.empty((0, 3))
    return meta, end, data


def run_rows(t, u, run_index):
    """All (period, phase) replays for one trace; A-10 features + K=3 message history."""
    parts = []
    for period in PERIODS:
        for phase in np.arange(4) * period / 4:
            a10 = None
            for (scenario, window), batch in replay_e03(t, u, run_index, "x", period, phase):
                if scenario == "A" and window == 10:
                    a10 = batch
                    break
            msg = replay_msg(t, u, run_index, period, phase)
            assert np.array_equal(a10["decision_row"], msg["decision_row"])
            assert np.array_equal(a10["observation_row"], msg["observation_row"])
            row = {k: a10[k] for k in ("period_s", "phase_s", "decision_row", "observation_row", "decision_s",
                                       "observation_s", "age_s", "last_cpu", "target", *A6[2:])}
            row.update({k: msg[k] for k in MSG_FEATURES})
            parts.append(row)
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw", type=Path, help="results/e05/campaign/raw")
    ap.add_argument("--rerun", type=Path, action="append", default=[],
                    help="raw dir of protocol re-runs; a valid re-run replaces an invalid original in the primary analysis")
    ap.add_argument("output", type=Path)
    ap.add_argument("--seconds", type=int, default=300)
    args = ap.parse_args()
    runs, cols = [], []
    files = [(p, False) for p in sorted(args.raw.glob("*/*.csv"))]
    for extra in args.rerun:
        files += [(p, True) for p in sorted(extra.glob("*/*.csv"))]
    for i, (path, is_rerun) in enumerate(files):
        meta, end, data = read_trace(path)
        t, u, target = data[:, 0], data[:, 1], data[:, 2]
        ok_len = len(t) == args.seconds * 4 and end is not None
        info = dict(run=path.stem + ("-rerun" if is_rerun else ""), rerun=is_rerun, device=path.parent.name, profile=meta["profile"], mean_nominal=meta["mean"],
                    seed=meta["seed"], samples=len(t), complete=ok_len, cpu_mean_obs=float(np.nanmean(u)),
                    target_mean=float(np.mean(target)), cpu_minus_nominal_pp=float(np.nanmean(u) - 100 * meta["mean"]),
                    cpu_std_obs=float(np.nanstd(u)), nan_samples=int(np.isnan(u).sum()),
                    throttled_initial=meta.get("throttled_initial"), throttled_final=(end or {}).get("throttled_final"),
                    temp_warm_c=meta.get("temperature_after_warmup_c"), temp_final_c=(end or {}).get("temperature_final_c"),
                    schedule_sha256=meta["schedule_sha256"], python=meta["python"], host=meta["host"])
        info["valid"] = bool(ok_len and abs(info["cpu_minus_nominal_pp"]) <= 5 and info["nan_samples"] == 0
                             and info["throttled_initial"] in (None, "0x0") and info["throttled_final"] in (None, "0x0"))
        runs.append(info)
        if not (np.isfinite(u).all() and np.all(np.diff(t) > 0)):
            continue
        rows = run_rows(t, u, i)
        n = len(rows["target"])
        rows.update(run_index=np.full(n, i), device=np.full(n, info["device"]), profile=np.full(n, info["profile"]),
                    mean_nominal=np.full(n, info["mean_nominal"]), seed=np.full(n, info["seed"]),
                    valid=np.full(n, info["valid"]), rerun=np.full(n, is_rerun))
        cols.append(rows)
        print(path.stem, n, "valid" if info["valid"] else "INVALID", flush=True)
    data = {k: np.concatenate([c[k] for c in cols]) for k in cols[0]}
    # ---- frozen predictions (sklearn pickles for batch speed; portable JSON checked on a subsample) ----
    models = ROOT / "models"
    preds = {}
    for name, rel, feats in (("gb_a3", "freshbind-v0/freshbind-ml-gb-a3", A3), ("rf_a3", "freshbind-v0/reference-rf-a3", A3),
                             ("gb_a6", "freshbind-v0/reference-gb-a6", A6)):
        pipe = pickle.loads((models / (rel + ".pkl")).read_bytes())
        x = np.column_stack([data[k] for k in feats])
        preds[name] = np.clip(pipe.predict(x), 0, 100)
        port = load_portable(str(models / (rel + ".portable.json")))
        idx = np.random.default_rng(0).choice(len(x), min(3000, len(x)), replace=False)
        diff = max(abs(port.predict_one({k: float(data[k][i]) for k in feats}) - preds[name][i]) for i in idx)
        assert diff < 1e-6, (name, diff)
    age = data["age_s"]
    ridge = pickle.loads((models / "freshbind-v0-addendum/reference-age-ridge.pkl").read_bytes())
    preds["age_only"] = np.clip(ridge.predict(np.column_stack((age, np.log1p(age), np.sqrt(age)))), 0, 100)
    for name, rel in (("fb_stat", "freshbind-v0/freshbind-stat.json"), ("stat_age", "freshbind-v0/reference-stat-age.json")):
        m = StatModel.from_json((models / rel).read_text())
        preds[name] = np.array(m.predict({k: data[k] for k in m.inputs}))
    preds["constant"] = np.full(len(age), json.loads((models / "freshbind-v0-addendum/reference-constant.json").read_text())["value"])
    args.output.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.output / "e05_rows.npz", **data, **{"pred_" + k: v for k, v in preds.items()})
    with (args.output / "runs.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(runs[0]))
        w.writeheader()
        w.writerows(runs)
    print("rows", len(age), "runs", len(runs), "valid", sum(r["valid"] for r in runs))


if __name__ == "__main__":
    main()
