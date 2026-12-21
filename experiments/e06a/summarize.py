"""Summaries, tables and figures for E0.6a (exploratory)."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

RISK = ["constant", "age_only", "te_A", "te_B", "te_B_uint8", "gb_abs_only_A3", "gb_v1A_rel", "gb_v1A_abs",
        "gb_v1B_rel", "gb_v1B_abs"]
V0 = ["v0_age_only", "v0_fb_stat", "v0_gb_a3", "v0_rf_a3", "v0_gb_a6"]
CPU = ["persist", "msg_mean", "msg_trend", "local_mean", "local_trend", "gb_v1A_rel", "gb_v1A_abs", "gb_v1B_rel",
       "gb_v1B_abs"]
LABEL = {"constant": "Constante", "age_only": "Age-only", "te_A": "TE-A (D msgs)", "te_B": "TE-B (D local)",
         "te_B_uint8": "TE-B uint8", "gb_abs_only_A3": "GB idade+CPU", "gb_v1A_rel": "GB v1-A rel",
         "gb_v1A_abs": "GB v1-A abs", "gb_v1B_rel": "GB v1-B rel", "gb_v1B_abs": "GB v1-B abs",
         "v0_age_only": "v0 Age-only", "v0_fb_stat": "v0 Stat", "v0_gb_a3": "v0 GB A3", "v0_rf_a3": "v0 RF A3",
         "v0_gb_a6": "v0 GB A6"}
COLOR = {"constant": "#a3a29c", "age_only": "#52514e", "te_A": "#eda100", "te_B": "#1baf7a",
         "gb_abs_only_A3": "#e34948", "gb_v1A_rel": "#6250d6", "gb_v1A_abs": "#e87ba4", "gb_v1B_rel": "#2a78d6",
         "gb_v1B_abs": "#eb6834", "v0_gb_a3": "#e34948", "v0_age_only": "#52514e"}
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e6e6e3"
plt.rcParams.update({"axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": .6, "axes.axisbelow": True})
BINS = (0, 2, 5, 10, 20, 40, 60, 100.01)


def write_csv(path, rows):
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def run_mae(pred, y, run):
    runs, inv = np.unique(run, return_inverse=True)
    return dict(zip(runs, np.bincount(inv, weights=np.abs(pred - y)) / np.bincount(inv)))


def macro_by(pred, y, run, lab):
    """macro over runs within each label value, then mean over label values"""
    m = run_mae(pred, y, run)
    lab_of = dict(zip(run, lab))
    per = {}
    for r, e in m.items():
        per.setdefault(lab_of[r], []).append(e)
    return {k: float(np.mean(v)) for k, v in per.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", type=Path, default=Path("results/e06a/dev.npz"))
    ap.add_argument("--eval", type=Path, default=Path("results/e06a/eval"))
    ap.add_argument("--out", type=Path, default=Path("analysis/e06a"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    with np.load(a.dev) as z:
        d = dict(z)
    y, ycpu, run, grp = d["target"], d["cpu_dec"], d["run"], d["group"]
    summary = {}

    # ---- per-scheme fold tables (risk + cpu) ----
    schemes = {}
    for scheme in ("logo", "lodo", "lolo", "lopo", "loso", "lodso"):
        p = a.eval / ("%s.npz" % scheme)
        if not p.exists():
            continue
        with np.load(p) as z:
            schemes[scheme] = dict(z)
    rows, cpu_rows = [], []
    for scheme, oof in schemes.items():
        folds = oof["fold"]
        for f in sorted(set(folds) - {""}):   # rows never held out in this scheme carry ""
            m = folds == f
            r = dict(scheme=scheme, held_out=f, runs=len(set(run[m])), target_mean=float(y[m].mean()))
            for k in RISK:
                r[k] = float(np.mean(list(macro_by(oof["risk_" + k][m], y[m], run[m], grp[m]).values())))
            e05 = m & (d["dataset"] == "e05")
            for k in V0:
                r[k] = float(np.mean(list(macro_by(d[k][e05], y[e05], run[e05], grp[e05]).values()))) if e05.any() else np.nan
            rows.append(r)
            c = dict(scheme=scheme, held_out=f, cpu_mean=float(ycpu[m].mean()))
            for k in CPU:
                c[k] = float(np.mean(list(macro_by(oof["cpu_" + k][m], ycpu[m], run[m], grp[m]).values())))
            cpu_rows.append(c)
        fr = [r for r in rows if r["scheme"] == scheme]
        summary[scheme] = {k: float(np.mean([r[k] for r in fr])) for k in RISK}
        summary[scheme + "_cpu"] = {k: float(np.mean([c[k] for c in cpu_rows if c["scheme"] == scheme])) for k in CPU}
    write_csv(a.out / "folds_risk.csv", rows)
    write_csv(a.out / "folds_cpu.csv", cpu_rows)

    # ---- paired per-group differences, strata, calibration on PRIMARY = loso (schedule-disjoint) ----
    primary = "loso" if "loso" in schemes else "logo"
    summary["primary_scheme"] = primary
    oof = schemes[primary]
    P = {k: oof["risk_" + k] for k in RISK}
    for k in V0:
        P[k] = d[k]
    per_group = {k: macro_by(P[k], y, run, grp) for k in RISK}
    groups = sorted(per_group["age_only"])
    paired = []
    for k in RISK[2:]:
        diffs = np.array([per_group[k][g] - per_group["age_only"][g] for g in groups])
        e05g = [g for g in groups if not g.startswith("e02")]
        d05 = np.array([per_group[k][g] - per_group["age_only"][g] for g in e05g])
        paired.append(dict(model=k, vs="age_only (refit per fold)", groups=len(groups), mean_d=float(diffs.mean()),
                           min_d=float(diffs.min()), max_d=float(diffs.max()), groups_better=int((diffs < 0).sum()),
                           mean_d_e05_groups=float(d05.mean()), e05_groups_better=int((d05 < 0).sum()),
                           **{"d_" + g: float(v) for g, v in zip(groups, diffs)}))
    for k, ref in (("gb_v1A_abs", "gb_v1A_rel"), ("gb_v1B_abs", "gb_v1B_rel"), ("gb_v1B_rel", "gb_v1A_rel"),
                   ("gb_v1B_rel", "te_B"), ("te_B", "te_A"), ("gb_v1A_rel", "te_A"), ("te_B_uint8", "te_B")):
        diffs = np.array([per_group[k][g] - per_group[ref][g] for g in groups])
        paired.append(dict(model=k, vs=ref, groups=len(groups), mean_d=float(diffs.mean()), min_d=float(diffs.min()),
                           max_d=float(diffs.max()), groups_better=int((diffs < 0).sum())))
    write_csv(a.out / ("%s_paired.csv" % primary), paired)
    e05 = d["dataset"] == "e05"
    v0cmp = []
    for k in V0 + ["age_only", "te_A", "te_B", "gb_v1A_rel", "gb_v1B_rel", "gb_v1B_abs"]:
        v0cmp.append(dict(model=k, mae_e05_groups=float(np.mean(list(macro_by(P[k][e05], y[e05], run[e05], grp[e05]).values())))))
    write_csv(a.out / "logo_vs_v0_on_e05.csv", v0cmp)

    strata = []
    agelab = np.select([d["age_s"] < 1, d["age_s"] < 5, d["age_s"] < 15], ["0-1s", "1-5s", "5-15s"], "15-31s")
    lev = np.array(["%d" % round(100 * x) for x in d["level"]])
    for name, lab in (("dataset", d["dataset"]), ("level", lev), ("device", d["device"]), ("profile", d["profile"]),
                      ("period", d["period_s"].astype(int).astype(str)), ("age", agelab),
                      ("level_x_profile", np.char.add(np.char.add(lev, "-"), d["profile"]))):
        for v in sorted(set(lab)):
            m = lab == v
            r = dict(stratum=name, level=v, n=int(m.sum()), target_mean=float(y[m].mean()))
            for k in RISK + V0:
                if k.startswith("v0") and not (m & e05).any():
                    continue
                mm = m & e05 if k.startswith("v0") else m
                r["mae_" + k] = float(np.abs(P[k][mm] - y[mm]).mean())
                r["bias_" + k] = float((P[k][mm] - y[mm]).mean())
            strata.append(r)
    write_csv(a.out / ("%s_strata.csv" % primary), strata)

    calib = []
    for k in RISK + V0:
        mask = e05 if k.startswith("v0") else np.ones(len(y), bool)
        for lo, hi in zip(BINS[:-1], BINS[1:]):
            m = mask & (P[k] >= lo) & (P[k] < hi)
            if m.any():
                calib.append(dict(model=k, low=lo, high=hi, n=int(m.sum()), mean_pred=float(P[k][m].mean()),
                                  mean_obs=float(y[m].mean())))
    write_csv(a.out / ("%s_calibration.csv" % primary), calib)
    summary[primary + "_ece"] = {k: float(sum(c["n"] * abs(c["mean_pred"] - c["mean_obs"]) for c in calib if c["model"] == k)
                                    / sum(c["n"] for c in calib if c["model"] == k)) for k in RISK}
    # level dependence (dependence of predictions on absolute CPU)
    bands = [(0, 15), (15, 30), (30, 45), (45, 55), (55, 70), (70, 85), (85, 100.01)]
    lvl = []
    for lo, hi in bands:
        m = (d["last_cpu"] >= lo) & (d["last_cpu"] < hi)
        r = dict(last_low=lo, last_high=hi, n=int(m.sum()), obs=float(y[m].mean()))
        for k in ("age_only", "te_B", "gb_abs_only_A3", "gb_v1A_rel", "gb_v1A_abs", "gb_v1B_rel", "gb_v1B_abs"):
            r["pred_" + k] = float(P[k][m].mean())
        lvl.append(r)
    write_csv(a.out / ("%s_level_dependence.csv" % primary), lvl)

    # ---- figures ----
    rng = np.random.default_rng(2027)
    s = rng.choice(np.flatnonzero(e05), 4000, replace=False)
    show = ["v0_gb_a3", "age_only", "te_B", "gb_v1A_rel", "gb_v1B_rel", "gb_v1B_abs"]
    fig, axes = plt.subplots(1, len(show), figsize=(19, 3.8), sharex=True, sharey=True, layout="constrained")
    for ax, k in zip(axes, show):
        ax.scatter(y[s], P[k][s], s=3, alpha=.18, color=COLOR.get(k, "#2a78d6"), rasterized=True)
        pts = [(c["mean_obs"], c["mean_pred"]) for c in calib if c["model"] == k]
        ax.plot(*np.array(pts).T, "-o", color=INK, markersize=3, linewidth=1.2)
        ax.plot([0, 100], [0, 100], "--", color=MUTED, linewidth=.8)
        mae = np.mean(list(macro_by(P[k][e05], y[e05], run[e05], grp[e05]).values()))
        ax.set(title="%s (MAE %.2f)" % (LABEL[k], mae), xlim=(0, 100), ylim=(0, 100), xlabel="erro observado (pp)")
    axes[0].set_ylabel("erro previsto (pp)")
    fig.suptitle("E0.6a · previsto vs observado (OOF %s; v0 congelado), somente grupos E0.5; linha preta = médias por faixa" % primary.upper())
    fig.savefig(a.out / ("predicted_vs_observed_%s.png" % primary), dpi=120)
    plt.close(fig)

    fig, axes = plt.subplots(1, 6, figsize=(24, 4.2), sharey=True, layout="constrained")
    show2 = ["constant", "age_only", "te_A", "te_B", "gb_abs_only_A3", "gb_v1A_rel", "gb_v1A_abs", "gb_v1B_rel", "gb_v1B_abs"]
    for ax, scheme in zip(axes, ("logo", "lodo", "lolo", "lopo", "loso", "lodso")):
        fr = [r for r in rows if r["scheme"] == scheme]
        x = np.arange(len(show2))
        ax.bar(x, [summary[scheme][k] for k in show2], color=[COLOR.get(k, "#888") for k in show2], width=.7)
        for r in fr:
            ax.scatter(x, [r[k] for k in show2], s=8, color=INK, zorder=3)
        ax.set(xticks=x, xticklabels=[LABEL[k] for k in show2], title=scheme.upper() + " (pontos: folds)")
        ax.tick_params(axis="x", labelrotation=60)
    axes[0].set_ylabel("MAE do risco (pp), macro")
    fig.savefig(a.out / "mae_by_scheme.png", dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4.2), layout="constrained")
    xs = [(r["last_low"] + min(r["last_high"], 100)) / 2 for r in lvl]
    ax.plot(xs, [r["obs"] for r in lvl], "-", color=INK, linewidth=2.5, label="observado")
    for k in ("age_only", "te_B", "gb_abs_only_A3", "gb_v1A_rel", "gb_v1B_rel", "gb_v1B_abs"):
        ax.plot(xs, [r["pred_" + k] for r in lvl], "-o", markersize=4, color=COLOR[k], label=LABEL[k])
    ax.set(xlabel="última CPU entregue (%)", ylabel="erro médio (pp)", title="Dependência do nível absoluto (OOF %s, E0.2+E0.5)" % primary.upper())
    ax.legend(frameon=False, fontsize=8, ncols=2)
    fig.savefig(a.out / ("level_dependence_%s.png" % primary), dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 4), layout="constrained")
    x = np.arange(len(CPU))
    for i, scheme in enumerate(("logo", "lodo", "lolo", "lopo", "loso", "lodso")):
        ax.bar(x + (i - 2.5) * .14, [summary[scheme + "_cpu"][k] for k in CPU], width=.13,
               color=("#2a78d6", "#eb6834", "#1baf7a", "#6250d6", "#eda100", "#e87ba4")[i], label=scheme.upper())
    ax.set(xticks=x, xticklabels=CPU, ylabel="MAE da CPU prevista (pp)", title="Predição direta de CPU (baseline Frente F)")
    ax.tick_params(axis="x", labelrotation=30)
    ax.legend(frameon=False)
    fig.savefig(a.out / "cpu_prediction.png", dpi=120)
    plt.close(fig)
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
