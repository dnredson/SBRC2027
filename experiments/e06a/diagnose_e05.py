"""E0.6a Frente B — diagnostic analysis of the E0.5 distribution shift (exploratory).

Inputs (all already produced): E0.5 decision rows with frozen-model predictions,
E0.5 raw traces, the E0.2 replay (A-10) and the E0.4 out-of-fold GB/RF A3
predictions on E0.2.  Nothing is fitted.  The *realised local volatility*
(mean |delta| between consecutive 250 ms samples in the 60 s before the
observation) is computed from raw traces as a DIAGNOSTIC STRATIFIER ONLY; it is
causal (past samples) but it is not an input of any v0 model.

Evidence vs hypothesis: tables report conditional means; any statement about
*why* a model fails is a hypothesis unless the stratification controls for it.
"""
import argparse
import csv
import io
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

MODELS = ("age_only", "fb_stat", "gb_a3", "rf_a3", "gb_a6", "constant")
LABEL = dict(age_only="Age-only", fb_stat="FreshBind-Stat", gb_a3="GB A3", rf_a3="RF A3", gb_a6="GB A6",
             constant="Constante")
COLOR = dict(age_only="#52514e", fb_stat="#1baf7a", gb_a3="#2a78d6", rf_a3="#eb6834", gb_a6="#6250d6",
             constant="#a3a29c")
LEVEL_BANDS = [(0, 15), (15, 30), (30, 45), (45, 55), (55, 70), (70, 85), (85, 100.01)]
VOL_EDGES = (0, 1, 3, 8, 1e9)          # pp per 250 ms step
AGE_BANDS = [(0, 1), (1, 5), (5, 15), (15, 31)]
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e6e6e3"
plt.rcParams.update({"axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": .6, "axes.axisbelow": True})


def read_trace(path):
    """E0.5 raw CSV -> (meta, end, array[elapsed_s, cpu_pct, target_pct])."""
    meta = end = None
    rows = []
    with open(path) as f:
        for line in f:
            if line.startswith("#META"):
                meta = json.loads(line[6:])
            elif line.startswith("#END"):
                end = json.loads(line[5:])
            elif not line.startswith("elapsed_s"):
                rows.append(line)
    return meta, end, np.loadtxt(io.StringIO("".join(rows)), delimiter=",", usecols=(0, 2, 3))


def write_csv(path, rows):
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def local_volatility(u, obs_idx, window_samples=240):
    step = np.abs(np.diff(u, prepend=u[0]))
    c = np.concatenate([[0.0], np.cumsum(step)])
    lo = np.maximum(obs_idx - window_samples + 1, 1)
    hi = obs_idx + 1
    n = np.maximum(hi - lo, 1)
    return (c[hi] - c[lo]) / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--e05", type=Path, default=Path("results/e05/dataset"))
    ap.add_argument("--raw", type=Path, nargs="+", default=[Path("results/e05/campaign/raw"), Path("results/e05/rerun/raw")])
    ap.add_argument("--e02", type=Path, default=Path("results/e03/dataset/A-10.npz"))
    ap.add_argument("--e02-oof", type=Path, default=Path("results/e04/ablation/predictions.npz"))
    ap.add_argument("--out", type=Path, default=Path("analysis/e06a/diagnosis"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    with np.load(a.e05 / "e05_rows.npz") as z:
        d = dict(z)
    # realised local volatility per decision row (raw traces, same file order as build_dataset)
    files = sorted(a.raw[0].glob("*/*.csv")) + [p for extra in a.raw[1:] for p in sorted(extra.glob("*/*.csv"))]
    vol = np.full(len(d["target"]), np.nan)
    for i, path in enumerate(files):
        m = d["run_index"] == i
        if not m.any():
            continue
        _, _, data = read_trace(path)
        vol[m] = local_volatility(data[:, 1], d["observation_row"][m] - 2)
    keep = d["valid"].astype(bool)
    d = {k: v[keep] for k, v in d.items()}
    vol = vol[keep]
    y, last, age = d["target"], d["last_cpu"], d["age_s"]
    P = {k: d["pred_" + k] for k in MODELS}
    out = {}

    # 1. level dependence, unconditional and within volatility strata
    rows = []
    for vlo, vhi in zip(VOL_EDGES[:-1], VOL_EDGES[1:]):
        for lo, hi in LEVEL_BANDS:
            m = (last >= lo) & (last < hi) & (vol >= vlo) & (vol < vhi)
            if m.sum() < 500:
                continue
            r = dict(vol_low=vlo, vol_high=vhi if vhi < 1e9 else "inf", last_low=lo, last_high=hi, n=int(m.sum()),
                     runs=int(len(np.unique(d["run_index"][m]))), target_mean=float(y[m].mean()))
            for k in MODELS:
                r["pred_mean_" + k] = float(P[k][m].mean())
                r["bias_" + k] = float((P[k][m] - y[m]).mean())
                r["mae_" + k] = float(np.abs(P[k][m] - y[m]).mean())
            rows.append(r)
    write_csv(a.out / "level_x_volatility.csv", rows)

    # 2. calibration (bias and MAE) by nominal level, device, profile, age band
    cal = []
    groups = [("level", d["mean_nominal"].astype(str)), ("device", d["device"]), ("profile", d["profile"])]
    agegrp = np.full(len(y), "", dtype=object)
    for lo, hi in AGE_BANDS:
        agegrp[(age >= lo) & (age < hi)] = "%g-%gs" % (lo, hi)
    groups.append(("age", agegrp.astype(str)))
    for name, lab in groups:
        for level in sorted(set(lab)):
            m = lab == level
            r = dict(stratum=name, level=level, n=int(m.sum()), target_mean=float(y[m].mean()))
            for k in MODELS:
                r["pred_mean_" + k] = float(P[k][m].mean())
                r["bias_" + k] = float((P[k][m] - y[m]).mean())
                r["mae_" + k] = float(np.abs(P[k][m] - y[m]).mean())
            cal.append(r)
    write_csv(a.out / "calibration_strata.csv", cal)

    # 3. feature distribution shift E0.2 -> E0.5 (decision-weighted)
    with np.load(a.e02) as e:
        e02 = {k: e[k] for k in ("last_cpu", "age_s", "target", "std_cpu", "msg_absdelta_mean", "period_s")
               if k in e.files}
    msg02 = np.load("results/e04/dataset/A-msg.npz")
    e02["msg_absdelta_mean"] = msg02["msg_absdelta_mean"]
    shift = []
    for f in ("last_cpu", "age_s", "target", "std_cpu", "msg_absdelta_mean"):
        x2, x5 = e02[f], d[f]
        x2, x5 = x2[np.isfinite(x2)], x5[np.isfinite(x5)]
        qs = np.linspace(0, 1, 201)
        w1 = float(np.mean(np.abs(np.quantile(x2, qs) - np.quantile(x5, qs))))  # ~ Wasserstein-1
        allv = np.sort(np.concatenate([x2, x5]))
        grid = allv[:: max(1, len(allv) // 4000)]
        ks = float(np.max(np.abs(np.searchsorted(np.sort(x2), grid, "right") / len(x2) -
                                 np.searchsorted(np.sort(x5), grid, "right") / len(x5))))
        shift.append(dict(feature=f, mean_e02=float(x2.mean()), mean_e05=float(x5.mean()),
                          p10_e02=float(np.quantile(x2, .1)), p90_e02=float(np.quantile(x2, .9)),
                          p10_e05=float(np.quantile(x5, .1)), p90_e05=float(np.quantile(x5, .9)),
                          ks=ks, wasserstein1=w1))
    write_csv(a.out / "feature_shift.csv", shift)
    # coverage of E0.5 (last_cpu, msg vol) cells by E0.2 training data
    lb = np.digitize(last, [b[1] for b in LEVEL_BANDS[:-1]])
    vb5 = np.digitize(np.nan_to_num(d["msg_absdelta_mean"], nan=-1), [0, 2, 6, 15])
    lb2 = np.digitize(e02["last_cpu"], [b[1] for b in LEVEL_BANDS[:-1]])
    vb2 = np.digitize(np.nan_to_num(e02["msg_absdelta_mean"], nan=-1), [0, 2, 6, 15])
    cnt2 = {}
    for i, j in zip(lb2, vb2):
        cnt2[(i, j)] = cnt2.get((i, j), 0) + 1
    support = np.array([cnt2.get((i, j), 0) for i, j in zip(lb, vb5)])
    out["share_e05_rows_in_cells_with_<1000_e02_rows"] = float(np.mean(support < 1000))
    sup_rows = []
    for name, m in (("well_supported(>=1000)", support >= 1000), ("sparse(<1000)", support < 1000)):
        r = dict(support=name, n=int(m.sum()), target_mean=float(y[m].mean()))
        for k in MODELS:
            r["mae_" + k] = float(np.abs(P[k][m] - y[m]).mean())
        sup_rows.append(r)
    write_csv(a.out / "support_e02.csv", sup_rows)

    # 4. stable vs dynamic, and the E0.2 out-of-fold reference
    sd = []
    for name, m in (("stable", d["profile"] == "stable"), ("dynamic", d["profile"] != "stable")):
        for lvl in (0.2, 0.5, 0.75):
            mm = m & np.isclose(d["mean_nominal"], lvl)
            r = dict(kind=name, level=lvl, n=int(mm.sum()), target_mean=float(y[mm].mean()))
            for k in MODELS:
                r["mae_" + k] = float(np.abs(P[k][mm] - y[mm]).mean())
            sd.append(r)
    with np.load(a.e02_oof) as o:
        for name, m in (("stable", o["profile"] == "stable"), ("dynamic", o["profile"] != "stable")):
            sd.append(dict(kind=name + " (E0.2 LOSO)", level=0.5, n=int(m.sum()), target_mean=float(o["target"][m].mean()),
                           mae_gb_a3=float(np.abs(o["boosting:A3-10"][m] - o["target"][m]).mean()),
                           mae_rf_a3=float(np.abs(o["forest:A3-10"][m] - o["target"][m]).mean())))
    write_csv(a.out / "stable_vs_dynamic.csv", sd)

    # 5. history scarcity (orchestrator-side 10 s window) by transmission interval
    hist = []
    for q in (1, 5, 15, 30):
        m = d["period_s"] == q
        has = np.isfinite(d["std_cpu"])
        for name, mm in (("history_available", m & has), ("history_missing", m & ~has)):
            if mm.sum() == 0:
                hist.append(dict(period_s=q, history=name, n=0))
                continue
            r = dict(period_s=q, history=name, n=int(mm.sum()), share=float(mm.sum() / m.sum()),
                     target_mean=float(y[mm].mean()))
            for k in MODELS:
                r["mae_" + k] = float(np.abs(P[k][mm] - y[mm]).mean())
            hist.append(r)
    write_csv(a.out / "history_scarcity.csv", hist)

    # 6. Jetson collection overhead: stable runs, observed level offset and noise floor
    runs = list(csv.DictReader(open(a.e05 / "runs.csv")))
    jet = []
    for dev in ("ros", "jetson", "luffyub"):
        for lvl in ("0.2", "0.5", "0.75"):
            rr = [r for r in runs if r["device"] == dev and r["mean_nominal"] == lvl and r["profile"] == "stable"
                  and r["valid"] == "True"]
            m = (d["device"] == dev) & np.isclose(d["mean_nominal"], float(lvl)) & (d["profile"] == "stable")
            jet.append(dict(device=dev, level=lvl, runs=len(rr),
                            cpu_minus_nominal_pp=float(np.mean([float(r["cpu_minus_nominal_pp"]) for r in rr])),
                            cpu_std_obs=float(np.mean([float(r["cpu_std_obs"]) for r in rr])),
                            target_mean_stable=float(y[m].mean()), local_vol_mean=float(np.nanmean(vol[m])),
                            mae_gb_a3=float(np.abs(P["gb_a3"][m] - y[m]).mean()),
                            mae_age_only=float(np.abs(P["age_only"][m] - y[m]).mean())))
    write_csv(a.out / "device_overhead_stable.csv", jet)

    # ---- figures ----
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.2), sharey=True, layout="constrained")
    for ax, (vlo, vhi) in zip(axes, [(0, 1), (1, 3), (3, 8)]):
        rr = [r for r in rows if r["vol_low"] == vlo]
        xs = [(r["last_low"] + min(r["last_high"], 100)) / 2 for r in rr]
        ax.plot(xs, [r["target_mean"] for r in rr], "-", color=INK, linewidth=2.5, label="observado")
        for k in ("age_only", "fb_stat", "gb_a3", "gb_a6"):
            ax.plot(xs, [r["pred_mean_" + k] for r in rr], "-o", markersize=3.5, color=COLOR[k], label=LABEL[k])
        ax.axvspan(45, 55, color=GRID, alpha=.7)
        ax.set(title="volatilidade local realizada %g–%g pp/passo" % (vlo, vhi), xlabel="última CPU entregue (%)")
    axes[0].set_ylabel("erro médio (pp)")
    axes[0].legend(frameon=False, fontsize=8)
    fig.suptitle("E0.5 · risco previsto vs observado por nível de CPU, dentro de estratos de volatilidade realizada")
    fig.savefig(a.out / "level_within_volatility.png", dpi=120)
    plt.close(fig)

    fig, axes = plt.subplots(1, 4, figsize=(17, 4), sharey=True, layout="constrained")
    for ax, name in zip(axes, ("level", "device", "profile", "age")):
        rr = [r for r in cal if r["stratum"] == name]
        x = np.arange(len(rr))
        for i, k in enumerate(("age_only", "fb_stat", "gb_a3", "gb_a6")):
            ax.bar(x + (i - 1.5) * .2, [r["bias_" + k] for r in rr], width=.19, color=COLOR[k], label=LABEL[k])
        ax.axhline(0, color=MUTED, linewidth=1)
        ax.set(xticks=x, xticklabels=[r["level"] for r in rr], title={"level": "média nominal", "device": "dispositivo",
               "profile": "perfil", "age": "idade da telemetria"}[name])
    axes[0].set_ylabel("viés médio (previsto − observado, pp)")
    axes[0].legend(frameon=False, fontsize=8)
    fig.savefig(a.out / "bias_strata.png", dpi=120)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(12, 3.8), layout="constrained")
    for ax, f, bins in ((axes[0], "last_cpu", np.arange(0, 101, 2.5)), (axes[1], "msg_absdelta_mean", np.arange(0, 60, 1.5))):
        x2 = e02[f][np.isfinite(e02[f])]
        x5 = d[f][np.isfinite(d[f])]
        ax.hist(x2, bins=bins, density=True, histtype="step", linewidth=2, color="#eb6834", label="E0.2 (treino)")
        ax.hist(x5, bins=bins, density=True, histtype="step", linewidth=2, color="#2a78d6", label="E0.5")
        ax.set(xlabel=f, ylabel="densidade")
        ax.legend(frameon=False)
    fig.savefig(a.out / "feature_shift.png", dpi=120)
    plt.close(fig)
    (a.out / "summary.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out))


if __name__ == "__main__":
    main()
