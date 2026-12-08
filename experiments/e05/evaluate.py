"""E0.5 evaluation of frozen models on independent physical campaigns (pre-specified
in experiments/e05/PROTOCOL.md).  Unit = physical run; block = device x seed."""
import argparse
import csv
import itertools
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy.stats import wilcoxon  # noqa: E402

MODELS = ("age_only", "fb_stat", "gb_a3", "rf_a3", "gb_a6", "stat_age", "constant")
LABEL = dict(age_only="Age-only", fb_stat="FreshBind-Stat", gb_a3="GB A3", rf_a3="RF A3", gb_a6="GB A6",
             stat_age="AoI lookup", constant="Constante")
COLOR = dict(age_only="#52514e", fb_stat="#1baf7a", gb_a3="#2a78d6", rf_a3="#eb6834", gb_a6="#6250d6",
             stat_age="#eda100", constant="#a3a29c")
CONTRASTS = (("gb_a3", "age_only"), ("fb_stat", "age_only"), ("gb_a3", "fb_stat"), ("rf_a3", "gb_a3"),
             ("gb_a6", "gb_a3"), ("gb_a3", "stat_age"), ("fb_stat", "stat_age"))
BINS = (0, 2, 5, 10, 20, 40, 60, 100.01)
DEVICES = ("ros", "jetson", "luffyub")
PROFILES = ("stable", "periodic", "burst", "random")
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e6e6e3"
plt.rcParams.update({"axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": .6, "axes.axisbelow": True})


def write_csv(path, rows):
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def holm(pvalues):
    order = np.argsort(pvalues)
    adj = np.empty(len(pvalues))
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (len(pvalues) - rank) * pvalues[i])
        adj[i] = min(1.0, running)
    return adj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rows", type=Path, help="results/e05/dataset (e05_rows.npz, runs.csv)")
    ap.add_argument("output", type=Path)
    ap.add_argument("--e04-metrics", type=Path, default=Path("analysis/e04/metrics.csv"))
    ap.add_argument("--e02-dataset", type=Path, default=Path("results/e03/dataset/A-10.npz"))
    ap.add_argument("--include-invalid", action="store_true", help="sensitivity analysis")
    a = ap.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    with np.load(a.rows / "e05_rows.npz") as z:
        d = dict(z)
    runs = list(csv.DictReader(open(a.rows / "runs.csv")))
    # primary: valid runs (a valid protocol re-run replaces its invalid original);
    # sensitivity: every original run as collected, re-runs excluded.
    rerun = d["rerun"].astype(bool) if "rerun" in d else np.zeros(len(d["target"]), bool)
    keep = ~rerun if a.include_invalid else d["valid"].astype(bool)
    d = {k: v[keep] for k, v in d.items()}
    y = d["target"]
    P = {m: d["pred_" + m] for m in MODELS}
    run_idx = d["run_index"]
    uniq = np.unique(run_idx)

    # ---- per-run metrics ----
    per_run = []
    for r in uniq:
        m = run_idx == r
        info = dict(run_index=int(r), device=str(d["device"][m][0]), profile=str(d["profile"][m][0]),
                    mean_nominal=float(d["mean_nominal"][m][0]), seed=int(d["seed"][m][0]), n=int(m.sum()),
                    target_mean=float(y[m].mean()))
        for k in MODELS:
            res = P[k][m] - y[m]
            info["mae_" + k] = float(np.abs(res).mean())
            info["rmse_" + k] = float(np.sqrt((res ** 2).mean()))
            info["bias_" + k] = float(res.mean())
            var = y[m].var()
            info["r2_" + k] = float(1 - (res ** 2).mean() / var) if var > 0 else float("nan")
        per_run.append(info)
    write_csv(a.output / "per_run.csv", per_run)

    def agg(rows, key):
        return float(np.mean([r[key] for r in rows])) if rows else float("nan")

    # ---- blocks (device x seed) ----
    blocks = []
    for dev, seed in sorted({(r["device"], r["seed"]) for r in per_run}):
        rows = [r for r in per_run if r["device"] == dev and r["seed"] == seed]
        blocks.append(dict(device=dev, seed=seed, runs=len(rows),
                           **{"mae_" + k: agg(rows, "mae_" + k) for k in MODELS}))
    write_csv(a.output / "blocks.csv", blocks)

    # ---- overall + strata tables (macro over runs) ----
    summary = []
    strata_keys = [("all", lambda r: "all"), ("device", lambda r: r["device"]),
                   ("mean_nominal", lambda r: "%d%%" % round(100 * r["mean_nominal"])),
                   ("profile", lambda r: r["profile"]),
                   ("device_x_mean", lambda r: "%s-%d" % (r["device"], round(100 * r["mean_nominal"]))),
                   ("profile_x_mean", lambda r: "%s-%d" % (r["profile"], round(100 * r["mean_nominal"])))]
    for name, fn in strata_keys:
        for level in sorted({fn(r) for r in per_run}):
            rows = [r for r in per_run if fn(r) == level]
            row = dict(stratum=name, level=level, runs=len(rows), target_mean=agg(rows, "target_mean"))
            for k in MODELS:
                row["mae_" + k] = agg(rows, "mae_" + k)
                row["rmse_" + k] = agg(rows, "rmse_" + k)
                row["r2_" + k] = agg(rows, "r2_" + k)
                row["bias_" + k] = agg(rows, "bias_" + k)
            summary.append(row)
    write_csv(a.output / "summary_strata.csv", summary)

    # ---- by transmission interval (pooled within run, then macro) ----
    by_period = []
    for q in (1, 5, 15, 30):
        row = dict(period_s=q)
        for k in MODELS:
            vals = [np.abs(P[k][(run_idx == r) & (d["period_s"] == q)] - y[(run_idx == r) & (d["period_s"] == q)]).mean()
                    for r in uniq]
            row["mae_" + k] = float(np.mean(vals))
        by_period.append(row)
    write_csv(a.output / "by_period.csv", by_period)

    # ---- paired contrasts ----
    contrasts = []
    for m1, m0 in CONTRASTS:
        db = np.array([b["mae_" + m1] - b["mae_" + m0] for b in blocks])
        dr = np.array([r["mae_" + m1] - r["mae_" + m0] for r in per_run])
        p_b = wilcoxon(db).pvalue if np.any(db != 0) else 1.0
        p_r = wilcoxon(dr).pvalue if np.any(dr != 0) else 1.0
        contrasts.append(dict(contrast="%s - %s" % (m1, m0), blocks=len(db), mean_d_block=float(db.mean()),
                              min_d_block=float(db.min()), max_d_block=float(db.max()),
                              blocks_improved=int((db < 0).sum()), wilcoxon_p_blocks=float(p_b),
                              runs=len(dr), mean_d_run=float(dr.mean()), runs_improved=int((dr < 0).sum()),
                              wilcoxon_p_runs_descriptive=float(p_r),
                              **{"mean_d_%s" % dev: float(np.mean([r["mae_" + m1] - r["mae_" + m0] for r in per_run
                                                                   if r["device"] == dev])) for dev in DEVICES
                                 if any(r["device"] == dev for r in per_run)}))
    for c, p in zip(contrasts, holm(np.array([c["wilcoxon_p_blocks"] for c in contrasts]))):
        c["holm_p_blocks"] = float(p)
    write_csv(a.output / "contrasts.csv", contrasts)
    criterion = {}
    for m in ("gb_a3", "fb_stat"):
        for ref in ("age_only", "stat_age"):
            c = next(c for c in contrasts if c["contrast"] == "%s - %s" % (m, ref))
            criterion["%s_vs_%s" % (m, ref)] = dict(mean_d_block=c["mean_d_block"], blocks_improved=c["blocks_improved"],
                                                     blocks=c["blocks"],
                                                     useful=bool(c["mean_d_block"] <= -2 and
                                                                 c["blocks_improved"] >= int(np.ceil(0.8 * c["blocks"]))))

    # ---- 50% dependence: error by last_cpu band; stable profile by level ----
    bands = [(0, 10), (10, 30), (30, 45), (45, 55), (55, 70), (70, 90), (90, 100.01)]
    by_last = []
    for lo, hi in bands:
        m = (d["last_cpu"] >= lo) & (d["last_cpu"] < hi)
        row = dict(last_cpu_low=lo, last_cpu_high=hi, n=int(m.sum()), target_mean=float(y[m].mean()) if m.any() else np.nan)
        for k in MODELS:
            row["pred_mean_" + k] = float(P[k][m].mean()) if m.any() else np.nan
            row["mae_" + k] = float(np.abs(P[k][m] - y[m]).mean()) if m.any() else np.nan
        by_last.append(row)
    write_csv(a.output / "by_last_cpu.csv", by_last)

    # ---- calibration ----
    calib = []
    for k in MODELS:
        for scope, mask in [("all", np.ones(len(y), bool))] + [(dev, d["device"] == dev) for dev in DEVICES] + \
                [("mean%d" % round(100 * mn), np.isclose(d["mean_nominal"], mn)) for mn in (0.2, 0.5, 0.75)]:
            for lo, hi in zip(BINS[:-1], BINS[1:]):
                m = mask & (P[k] >= lo) & (P[k] < hi)
                if m.any():
                    calib.append(dict(model=k, scope=scope, low_pp=lo, high_pp=hi, n=int(m.sum()),
                                      mean_prediction_pp=float(P[k][m].mean()), mean_target_pp=float(y[m].mean())))
    write_csv(a.output / "calibration.csv", calib)
    ece = {k: float(sum(c["n"] * abs(c["mean_prediction_pp"] - c["mean_target_pp"]) for c in calib
                        if c["model"] == k and c["scope"] == "all") / len(y)) for k in MODELS}

    # ---- distribution shift vs E0.2 / E0.4 ----
    shift = {}
    if a.e04_metrics.exists():
        e04 = {r["column"]: float(r["macro_mae_pp"]) for r in csv.DictReader(open(a.e04_metrics))}
        mapping = dict(gb_a3="boosting:A3-10", rf_a3="forest:A3-10", gb_a6="boosting:A6-10", fb_stat="stat:stat_age_last_vol",
                       stat_age="stat:stat_age", age_only="e03:age", constant="e03:constant")
        all_row = next(r for r in summary if r["stratum"] == "all")
        shift["mae_e04_loso_vs_e05"] = {k: dict(e04=e04.get(v), e05=all_row["mae_" + k],
                                                ratio=all_row["mae_" + k] / e04[v] if e04.get(v) else None)
                                        for k, v in mapping.items()}
    if a.e02_dataset.exists():
        with np.load(a.e02_dataset) as e:
            hist_bins = np.arange(0, 101, 5)
            shift["last_cpu_hist_e02"] = np.histogram(e["last_cpu"], hist_bins)[0].tolist()
            shift["target_mean_e02"] = float(e["target"].mean())
            e02_last, e02_target = e["last_cpu"], e["target"]
        shift["last_cpu_hist_e05"] = np.histogram(d["last_cpu"], hist_bins)[0].tolist()
        shift["target_mean_e05"] = float(y.mean())
        shift["share_last_cpu_45_55"] = dict(e02=float(np.mean((e02_last >= 45) & (e02_last < 55))),
                                             e05=float(np.mean((d["last_cpu"] >= 45) & (d["last_cpu"] < 55))))

    # ---- figures ----
    # 1. predicted vs observed (E0.5 predictions only)
    rng = np.random.default_rng(2027)
    sample = rng.choice(len(y), size=min(4000, len(y)), replace=False)
    fig, axes = plt.subplots(1, 5, figsize=(17, 3.9), sharex=True, sharey=True, layout="constrained")
    for ax, k in zip(axes, ("age_only", "fb_stat", "gb_a3", "rf_a3", "gb_a6")):
        ax.scatter(y[sample], P[k][sample], s=3, alpha=.18, color=COLOR[k], rasterized=True)
        pts = [(c["mean_target_pp"], c["mean_prediction_pp"]) for c in calib if c["model"] == k and c["scope"] == "all"]
        ax.plot([0, 100], [0, 100], color=MUTED, linewidth=.8, linestyle="--")
        ax.set(title="%s (MAE %.2f)" % (LABEL[k], next(r for r in summary if r["stratum"] == "all")["mae_" + k]),
               xlim=(0, 100), ylim=(0, 100), xlabel="erro observado (pp)")
    axes[0].set_ylabel("erro previsto (pp)")
    fig.suptitle("E0.5 · previsto vs observado — somente campanhas independentes (amostra de %d decisões)" % len(sample))
    fig.savefig(a.output / "predicted_vs_observed.png", dpi=120)
    plt.close(fig)

    # 2. calibration curves overall + by nominal mean
    fig, axes = plt.subplots(1, 4, figsize=(16, 4), sharex=True, sharey=True, layout="constrained")
    for ax, scope in zip(axes, ("all", "mean20", "mean50", "mean75")):
        for k in ("age_only", "fb_stat", "gb_a3", "rf_a3", "gb_a6"):
            pts = [(c["mean_prediction_pp"], c["mean_target_pp"]) for c in calib if c["model"] == k and c["scope"] == scope]
            if pts:
                ax.plot(*np.array(pts).T, "-o", markersize=3.5, linewidth=1.8, color=COLOR[k], label=LABEL[k])
        ax.plot([0, 70], [0, 70], color=GRID, linewidth=1)
        ax.set(title={"all": "todas", "mean20": "média nominal 20%", "mean50": "50%", "mean75": "75%"}[scope],
               xlabel="média prevista na faixa (pp)")
    axes[0].set_ylabel("média observada na faixa (pp)")
    axes[0].legend(frameon=False, fontsize=8)
    fig.savefig(a.output / "calibration.png", dpi=120)
    plt.close(fig)

    # 3. MAE by device x nominal mean, per model
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2), sharey=True, layout="constrained")
    for ax, dev in zip(axes, DEVICES):
        x = np.arange(3)
        for i, k in enumerate(("age_only", "fb_stat", "gb_a3", "rf_a3", "gb_a6")):
            vals = [next((r["mae_" + k] for r in summary if r["stratum"] == "device_x_mean" and
                          r["level"] == "%s-%d" % (dev, mn)), np.nan) for mn in (20, 50, 75)]
            ax.bar(x + (i - 2) * .16, vals, width=.15, color=COLOR[k], label=LABEL[k])
        ax.set(xticks=x, xticklabels=["20%", "50%", "75%"], title=dev, xlabel="média nominal")
    axes[0].set_ylabel("MAE (pp), média das execuções")
    axes[0].legend(frameon=False, fontsize=8)
    fig.savefig(a.output / "mae_device_level.png", dpi=120)
    plt.close(fig)

    # 4. paired differences per run (vs Age-only), grouped by profile
    fig, axes = plt.subplots(1, 4, figsize=(16, 4), sharey=True, layout="constrained")
    for ax, prof in zip(axes, PROFILES):
        for i, k in enumerate(("fb_stat", "gb_a3", "rf_a3", "gb_a6")):
            for j, mn in enumerate((0.2, 0.5, 0.75)):
                vals = [r["mae_" + k] - r["mae_age_only"] for r in per_run
                        if r["profile"] == prof and np.isclose(r["mean_nominal"], mn)]
                ax.scatter(np.full(len(vals), i + (j - 1) * .22), vals, s=14, color=COLOR[k],
                           marker=("o", "s", "^")[j], alpha=.85)
        ax.axhline(0, color=MUTED, linewidth=1)
        ax.set(xticks=range(4), xticklabels=[LABEL[k] for k in ("fb_stat", "gb_a3", "rf_a3", "gb_a6")], title=prof)
        ax.tick_params(axis="x", labelrotation=25)
    axes[0].set_ylabel("ΔMAE vs Age-only por execução (pp)\n< 0: melhor; ○ 20%  □ 50%  △ 75%")
    fig.savefig(a.output / "paired_vs_age_only.png", dpi=120)
    plt.close(fig)

    # 5. 50% dependence: mean prediction vs mean target by last_cpu band
    fig, ax = plt.subplots(figsize=(9, 4.2), layout="constrained")
    centers = [(r["last_cpu_low"] + min(r["last_cpu_high"], 100)) / 2 for r in by_last]
    ax.plot(centers, [r["target_mean"] for r in by_last], "-", color=INK, linewidth=2.5, label="observado (E0.5)")
    for k in ("age_only", "fb_stat", "gb_a3", "rf_a3", "gb_a6"):
        ax.plot(centers, [r["pred_mean_" + k] for r in by_last], "-o", markersize=4, color=COLOR[k], label=LABEL[k])
    ax.axvspan(45, 55, color=GRID, alpha=.7)
    ax.set(xlabel="última CPU entregue (%)", ylabel="erro médio (pp)",
           title="Risco previsto vs observado por faixa da última CPU (faixa 45–55% sombreada)")
    ax.legend(frameon=False, fontsize=8, ncols=2)
    fig.savefig(a.output / "last_cpu_dependence.png", dpi=120)
    plt.close(fig)

    out = dict(rows=int(len(y)), runs=len(uniq), include_invalid=a.include_invalid,
               criterion=criterion, ece_pp=ece, shift=shift,
               overall={k: next(r for r in summary if r["stratum"] == "all")["mae_" + k] for k in MODELS})
    (a.output / "summary.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(dict(criterion=criterion, overall=out["overall"], ece=ece), indent=1))


if __name__ == "__main__":
    main()
