"""E0.4 evaluation: incremental contribution of history, by campaign, profile and period."""
import argparse
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "e03"))
from audit import PERIODS, PROFILES, write_csv  # noqa: E402

SEEDS = (101, 102, 103, 104, 105)
BINS = (0, 2, 5, 10, 20, 40, 60, 100.01)
MAIN = ("A1-10", "A2-10", "A3-10", "A4-10", "A5-10", "A6-10", "A7-10")
COLORS = {"boosting": "#2a78d6", "forest": "#eb6834", "stat": "#52514e"}
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e6e6e3"
DIVERGING = LinearSegmentedColormap.from_list("gain", ["#2a78d6", "#f0efec", "#e34948"])
plt.rcParams.update({"axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
                     "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": .6, "axes.axisbelow": True})


def scores(actual, predicted):
    residual = predicted - actual
    mse = np.mean(residual ** 2)
    var = np.var(actual)
    return dict(n=len(actual), mae_pp=float(np.mean(np.abs(residual))), rmse_pp=float(np.sqrt(mse)),
                r2=float(1 - mse / var) if var else np.nan)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ablation", type=Path, help="results/e04/ablation")
    parser.add_argument("dataset", type=Path, help="results/e03/dataset")
    parser.add_argument("e03", type=Path, help="results/e03/predictions (reference baselines)")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with np.load(args.ablation / "predictions.npz") as handle:
        out = dict(handle)
    with np.load(args.e03 / "A-10.npz") as ref:
        assert np.array_equal(ref["decision_row"], out["decision_row"])
        assert np.array_equal(ref["seed"], out["seed"])
        reproduction = {m: float(np.max(np.abs(ref[m] - out[f"{m}:A6-10"]))) for m in ("boosting", "forest")}
        for name in ("constant", "age"):
            out[f"e03:{name}"] = ref[name]
    columns = [k for k in out if ":" in k]
    y, seeds, profile, period = out["target"], out["seed"], out["profile"], out["period_s"]

    # Per campaign and per (campaign, profile, period).
    per_campaign, strata = {}, []
    for col in columns:
        per_campaign[col] = {s: scores(y[seeds == s], out[col][seeds == s]) for s in SEEDS}
        for s in SEEDS:
            for p in PROFILES:
                for q in PERIODS:
                    mask = (seeds == s) & (profile == p) & (period == q)
                    strata.append(dict(column=col, seed=s, profile=p, period_s=q, **scores(y[mask], out[col][mask])))

    def macro(col, key):
        return float(np.mean([per_campaign[col][s][key] for s in SEEDS]))

    metrics = []
    for col in columns:
        family, config = col.split(":")
        metrics.append(dict(column=col, family=family, config=config,
                            **{f"macro_{k}": macro(col, k) for k in ("mae_pp", "rmse_pp", "r2")},
                            fold_mae_min=min(per_campaign[col][s]["mae_pp"] for s in SEEDS),
                            fold_mae_max=max(per_campaign[col][s]["mae_pp"] for s in SEEDS),
                            **{f"mae_{s}": per_campaign[col][s]["mae_pp"] for s in SEEDS}))
    write_csv(args.output / "metrics.csv", metrics)
    write_csv(args.output / "by_campaign_profile_period.csv", strata)

    # Paired differences per campaign: each configuration vs A3 (same estimator).
    contrasts = [("A1-10", "A3-10"), ("A2-10", "A3-10"), ("A4-10", "A3-10"), ("A5-10", "A3-10"),
                 ("A6-10", "A3-10"), ("A7-10", "A3-10"), ("A6-10", "A4-10"), ("A6-10", "A5-10"),
                 ("A4-30", "A3-10"), ("A5-30", "A3-10"), ("A6-30", "A3-10"),
                 ("A4-60", "A3-10"), ("A5-60", "A3-10"), ("A6-60", "A3-10")]
    paired = []
    for model in ("boosting", "forest"):
        for a, b in contrasts:
            d = {k: [per_campaign[f"{model}:{a}"][s][k] - per_campaign[f"{model}:{b}"][s][k] for s in SEEDS]
                 for k in ("mae_pp", "rmse_pp", "r2")}
            paired.append(dict(model=model, contrast=f"{a} - {b}",
                               **{f"mean_d_{k}": float(np.mean(v)) for k, v in d.items()},
                               **{f"min_d_{k}": float(np.min(v)) for k, v in d.items()},
                               **{f"max_d_{k}": float(np.max(v)) for k, v in d.items()},
                               campaigns_improved_mae=int(sum(v < 0 for v in d["mae_pp"])),
                               **{f"d_mae_{s}": v for s, v in zip(SEEDS, d["mae_pp"])}))
    # Model class at equal inputs, and statistical references vs trees.
    for a, b in (("forest:A3-10", "boosting:A3-10"), ("forest:A6-10", "boosting:A6-10"),
                 ("boosting:A1-10", "e03:age"), ("boosting:A3-10", "stat:stat_age_last"),
                 ("stat:stat_age_last_vol", "stat:stat_age_last"), ("stat:stat_age", "e03:age"),
                 ("boosting:A7-10", "boosting:A6-10"), ("forest:A7-10", "forest:A6-10")):
        d = [per_campaign[a][s]["mae_pp"] - per_campaign[b][s]["mae_pp"] for s in SEEDS]
        paired.append(dict(model="cross", contrast=f"{a} - {b}", mean_d_mae_pp=float(np.mean(d)),
                           min_d_mae_pp=min(d), max_d_mae_pp=max(d),
                           campaigns_improved_mae=int(sum(v < 0 for v in d)),
                           **{f"d_mae_{s}": v for s, v in zip(SEEDS, d)}))
    keys = sorted({k for r in paired for k in r}, key=lambda k: list(paired[0]).index(k) if k in paired[0] else 99)
    write_csv(args.output / "paired.csv", [{k: r.get(k, "") for k in keys} for r in paired])

    # Profile x period macro table.
    by_pp = []
    for col in columns:
        for p in PROFILES:
            for q in PERIODS:
                rows = [r for r in strata if r["column"] == col and r["profile"] == p and r["period_s"] == q]
                by_pp.append(dict(column=col, profile=p, period_s=q,
                                  **{f"macro_{k}": float(np.mean([r[k] for r in rows])) for k in ("mae_pp", "rmse_pp", "r2")}))
    write_csv(args.output / "by_profile_period.csv", by_pp)

    # Feature availability per window and period.
    coverage = []
    fields = ("mean_cpu", "std_cpu", "mean_abs_step", "slope", "delta_1s", "delta_5s", "delta_10s")
    for window in (10, 30, 60):
        with np.load(args.dataset / f"A-{window}.npz") as d:
            for q in PERIODS:
                mask = d["period_s"] == q
                for f in fields:
                    coverage.append(dict(window_s=window, period_s=q, feature=f, n=int(mask.sum()),
                                         available_pct=float(100 * np.isfinite(d[f][mask]).mean())))
    with np.load(args.ablation.parent / "dataset" / "A-msg.npz") as d:
        for q in PERIODS:
            mask = period == q
            for f in d.files:
                coverage.append(dict(window_s="K=3 msgs", period_s=q, feature=f, n=int(mask.sum()),
                                     available_pct=float(100 * np.isfinite(d[f][mask]).mean())))
    write_csv(args.output / "availability.csv", coverage)

    # Calibration (pooled and per campaign).
    calibration = []
    cal_cols = [f"{m}:{c}" for m in ("boosting", "forest") for c in ("A1-10", "A3-10", "A6-10", "A7-10")] + [
        "stat:stat_age_last", "stat:stat_age_last_vol", "e03:age"]
    for col in cal_cols:
        pred = out[col]
        for low, high in zip(BINS[:-1], BINS[1:]):
            band = (pred >= low) & (pred < high)
            for s in (None, *SEEDS):
                mask = band if s is None else band & (seeds == s)
                if mask.any():
                    calibration.append(dict(column=col, seed="all" if s is None else s, low_pp=low, high_pp=high,
                                            n=int(mask.sum()), mean_prediction_pp=float(pred[mask].mean()),
                                            mean_target_pp=float(y[mask].mean())))
    write_csv(args.output / "calibration.csv", calibration)

    # ---- Figures ----
    labels = {"A1-10": "A1\nidade", "A2-10": "A2\núlt. CPU", "A3-10": "A3\nidade+CPU", "A4-10": "A4\n+estat.",
              "A5-10": "A5\n+temporal", "A6-10": "A6\ncompleto", "A7-10": "A7\n+K msgs"}
    fig, ax = plt.subplots(figsize=(10, 4.6), layout="constrained")
    x = np.arange(len(MAIN))
    for offset, model in ((-.2, "boosting"), (.2, "forest")):
        vals = [macro(f"{model}:{c}", "mae_pp") for c in MAIN]
        ax.bar(x + offset, vals, width=.36, color=COLORS[model], label={"boosting": "Gradient Boosting",
               "forest": "Random Forest"}[model])
        for i, c in enumerate(MAIN):
            ax.scatter([x[i] + offset] * 5, [per_campaign[f"{model}:{c}"][s]["mae_pp"] for s in SEEDS],
                       s=9, color=INK, zorder=3)
    for name, style, text in (("e03:constant", ":", "constante"), ("e03:age", "--", "Age-only (Ridge, E0.3)"),
                              ("stat:stat_age_last_vol", "-.", "FreshBind-Stat (idade×CPU×vol.)")):
        v = macro(name, "mae_pp")
        ax.axhline(v, color=MUTED, linestyle=style, linewidth=1)
        ax.text(-.55, v + .15, f"{text}: {v:.2f}", ha="left", va="bottom", color=MUTED, fontsize=8)
    ax.set(xticks=x, xticklabels=[labels[c] for c in MAIN], ylabel="MAE (pp), média de 5 campanhas",
           title="E0.4 · Ablação de características, cenário A, janela de 10 s (pontos: campanhas)")
    ax.legend(frameon=False, loc="upper center", ncols=2)
    fig.savefig(args.output / "ablation_mae.png", dpi=120)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True, layout="constrained")
    shown = [("A1-10", "A3-10"), ("A2-10", "A3-10"), ("A4-10", "A3-10"), ("A5-10", "A3-10"),
             ("A6-10", "A3-10"), ("A7-10", "A3-10")]
    for ax, model in zip(axes, ("boosting", "forest")):
        for i, (a, b) in enumerate(shown):
            d = [per_campaign[f"{model}:{a}"][s]["mae_pp"] - per_campaign[f"{model}:{b}"][s]["mae_pp"] for s in SEEDS]
            ax.scatter([i] * 5, d, color=COLORS[model], s=16, zorder=3)
            ax.hlines(np.mean(d), i - .25, i + .25, color=INK, linewidth=2)
        ax.axhline(0, color=MUTED, linewidth=1)
        ax.set(xticks=range(len(shown)), xticklabels=[a.split("-")[0] + "−A3" for a, _ in shown],
               title={"boosting": "Gradient Boosting", "forest": "Random Forest"}[model])
        ax.set_yscale("symlog", linthresh=1)
    axes[0].set_ylabel("ΔMAE pareado por campanha (pp)\n< 0: melhor que A3")
    fig.savefig(args.output / "paired_vs_A3.png", dpi=120)
    plt.close(fig)

    fig, axes = plt.subplots(1, 4, figsize=(15, 3.6), layout="constrained")
    for ax, (model, a) in zip(axes, (("boosting", "A6-10"), ("forest", "A6-10"), ("boosting", "A7-10"), ("forest", "A7-10"))):
        grid = np.array([[next(r["macro_mae_pp"] for r in by_pp if r["column"] == f"{model}:{a}" and r["profile"] == p and r["period_s"] == q)
                          - next(r["macro_mae_pp"] for r in by_pp if r["column"] == f"{model}:A3-10" and r["profile"] == p and r["period_s"] == q)
                          for q in PERIODS] for p in PROFILES])
        im = ax.imshow(grid, cmap=DIVERGING, vmin=-4, vmax=4)
        for i in range(len(PROFILES)):
            for j in range(len(PERIODS)):
                ax.text(j, i, f"{grid[i, j]:+.2f}", ha="center", va="center", fontsize=8, color=INK)
        ax.set(xticks=range(4), xticklabels=[f"{q} s" for q in PERIODS], yticks=range(4), yticklabels=PROFILES,
               title=f"{model} {a.split('-')[0]} − A3", xlabel="intervalo de monitoramento")
        ax.grid(False)
    fig.colorbar(im, ax=axes, shrink=.8, label="ΔMAE (pp); azul = histórico ajuda")
    fig.savefig(args.output / "gain_by_profile_period.png", dpi=120)
    plt.close(fig)

    rows_lab, grid = [], []
    for window in (10, 30, 60, "K=3 msgs"):
        rows = [r for r in coverage if r["window_s"] == window]
        for f in dict.fromkeys(r["feature"] for r in rows):
            rows_lab.append(f"{window}{' s' if isinstance(window, int) else ''} · {f}")
            grid.append([next(r["available_pct"] for r in rows if r["feature"] == f and r["period_s"] == q)
                         for q in PERIODS])
    grid = np.array(grid)
    fig, ax = plt.subplots(figsize=(6.5, 8.5), layout="constrained")
    ax.imshow(grid, cmap=LinearSegmentedColormap.from_list("seq", ["#f0efec", "#2a78d6"]), vmin=0, vmax=100,
              aspect="auto")
    for i in range(len(rows_lab)):
        for j in range(4):
            ax.text(j, i, f"{grid[i, j]:.0f}", ha="center", va="center", fontsize=8,
                    color="white" if grid[i, j] > 60 else INK)
    for boundary in (6.5, 13.5, 20.5):
        ax.axhline(boundary, color="white", linewidth=3)
    ax.set(xticks=range(4), xticklabels=[f"{q} s" for q in PERIODS], yticks=range(len(rows_lab)),
           yticklabels=rows_lab, xlabel="intervalo de monitoramento",
           title="Disponibilidade (%), cenário A")
    ax.grid(False)
    fig.savefig(args.output / "availability.png", dpi=120)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4), sharex=True, sharey=True, layout="constrained")
    styles = {"A1-10": ":", "A3-10": "--", "A6-10": "-", "A7-10": "-."}
    for ax, model in zip(axes, ("boosting", "forest")):
        for c, st in styles.items():
            pts = [(r["mean_prediction_pp"], r["mean_target_pp"]) for r in calibration
                   if r["column"] == f"{model}:{c}" and r["seed"] == "all"]
            ax.plot(*np.array(pts).T, st, marker="o", markersize=4, linewidth=2, color=COLORS[model], label=c.split("-")[0])
        pts = [(r["mean_prediction_pp"], r["mean_target_pp"]) for r in calibration
               if r["column"] == "stat:stat_age_last_vol" and r["seed"] == "all"]
        ax.plot(*np.array(pts).T, "-", marker="s", markersize=4, linewidth=1.5, color=MUTED, label="Stat")
        ax.plot([0, 70], [0, 70], color=GRID, linewidth=1)
        ax.set(title={"boosting": "Gradient Boosting", "forest": "Random Forest"}[model],
               xlabel="Média prevista na faixa (pp)")
        ax.legend(frameon=False)
    axes[0].set_ylabel("Média observada na faixa (pp)")
    fig.savefig(args.output / "calibration.png", dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4), layout="constrained")
    for model, marker in (("boosting", "o"), ("forest", "s")):
        for s_name, st in (("A4", ":"), ("A5", "--"), ("A6", "-")):
            ax.plot([10, 30, 60], [macro(f"{model}:{s_name}-{w}", "mae_pp") for w in (10, 30, 60)], st,
                    marker=marker, color=COLORS[model], linewidth=2, label=f"{model} {s_name}")
        ax.axhline(macro(f"{model}:A3-10", "mae_pp"), color=COLORS[model], linewidth=1, alpha=.6)
        ax.text(60, macro(f"{model}:A3-10", "mae_pp"), f" {model} A3", va="center", color=MUTED, fontsize=8)
    ax.set(xticks=(10, 30, 60), xlabel="janela histórica (s)", ylabel="MAE (pp), média de 5 campanhas",
           title="Janela histórica vs. referência sem histórico (A3, linhas horizontais)")
    ax.legend(frameon=False, ncols=2, fontsize=8)
    fig.savefig(args.output / "window_sensitivity.png", dpi=120)
    plt.close(fig)

    (args.output / "summary.json").write_text(json.dumps(dict(
        e03_reproduction_max_abs_diff=reproduction,
        macro_mae={c: macro(c, "mae_pp") for c in columns},
        macro_rmse={c: macro(c, "rmse_pp") for c in columns},
        macro_r2={c: macro(c, "r2") for c in columns}), indent=1))
    print(json.dumps(reproduction))


if __name__ == "__main__":
    main()
