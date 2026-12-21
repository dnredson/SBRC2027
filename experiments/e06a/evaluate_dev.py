"""E0.6a exploratory grouped validation of risk estimators (Frentes D/E) and direct
CPU predictors (Frente F) on E0.2 + E0.5 development data.

Outer schemes (held-out = whole physical groups):
  logo  leave-one-group-out over 14 physical groups (E0.2 seed; E0.5 device x seed)
  lodo  leave-one-device-out (ros incl. E0.2 / jetson / luffyub)
  lolo  leave-one-load-level-out (20 / 50 incl. E0.2 / 75 %)
  lopo  leave-one-dynamics-out (stable / periodic / burst / random)
Model selection (GB hyper-parameters, temporal-estimator variant) uses ONLY the
training groups of each outer fold (inner GroupKFold by physical group).
Every number here is exploratory: E0.5 had already been analysed.
"""
import argparse
import csv
import itertools
import json
import os
import time
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold

LAGS = (0.25, 1, 2, 5, 10, 15, 30)
REL_A = ["age_s", "period_s", "a_n", "a_std", "a_mad1", "a_center", "a_slope", "a_ac1", "a_d1", "a_d2", "a_d4",
         "a_D1", "a_D2", "a_D4"]
REL_B = ["b60_std", "b60_center", "b60_slope", "b60_ac1", "b60_ac4"] + ["b60_D%g" % l for l in LAGS]
SETS = {
    "abs_only_A3": ["age_s", "last_cpu"],
    "v1A_rel": REL_A,
    "v1A_abs": REL_A + ["last_cpu", "a_mean"],
    "v1B_rel": REL_A + REL_B,
    "v1B_abs": REL_A + REL_B + ["last_cpu", "a_mean", "b60_mean"],
}
GRID = [dict(max_depth=d, min_samples_leaf=l) for d in (3, 6) for l in (200, 1000)]
TE_B = [dict(window=w, interp=i, extrap=e) for w in (30, 60, 120) for i in ("lin", "loglog") for e in ("cap", "power")]
TE_A = [dict(low=l) for l in ("sqrt", "lin")]
SCHEMES = ("logo", "lodo", "lolo", "lopo", "loso", "lodso")
# Audit (21/12/2026): E0.5 load schedules depend on (profile, level, seed) but not on the device,
# so logo/lodo share exogenous schedules between train and test.  loso and lodso are
# schedule-disjoint (inner selection also grouped by seed); the earlier schemes are kept as run.
SCHEDULE_DISJOINT = ("loso", "lodso")


# ------------------------------------------------------------------ estimators
def gb(params, seed=0):
    return HistGradientBoostingRegressor(loss="squared_error", learning_rate=0.05, max_iter=300,
                                         early_stopping=False, random_state=seed, **params)


def age_basis(age):
    return np.column_stack((age, np.log1p(age), np.sqrt(age)))


def te_b(d, v, fallback):
    """Temporal statistical estimator from the local D(tau) curve: D(age)."""
    w = v["window"]
    lags = np.array(LAGS)
    D = np.column_stack([d["b%d_D%g" % (w, l)] for l in LAGS])
    age = d["age_s"]
    out = np.full(len(age), np.nan)
    for i in range(len(age)):  # vectorising across ragged NaN patterns is not worth it here
        ok = np.isfinite(D[i])
        if not ok.any():
            continue
        L, Y = lags[ok], np.maximum(D[i][ok], 1e-3)
        x = age[i]
        if x <= L[0]:
            out[i] = Y[0] * x / L[0]
        elif x >= L[-1]:
            if v["extrap"] == "power" and len(L) >= 2 and Y[-1] > 0 and Y[-2] > 0:
                k = np.log(Y[-1] / Y[-2]) / np.log(L[-1] / L[-2])
                out[i] = min(100.0, Y[-1] * (x / L[-1]) ** max(0.0, min(k, 1.0)))
            else:
                out[i] = Y[-1]
        elif v["interp"] == "loglog":
            out[i] = np.exp(np.interp(np.log(x), np.log(L), np.log(Y)))
        else:
            out[i] = np.interp(x, L, Y)
    return np.where(np.isfinite(out), out, fallback)


def te_a(d, v, fallback):
    """Message-based estimator: D_A at the transmission interval scaled to the age."""
    T, age, D1 = d["period_s"], d["age_s"], d["a_D1"]
    r = np.clip(age / T, 0, None)
    f = np.sqrt(r) if v["low"] == "sqrt" else r
    f = np.where(r > 1, np.minimum(np.sqrt(r), 2.0), f)  # ages beyond one interval: sub-linear growth, capped
    out = D1 * f
    return np.where(np.isfinite(out), out, fallback)


# ------------------------------------------------------------------ metrics
def per_run_mae(pred, y, run):
    runs, inv = np.unique(run, return_inverse=True)
    err = np.bincount(inv, weights=np.abs(pred - y)) / np.bincount(inv)
    return dict(zip(runs, err))


def macro(pred, y, run, group):
    """Macro MAE: mean over runs within group, then over groups."""
    m = per_run_mae(pred, y, run)
    g_of = dict(zip(run, group))
    per_group = {}
    for r, e in m.items():
        per_group.setdefault(g_of[r], []).append(e)
    return float(np.mean([np.mean(v) for v in per_group.values()]))


def sub(d, mask):
    return {k: v[mask] for k, v in d.items()}


# ------------------------------------------------------------------ fold logic
def fit_select_gb(dtr, cols, target, base, inner_key="group"):
    """Inner GroupKFold(2) selection over GRID, then refit on all training rows."""
    X, y, g = np.column_stack([dtr[c] for c in cols]), dtr[target] - base(dtr), dtr[inner_key]
    inner = GroupKFold(n_splits=2)
    scores = []
    for p in GRID:
        s = []
        for itr, iva in inner.split(X, y, g):
            m = gb(p).fit(X[itr], y[itr])
            pred = np.clip(m.predict(X[iva]) + base(sub(dtr, iva)), 0, 100)
            s.append(macro(pred, dtr[target][iva], dtr["run"][iva], dtr["group"][iva]))
        scores.append(float(np.mean(s)))
    best = GRID[int(np.argmin(scores))]
    return gb(best).fit(X, y), best, scores


def select_te(dtr, kind, fallback_tr):
    variants = TE_B if kind == "B" else TE_A
    fn = te_b if kind == "B" else te_a
    scores = [macro(fn(dtr, v, fallback_tr), dtr["target"], dtr["run"], dtr["group"]) for v in variants]
    return variants[int(np.argmin(scores))], scores


def outer_folds(d, scheme):
    """yields (label, test_mask, train_mask)"""
    if scheme == "loso":
        lab = d["seed"].astype(str)
        for v in sorted(set(lab)):
            yield v, lab == v, lab != v
        return
    if scheme == "lodso":
        for g in sorted(set(d["group"][d["dataset"] == "e05"])):
            dev, seed = g.split("-")
            test = d["group"] == g
            train = (d["device"] != dev) & (d["seed"].astype(str) != seed)
            yield g, test, train
        return
    if scheme == "logo":
        lab = d["group"]
    elif scheme == "lodo":
        lab = d["device"]
    elif scheme == "lolo":
        lab = np.array(["%d" % round(100 * x) for x in d["level"]])
    else:
        lab = d["profile"]
    for v in sorted(set(lab)):
        yield v, lab == v, lab != v


def run_fold(d, test_mask, train_rows_per_run, rng_seed, train_mask=None, inner_key="group"):
    rng = np.random.default_rng(rng_seed)
    train_mask = ~test_mask if train_mask is None else train_mask
    assert not np.any(train_mask & test_mask)
    assert set(d["group"][train_mask]).isdisjoint(set(d["group"][test_mask]))
    tr_all = np.flatnonzero(train_mask)
    # training subsample: train_rows_per_run per run, stratified implicitly (rows already balanced by period)
    keep = []
    for r in np.unique(d["run"][tr_all]):
        idx = tr_all[d["run"][tr_all] == r]
        keep.append(rng.choice(idx, min(train_rows_per_run, len(idx)), replace=False))
    tr = np.sort(np.concatenate(keep))
    dtr, dte = sub(d, tr), sub(d, test_mask)
    preds, log = {}, {}
    # constant and age-only (refit on fold)
    preds["constant"] = np.full(test_mask.sum(), dtr["target"].mean())
    ridge = Ridge(alpha=10).fit(age_basis(dtr["age_s"]), dtr["target"])
    age_tr = np.clip(ridge.predict(age_basis(dtr["age_s"])), 0, 100)
    preds["age_only"] = np.clip(ridge.predict(age_basis(dte["age_s"])), 0, 100)
    # temporal statistical estimators
    for kind in ("A", "B"):
        v, sc = select_te(dtr, kind, age_tr)
        fn = te_b if kind == "B" else te_a
        preds["te_" + kind] = np.clip(fn(dte, v, preds["age_only"]), 0, 100)
        log["te_" + kind] = dict(selected=v, inner_scores=sc)
    # quantised transmission of the local D curve (uint8, 0.5 pp steps): same selected variant
    vq = log["te_B"]["selected"]
    dq = dict(dte)
    for l in LAGS:
        c = "b%d_D%g" % (vq["window"], l)
        dq[c] = np.round(np.clip(dte[c], 0, 127.5) * 2) / 2
    preds["te_B_uint8"] = np.clip(te_b(dq, vq, preds["age_only"]), 0, 100)
    # gradient boosting risk models
    zero = lambda dd: np.zeros(len(dd["target"]))  # noqa: E731
    for name, cols in SETS.items():
        m, best, sc = fit_select_gb(dtr, cols, "target", zero, inner_key)
        preds["gb_" + name] = np.clip(m.predict(np.column_stack([dte[c] for c in cols])), 0, 100)
        log["gb_" + name] = dict(selected=best, inner_scores=sc)
    # direct CPU prediction (Frente F): target cpu_dec, models predict residual from last_cpu
    last = lambda dd: dd["last_cpu"]  # noqa: E731
    cpu = {"persist": dte["last_cpu"], "msg_mean": dte["a_mean"],
           "msg_trend": np.clip(dte["last_cpu"] + np.nan_to_num(dte["a_slope"]) * dte["age_s"], 0, 100),
           "local_mean": dte["b60_mean"],
           "local_trend": np.clip(dte["last_cpu"] + np.nan_to_num(dte["b60_slope"]) * dte["age_s"], 0, 100)}
    for name in ("v1A_rel", "v1A_abs", "v1B_rel", "v1B_abs"):
        m, best, sc = fit_select_gb(dtr, SETS[name], "cpu_dec", last, inner_key)
        cpu["gb_" + name] = np.clip(m.predict(np.column_stack([dte[c] for c in SETS[name]])) + dte["last_cpu"], 0, 100)
        log["cpu_gb_" + name] = dict(selected=best, inner_scores=sc)
    return preds, cpu, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", type=Path, default=Path("results/e06a/dev.npz"))
    ap.add_argument("--out", type=Path, default=Path("results/e06a/eval"))
    ap.add_argument("--schemes", nargs="*", default=list(SCHEMES))
    ap.add_argument("--train-rows-per-run", type=int, default=800)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    with np.load(a.dev) as z:
        d = dict(z)
    for scheme in a.schemes:
        oof_path = a.out / ("%s.npz" % scheme)
        if oof_path.exists():  # checkpoint: never recompute a finished scheme
            print(scheme, "exists, skipped", flush=True)
            continue
        oof, oof_cpu, logs = {}, {}, {}
        fold_of = np.full(len(d["target"]), "", dtype=object)
        inner_key = "seed_str" if scheme in SCHEDULE_DISJOINT else "group"
        d["seed_str"] = d["seed"].astype(str)
        for k, (label, mask, train_mask) in enumerate(outer_folds(d, scheme)):
            t0 = time.time()
            preds, cpu, log = run_fold(d, mask, a.train_rows_per_run, 1000 + k, train_mask, inner_key)
            log["_n_train_groups"] = sorted(set(d["group"][train_mask]))
            for name, p in preds.items():
                oof.setdefault(name, np.full(len(d["target"]), np.nan))[mask] = p
            for name, p in cpu.items():
                oof_cpu.setdefault(name, np.full(len(d["target"]), np.nan))[mask] = p
            fold_of[mask] = label
            logs[label] = log
            print(scheme, label, "%.0fs" % (time.time() - t0), flush=True)
        np.savez_compressed(oof_path, fold=fold_of.astype(str), **{"risk_" + k: v for k, v in oof.items()},
                            **{"cpu_" + k: v for k, v in oof_cpu.items()})
        (a.out / ("%s_selection.json" % scheme)).write_text(json.dumps(logs, indent=1, default=str))


if __name__ == "__main__":
    main()
